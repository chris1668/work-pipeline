import json
import pathlib
import posixpath
import shutil
import xml.etree.ElementTree as ET
import zipfile

from core.provider_router import analyze_image_local_ollama

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
V_NS = "{urn:schemas-microsoft-com:vml}"
REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"

PNG_STRIP_CHUNKS = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}


def strip_image_metadata(img_path: pathlib.Path) -> bool:
    """Pure-Python JPEG/PNG EXIF and text-chunk metadata stripper (0 external dependencies)."""
    data = img_path.read_bytes()
    ext = img_path.suffix.lower()

    if ext == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n"):
        out = bytearray(data[:8])
        i, n = 8, len(data)
        removed = False
        while i + 12 <= n:
            clen = int.from_bytes(data[i:i + 4], "big")
            ctype = data[i + 4:i + 8]
            cend = i + 12 + clen
            if cend > n:
                return False
            if ctype in PNG_STRIP_CHUNKS:
                removed = True
            else:
                out.extend(data[i:cend])
            i = cend
            if ctype == b"IEND":
                break
        if removed:
            img_path.write_bytes(bytes(out))
        return removed

    if ext in {".jpg", ".jpeg"} and data.startswith(b"\xff\xd8"):
        out = bytearray(b"\xff\xd8")
        i, n = 2, len(data)
        removed = False
        while i < n:
            if data[i] != 0xFF:
                out.extend(data[i:])
                break
            while i < n and data[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = data[i]
            i += 1
            if marker == 0xD9:
                out.extend(b"\xff\xd9")
                break
            if marker == 0xDA:
                out.extend(b"\xff\xda")
                out.extend(data[i:])
                break
            if marker == 0x01 or (0xD0 <= marker <= 0xD8):
                out.extend(bytes([0xFF, marker]))
                continue
            if i + 2 > n:
                return False
            seg_len = int.from_bytes(data[i:i + 2], "big")
            if seg_len < 2 or i + seg_len > n:
                return False
            seg = data[i:i + seg_len]
            is_icc = marker == 0xE2 and seg[2:14] == b"ICC_PROFILE\x00"
            if (0xE1 <= marker <= 0xEF and not is_icc) or marker == 0xFE:
                removed = True
            else:
                out.extend(bytes([0xFF, marker]))
                out.extend(seg)
            i += seg_len
        if removed:
            img_path.write_bytes(bytes(out))
        return removed

    return False


def _discover_org_cfg(media_out_dir: pathlib.Path) -> dict:
    for parent in [media_out_dir, *media_out_dir.parents]:
        cand = parent / "org_context.json"
        if cand.exists():
            try:
                return json.loads(cand.read_text(encoding="utf-8-sig"))
            except Exception:
                return {}
    return {}


def _write_alt_manifests(media_out_dir: pathlib.Path, records: list[dict]) -> None:
    if not records:
        return
    (media_out_dir / "alt_text_manifest.json").write_text(
        json.dumps({"images": records}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    lines = []
    for r in records:
        flag = f" [PII REVIEW REQUIRED: {'; '.join(r['pii_findings'])}]" if r.get("pii_detected") else ""
        lines.append(f"{r['filename']} | alt=\"{r['alt_text']}\"{flag}")
    (media_out_dir / "alt_text_manifest.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def ingest_note_file(
    src_path: pathlib.Path,
    media_out_dir: pathlib.Path,
    org_cfg: dict | None = None,
    run_vision: bool = True,
) -> dict:
    ext = src_path.suffix.lower()

    if ext in {".txt", ".md", ".html"}:
        return {
            "source_file": str(src_path),
            "text": src_path.read_text(encoding="utf-8-sig", errors="replace"),
            "images": [],
            "image_metadata": [],
        }

    if ext == ".docx":
        media_out_dir.mkdir(parents=True, exist_ok=True)
        extracted_images = []
        media_map: dict[str, pathlib.Path] = {}
        rid_to_file: dict[str, str] = {}
        context_by_file: dict[str, str] = {}
        paragraphs = []

        with zipfile.ZipFile(src_path, "r") as zf:
            names = set(zf.namelist())
            for name in sorted(names):
                if name.startswith("word/media/") and not name.endswith("/"):
                    img_name = f"{src_path.stem}_{pathlib.Path(name).name}"
                    dest = media_out_dir / img_name
                    with zf.open(name) as src_f, open(dest, "wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)
                    extracted_images.append(str(dest))
                    media_map[name] = dest

            if "word/_rels/document.xml.rels" in names:
                rels_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
                for rel in rels_root.iter(f"{REL_NS}Relationship"):
                    rid = rel.attrib.get("Id", "")
                    target = rel.attrib.get("Target", "")
                    if rid and target:
                        norm = posixpath.normpath(posixpath.join("word", target.lstrip("/")))
                        if norm in media_map:
                            rid_to_file[rid] = media_map[norm].name

            if "word/document.xml" in names:
                root = ET.fromstring(zf.read("word/document.xml"))
                last_text = ""
                for p in root.iter(f"{W_NS}p"):
                    line = "".join(t.text for t in p.iter(f"{W_NS}t") if t.text).strip()
                    p_imgs = []
                    for blip in p.iter(f"{A_NS}blip"):
                        rid = blip.attrib.get(f"{R_NS}embed", "")
                        if rid in rid_to_file and rid_to_file[rid] not in p_imgs:
                            p_imgs.append(rid_to_file[rid])
                    for imd in p.iter(f"{V_NS}imagedata"):
                        rid = imd.attrib.get(f"{R_NS}id", "")
                        if rid in rid_to_file and rid_to_file[rid] not in p_imgs:
                            p_imgs.append(rid_to_file[rid])
                    if line:
                        paragraphs.append(line)
                        last_text = line
                    for fname in p_imgs:
                        paragraphs.append(f"[IMAGE: {fname}]")
                        context_by_file[fname] = line or last_text

        cfg = org_cfg if org_cfg is not None else _discover_org_cfg(media_out_dir)
        image_metadata = []
        for img_str in extracted_images:
            img_path = pathlib.Path(img_str)
            stripped = strip_image_metadata(img_path)
            if run_vision and img_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                vis = analyze_image_local_ollama(cfg, img_path, context_by_file.get(img_path.name, ""))
            else:
                vis = {
                    "alt_text": f"UI reference image for {img_path.stem.replace('_', ' ')} [VERIFY ALT TEXT]",
                    "pii_detected": False,
                    "pii_findings": [],
                    "vision_model": "",
                    "vision_status": "skipped",
                }
            image_metadata.append({
                "filename": img_path.name,
                "path": str(img_path),
                "exif_stripped": stripped,
                **vis,
            })

        _write_alt_manifests(media_out_dir, image_metadata)

        return {
            "source_file": str(src_path),
            "text": "\n".join(paragraphs),
            "images": extracted_images,
            "image_metadata": image_metadata,
        }

    raise ValueError(f"Unsupported format '{ext}'. Use Notepad (.txt/.md) or Word/OneNote export (.docx).")