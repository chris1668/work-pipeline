"""KB Studio backend for WorkPipeline:
- Ready-to-Publish queue (generated work_kb/outputs/* drafts + workflow status)
- Due-for-Review queue (mirrored KB articles approaching renewal)
- Drive screenshot drop-in (browse, upload, EXIF strip, local Ollama vision WCAG alt-text, insert)
- Live HTML edit, Privacy + WCAG 2.1 AA re-audit, and automatic Drive mirroring
"""
from __future__ import annotations

import base64
import datetime
import io
import json
import mimetypes
import pathlib
import re
import urllib.request
from typing import Any

from adapters.freshservice_html import write_dual_outputs
from core import knowledge_mirror as km
from core import privacy_gate as pg
from modules.work_kb.a11y_gate import audit_html, clean_freshservice_fragment
from modules.work_kb.drive_sync import mirror_folder, sync_all_outputs

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def _kb_dir(profile_dir: pathlib.Path) -> pathlib.Path:
    d = profile_dir / "work_kb"
    (d / "outputs").mkdir(parents=True, exist_ok=True)
    return d


def _load_json(path: pathlib.Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def _save_json(path: pathlib.Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_org_config(profile_dir: pathlib.Path) -> dict[str, Any]:
    return _load_json(profile_dir / "org_context.json", {})


def load_studio_state(profile_dir: pathlib.Path) -> dict[str, Any]:
    return _load_json(_kb_dir(profile_dir) / "studio_state.json", {"articles": {}, "image_alt_cache": {}})


def save_studio_state(profile_dir: pathlib.Path, state: dict[str, Any]) -> None:
    _save_json(_kb_dir(profile_dir) / "studio_state.json", state)


def get_sysadmin_site_dir(profile_dir: pathlib.Path) -> pathlib.Path | None:
    org = load_org_config(profile_dir)
    loc = _load_json(profile_dir / "work_dispatch" / "local_override.json", {})
    for candidate in (
        loc.get("sysadmin_site_dir"),
        org.get("sysadmin_site_dir"),
        str(pathlib.Path.home() / "SysadminKit" / "site"),
    ):
        if candidate:
            p = pathlib.Path(str(candidate))
            if p.exists() and p.is_dir():
                return p
    return None


def get_images_dir(profile_dir: pathlib.Path, create_local_fallback: bool = True) -> tuple[pathlib.Path, str]:
    org = load_org_config(profile_dir)
    raw = str(org.get("kb_drive_images_dir") or "").strip()
    if raw:
        p = pathlib.Path(raw)
        if not p.anchor or pathlib.Path(p.anchor).exists():
            p.mkdir(parents=True, exist_ok=True)
            return p, "drive"
    mirror_raw = str(org.get("kb_drive_mirror_dir") or "").strip()
    if mirror_raw:
        mp = pathlib.Path(mirror_raw).parent / "kb-images"
        if (not mp.anchor or pathlib.Path(mp.anchor).exists()) and mp.exists():
            return mp, "drive"
    local = _kb_dir(profile_dir) / "images"
    if create_local_fallback:
        local.mkdir(parents=True, exist_ok=True)
    return local, "local"


def _parse_slug_meta(slug: str) -> tuple[str, str]:
    aud = "external"
    base = slug
    if slug.endswith("_internal"):
        aud = "internal"
        base = slug[:-9]
    elif slug.endswith("_external"):
        aud = "external"
        base = slug[:-9]
    base = re.sub(r"^\d+_", "", base)
    title = base.replace("-", " ").replace("_", " ").strip().title() or slug
    return title, aud


def _safe_article_dir(profile_dir: pathlib.Path, slug: str) -> pathlib.Path:
    clean = pathlib.Path(slug).name
    if not clean or clean != slug or clean in {".", ".."}:
        raise ValueError("Invalid article slug.")
    out_root = (_kb_dir(profile_dir) / "outputs").resolve()
    target = (out_root / clean).resolve()
    if not target.is_relative_to(out_root) or not target.is_dir():
        raise FileNotFoundError(f"Article folder not found: {slug}")
    return target


def list_ready_to_publish(profile_dir: pathlib.Path) -> list[dict[str, Any]]:
    out_root = _kb_dir(profile_dir) / "outputs"
    state = load_studio_state(profile_dir)
    art_meta = state.get("articles") or {}
    items: list[dict[str, Any]] = []

    if not out_root.exists():
        return items

    for d in sorted(out_root.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not d.is_dir():
            continue
        paste_p = d / "freshservice_paste.html"
        if not paste_p.exists():
            continue
        slug = d.name
        fallback_title, aud = _parse_slug_meta(slug)
        paste_html = paste_p.read_text(encoding="utf-8-sig", errors="replace")
        priv = _load_json(d / "privacy_audit.json", {})
        a11y = audit_html(paste_html)
        st_rec = art_meta.get(slug) or {}
        img_count = len(re.findall(r"<img\b", paste_html, re.I))
        upload_placeholders = re.findall(r"\[UPLOAD:\s*([^\]]+)\]", paste_html, re.I)

        title = st_rec.get("title") or fallback_title
        h1_m = re.search(r"<h[12][^>]*>(.*?)</h[12]>", paste_html, re.I | re.S)
        if not st_rec.get("title") and h1_m:
            stripped = re.sub(r"<[^>]+>", "", h1_m.group(1)).strip()
            if 4 <= len(stripped) <= 120:
                title = stripped

        items.append({
            "slug": slug,
            "title": title,
            "audience": aud,
            "publish_status": st_rec.get("status", "ready"),
            "freshservice_url": st_rec.get("freshservice_url", ""),
            "published_at": st_rec.get("published_at", ""),
            "privacy_passed": bool(priv.get("passed", True)),
            "privacy_warnings": len(priv.get("warnings") or []),
            "a11y_passed": bool(a11y.get("passed", True)),
            "a11y_issues": len(a11y.get("issues") or []),
            "image_count": img_count,
            "upload_placeholders": upload_placeholders,
            "updated_at": datetime.datetime.fromtimestamp(paste_p.stat().st_mtime).isoformat(timespec="seconds"),
        })
    return items


def _rewrite_preview_images(html_fragment: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        fname = m.group(1).strip()
        safe_name = pathlib.Path(fname).name
        return f'src="/api/kb-studio/image?name={safe_name}"'

    return re.sub(r'src=["\']\[UPLOAD:\s*([^\]]+)\]["\']', _repl, html_fragment, flags=re.I)


def get_article_detail(profile_dir: pathlib.Path, slug: str) -> dict[str, Any]:
    d = _safe_article_dir(profile_dir, slug)
    paste_p = d / "freshservice_paste.html"
    paste_html = paste_p.read_text(encoding="utf-8-sig", errors="replace") if paste_p.exists() else ""
    priv = _load_json(d / "privacy_audit.json", {"passed": True, "warnings": [], "blockers": []})
    a11y = audit_html(paste_html)
    state = load_studio_state(profile_dir)
    st_rec = (state.get("articles") or {}).get(slug) or {}
    fallback_title, aud = _parse_slug_meta(slug)
    title = st_rec.get("title") or fallback_title

    preview_html = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<link rel='icon' type='image/svg+xml' href=\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 120 120'%3E%3Crect x='4' y='4' width='112' height='112' rx='24' fill='%230d1117' stroke='%2330363d' stroke-width='3'/%3E%3Cpath d='M60 20 C42 20 28 34 28 52 C28 74 60 100 60 100 C60 100 92 74 92 52 C92 34 78 20 60 20 Z' fill='none' stroke='%2358a6ff' stroke-width='6'/%3E%3Ccircle cx='60' cy='52' r='11' fill='%233fb950'/%3E%3C/svg%3E\">"
        "<style>body{font-family:'Segoe UI',Arial,sans-serif;line-height:1.6;color:#1f2937;background:#ffffff;padding:22px;max-width:860px;margin:0 auto}"
        "img{max-width:100%;height:auto;border:1px solid #d1d5db;border-radius:8px;margin:8px 0}"
        "figure{margin:16px 0;padding:10px;background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px}"
        "figcaption{font-size:0.88rem;color:#4b5563;margin-top:6px}"
        "table{border-collapse:collapse;width:100%;margin:12px 0}th,td{border:1px solid #d1d5db;padding:8px;text-align:left}</style>"
        f"</head><body>{_rewrite_preview_images(paste_html)}</body></html>"
    )
    return {
        "ok": True,
        "slug": slug,
        "title": title,
        "audience": aud,
        "publish_status": st_rec.get("status", "ready"),
        "freshservice_url": st_rec.get("freshservice_url", ""),
        "published_at": st_rec.get("published_at", ""),
        "paste_html": paste_html,
        "preview_html": preview_html,
        "privacy": priv,
        "a11y": a11y,
        "updated_at": datetime.datetime.fromtimestamp(paste_p.stat().st_mtime).isoformat(timespec="seconds") if paste_p.exists() else "",
    }


def save_article_html(profile_dir: pathlib.Path, slug: str, raw_html: str) -> dict[str, Any]:
    d = _safe_article_dir(profile_dir, slug)
    fallback_title, aud = _parse_slug_meta(slug)
    cleaned = clean_freshservice_fragment(raw_html)
    post_priv = pg.scan_and_sanitize(cleaned, profile_dir, audience=aud)
    a11y = audit_html(cleaned)

    write_dual_outputs(d, fallback_title, cleaned, post_priv.to_dict(), a11y, "kb_studio", "studio_edit")
    _save_json(d / "privacy_audit.json", post_priv.to_dict())
    mirrored_to, mirror_err = mirror_folder(d, profile_dir)

    detail = get_article_detail(profile_dir, slug)
    detail["drive_mirrored"] = str(mirrored_to) if mirrored_to else ""
    detail["drive_warning"] = mirror_err
    return detail


def set_publish_status(profile_dir: pathlib.Path, slug: str, status: str, freshservice_url: str = "") -> dict[str, Any]:
    _safe_article_dir(profile_dir, slug)
    if status not in {"ready", "in_review", "published"}:
        raise ValueError("status must be 'ready', 'in_review', or 'published'.")
    state = load_studio_state(profile_dir)
    rec = (state.setdefault("articles", {}).get(slug) or {})
    rec["status"] = status
    if freshservice_url is not None:
        rec["freshservice_url"] = freshservice_url.strip()
    if status == "published":
        rec["published_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    state["articles"][slug] = rec
    save_studio_state(profile_dir, state)
    return {"ok": True, "slug": slug, **rec}


def list_drive_images(profile_dir: pathlib.Path, query: str = "", limit: int = 80) -> dict[str, Any]:
    img_dir, mode = get_images_dir(profile_dir)
    state = load_studio_state(profile_dir)
    alt_cache = state.get("image_alt_cache") or {}
    q = (query or "").strip().lower()
    rows: list[dict[str, Any]] = []

    if img_dir.exists():
        files = [f for f in img_dir.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTS]
        files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files:
            if q and q not in f.name.lower():
                continue
            cached = alt_cache.get(f.name) or {}
            rows.append({
                "name": f.name,
                "size_kb": round(f.stat().st_size / 1024, 1),
                "modified": datetime.datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds"),
                "url": f"/api/kb-studio/image?name={f.name}",
                "alt_text": cached.get("alt_text", ""),
                "caption": cached.get("caption", ""),
            })
            if len(rows) >= limit:
                break

    return {"ok": True, "dir": str(img_dir), "mode": mode, "count": len(rows), "images": rows}


def resolve_image_file(profile_dir: pathlib.Path, name: str) -> tuple[pathlib.Path, str]:
    clean = pathlib.Path(name).name
    if not clean or clean != name:
        raise ValueError("Invalid image filename.")
    img_dir, _ = get_images_dir(profile_dir, create_local_fallback=False)
    root = img_dir.resolve()
    target = (root / clean).resolve()
    if not target.is_relative_to(root) or not target.is_file() or target.suffix.lower() not in IMAGE_EXTS:
        raise FileNotFoundError(f"Image not found: {clean}")
    ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return target, ctype


def _strip_exif_bytes(raw: bytes, ext: str) -> tuple[bytes, bool]:
    try:
        from PIL import Image  # type: ignore

        im = Image.open(io.BytesIO(raw))
        clean = Image.new(im.mode, im.size)
        clean.putdata(list(im.getdata()))
        out = io.BytesIO()
        fmt = "PNG" if ext == ".png" else ("WEBP" if ext == ".webp" else "JPEG")
        if fmt == "JPEG" and clean.mode in ("RGBA", "P"):
            clean = clean.convert("RGB")
        clean.save(out, format=fmt)
        return out.getvalue(), True
    except Exception:
        return raw, False


def save_uploaded_image(profile_dir: pathlib.Path, filename: str, data_b64: str) -> dict[str, Any]:
    clean_base = re.sub(r"[^A-Za-z0-9._-]+", "-", pathlib.Path(filename or "screenshot.png").name).strip("-")
    ext = pathlib.Path(clean_base).suffix.lower()
    if ext not in IMAGE_EXTS:
        raise ValueError(f"Unsupported image extension '{ext}'. Allowed: {sorted(IMAGE_EXTS)}")
    if "," in data_b64:
        data_b64 = data_b64.split(",", 1)[1]
    raw = base64.b64decode(data_b64)
    if len(raw) > 12 * 1024 * 1024:
        raise ValueError("Image exceeds 12 MB limit.")

    cleaned_bytes, exif_stripped = _strip_exif_bytes(raw, ext)
    img_dir, mode = get_images_dir(profile_dir)
    dest = img_dir / clean_base
    if dest.exists():
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = img_dir / f"{dest.stem}_{stamp}{ext}"
    dest.write_bytes(cleaned_bytes)
    return {
        "ok": True,
        "name": dest.name,
        "mode": mode,
        "dir": str(img_dir),
        "size_kb": round(len(cleaned_bytes) / 1024, 1),
        "exif_stripped": exif_stripped,
        "url": f"/api/kb-studio/image?name={dest.name}",
    }


def generate_vision_alt_text(profile_dir: pathlib.Path, image_name: str, context_hint: str = "") -> dict[str, Any]:
    target, _ = resolve_image_file(profile_dir, image_name)
    org = load_org_config(profile_dir)
    ol = org.get("local_ollama") or {}
    url = str(ol.get("url") or "http://127.0.0.1:11434/api/chat")
    model = str(ol.get("vision_model") or "gemma3:4b")

    b64 = base64.b64encode(target.read_bytes()).decode("ascii")
    prompt = (
        "Write concise WCAG 2.1 AA alt text (1-2 plain-English sentences, under 180 characters, no 'image of' prefix) "
        "describing the key UI action or screen shown in this IT support screenshot. "
        "NEVER include personal names, email addresses, or student IDs even if visible. "
        f"Article context: {context_hint or target.stem.replace('-', ' ').replace('_', ' ')}. "
        "Return ONLY JSON: {\"alt_text\": \"...\", \"caption\": \"...\"}"
    )
    payload = {
        "model": model,
        "stream": False,
        "messages": [{"role": "user", "content": prompt, "images": [b64]}],
    }

    alt_text = ""
    caption = ""
    source = f"ollama:{model}"
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = ((raw.get("message") or {}).get("content") or "").strip()
        m = re.search(r"\{.*\}", content, re.S)
        if m:
            obj = json.loads(m.group(0))
            alt_text = str(obj.get("alt_text") or "").strip()
            caption = str(obj.get("caption") or "").strip()
        elif content:
            alt_text = content.splitlines()[0].strip().strip('"')
    except Exception as exc:
        source = f"fallback ({exc})"

    if not alt_text:
        clean_stem = re.sub(r"[-_]+", " ", target.stem).strip().capitalize()
        alt_text = f"Screenshot showing {clean_stem} settings and controls."
    if not caption:
        caption = alt_text

    # Run external privacy scrubber on generated alt text as a second guardrail
    alt_clean = pg.scan_and_sanitize(alt_text, profile_dir, audience="external").sanitized_text[:220]
    cap_clean = pg.scan_and_sanitize(caption, profile_dir, audience="external").sanitized_text[:220]

    state = load_studio_state(profile_dir)
    state.setdefault("image_alt_cache", {})[target.name] = {
        "alt_text": alt_clean,
        "caption": cap_clean,
        "source": source,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    save_studio_state(profile_dir, state)
    return {"ok": True, "name": target.name, "alt_text": alt_clean, "caption": cap_clean, "source": source}


def insert_image_into_article(
    profile_dir: pathlib.Path,
    slug: str,
    image_name: str,
    alt_text: str = "",
    caption: str = "",
    embed_inline: bool = False,
) -> dict[str, Any]:
    target, ctype = resolve_image_file(profile_dir, image_name)
    detail = get_article_detail(profile_dir, slug)
    paste_html = detail["paste_html"]

    safe_alt = (alt_text or f"Screenshot of {target.stem.replace('-', ' ').replace('_', ' ')}").replace('"', "&quot;").strip()
    safe_cap = (caption or "").replace("<", "&lt;").replace(">", "&gt;").strip()
    if embed_inline:
        b64 = base64.b64encode(target.read_bytes()).decode("ascii")
        src_val = f"data:{ctype};base64,{b64}"
    else:
        src_val = f"[UPLOAD: {target.name}]"

    cap_tag = f"\n  <figcaption style=\"font-size:0.9em;color:#4b5563;margin-top:6px;\">{safe_cap}</figcaption>" if safe_cap else ""
    snippet = (
        f'\n<figure style="margin:14px 0;">\n'
        f'  <img src="{src_val}" alt="{safe_alt}" style="max-width:100%;height:auto;border:1px solid #d1d5db;border-radius:6px;" />'
        f"{cap_tag}\n</figure>\n"
    )
    updated_html = paste_html.rstrip() + "\n" + snippet
    return save_article_html(profile_dir, slug, updated_html)


def list_due_for_review(profile_dir: pathlib.Path, days_ahead: int = 60) -> dict[str, Any]:
    renewals = km.list_renewals(profile_dir, days_ahead=days_ahead)
    today = datetime.date.today().isoformat()
    for r in renewals:
        r["overdue"] = bool(r.get("review_due") and r["review_due"] < today)
    return {
        "ok": True,
        "days_ahead": days_ahead,
        "stats": km.mirror_stats(profile_dir),
        "items": renewals,
    }


def queue_refresh_idea(profile_dir: pathlib.Path, doc_id: str) -> dict[str, Any]:
    doc = km.get_doc(profile_dir, doc_id)
    if not doc:
        return {"ok": False, "error": f"Mirrored KB doc '{doc_id}' not found."}
    blog_path = _kb_dir(profile_dir) / "ideas_backlog.json"
    blog = _load_json(blog_path, {"next_id": 1, "ideas": []})
    idea_id = int(blog.get("next_id") or 1)
    blog["next_id"] = idea_id + 1
    priv = pg.scan_and_sanitize(doc.get("content", "")[:4000], profile_dir, audience=doc.get("audience") or "external")
    entry = {
        "id": idea_id,
        "title": f"Refresh: {doc['title']}",
        "audience": doc.get("audience") or "external",
        "recommend_split": False,
        "notes": [f"Renewal refresh from mirrored doc {doc_id} (due {doc.get('review_due', 'N/A')}):\n\n{priv.sanitized_text}"],
        "images": [],
        "status": "refresh_queued",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    blog.setdefault("ideas", []).append(entry)
    _save_json(blog_path, blog)
    return {"ok": True, "idea_id": idea_id, "title": entry["title"]}


def studio_overview(profile_dir: pathlib.Path) -> dict[str, Any]:
    articles = list_ready_to_publish(profile_dir)
    reviews = list_due_for_review(profile_dir, days_ahead=60)
    images = list_drive_images(profile_dir, limit=80)
    blog = _load_json(_kb_dir(profile_dir) / "ideas_backlog.json", {"ideas": []})
    sys_dir = get_sysadmin_site_dir(profile_dir)
    return {
        "ok": True,
        "sysadmin_available": bool(sys_dir),
        "ready_to_publish": articles,
        "counts": {
            "ready": sum(1 for a in articles if a["publish_status"] == "ready"),
            "in_review": sum(1 for a in articles if a["publish_status"] == "in_review"),
            "published": sum(1 for a in articles if a["publish_status"] == "published"),
            "due_for_review": len(reviews["items"]),
            "images": images["count"],
            "ideas": len(blog.get("ideas") or []),
        },
        "due_for_review": reviews,
        "images": images,
        "ideas_backlog": list(reversed(blog.get("ideas") or []))[:20],
    }


def trigger_drive_sync(profile_dir: pathlib.Path) -> dict[str, Any]:
    count, root, err = sync_all_outputs(profile_dir)
    return {"ok": not bool(err), "count": count, "root": str(root) if root else "", "error": err}
