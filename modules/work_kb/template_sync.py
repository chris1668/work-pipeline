import datetime
import hashlib
import json
import pathlib
import re

from modules.work_kb.a11y_gate import audit_html, clean_freshservice_fragment


def _slugify(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-")[:50] or "template"


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _infer_metadata(stem: str, subfolder: str, html_str: str, headings: list[str]) -> tuple[str, str]:
    low = (subfolder + " " + stem + " " + html_str[:2500]).lower()

    is_internal = any(k in low for k in ["internal", "tech", "technician", "runbook", "escalation", "admin", "sop", "tier "])
    is_external = any(k in low for k in ["external", "student", "staff", "end-user", "end user", "self-service", "public", "faq", "how-to", "how to"])
    if is_internal and not is_external:
        audience = "internal"
    elif is_external and not is_internal:
        audience = "external"
    else:
        audience = "both"

    h_titles = [
        re.sub(r"<[^>]+>", "", m).strip()
        for m in re.findall(r"(?is)<h[1-6][^>]*>(.*?)</h[1-6]>", html_str)
    ]
    h_titles = [h for h in h_titles if h][:5]
    features = []
    if "<table" in low:
        features.append("table")
    if "<ol" in low:
        features.append("numbered steps")
    if "<ul" in low:
        features.append("bullet list")
    if "<img" in low:
        features.append("image slots")
    if any(k in low for k in ["callout", "alert", "note", "warning", "border-left", "background-color"]):
        features.append("callout box")

    label = stem.replace("_", " ").replace("-", " ").strip()
    sec_part = f"Sections: {', '.join(h_titles)}" if h_titles else f"Headings: {len(headings)}"
    feat_part = f" | Features: {', '.join(features)}" if features else ""
    use_case = f"{label} ({sec_part}{feat_part})"
    return audience, use_case


def sync_templates_inbox(prof_name: str, profile_dir: pathlib.Path, force: bool = False) -> None:
    kdir = profile_dir / "work_kb"
    inbox = kdir / "templates_inbox"
    tdir = kdir / "templates"
    inbox.mkdir(parents=True, exist_ok=True)
    tdir.mkdir(parents=True, exist_ok=True)

    man_path = tdir / "template_manifest.json"
    man = json.loads(man_path.read_text(encoding="utf-8-sig")) if man_path.exists() else {"templates": []}
    by_id = {t["id"]: t for t in man.get("templates", [])}

    # Recursively scan templates_inbox/ and all non-hidden subfolders
    files = sorted(
        f for f in inbox.rglob("*")
        if f.is_file()
        and f.suffix.lower() in {".txt", ".html", ".htm"}
        and not any(part.startswith(".") for part in f.relative_to(inbox).parts)
    )
    if not files:
        print(f"[Work KB | {prof_name}] No .txt/.html files found under {inbox} (including subfolders).")
        return

    seen_ids = set()
    imported, skipped = 0, 0
    for f in files:
        rel_path = f.relative_to(inbox).as_posix()
        subfolder = f.parent.relative_to(inbox).as_posix() if f.parent != inbox else ""
        tid = _slugify(f.stem)
        if tid in seen_ids and subfolder:
            tid = _slugify(f"{subfolder}-{f.stem}")
        seen_ids.add(tid)

        raw = f.read_text(encoding="utf-8-sig", errors="replace")
        cleaned = clean_freshservice_fragment(raw)
        digest = _sha256_text(cleaned)

        existing = by_id.get(tid)
        if existing and existing.get("source_sha256") == digest and existing.get("source_file") == rel_path and not force:
            skipped += 1
            continue

        a11y = audit_html(cleaned)
        audience, use_case = _infer_metadata(f.stem, subfolder, cleaned, a11y["heading_sequence"])

        if existing and existing.get("manual_override"):
            audience = existing["audience"]
            use_case = existing["use_case"]

        dest = tdir / f"{tid}.html"
        dest.write_text(cleaned, encoding="utf-8")

        by_id[tid] = {
            "id": tid,
            "file": dest.name,
            "source_file": rel_path,
            "folder": subfolder,
            "source_sha256": digest,
            "audience": audience,
            "use_case": use_case,
            "headings": a11y["heading_sequence"],
            "a11y_pass": a11y["passed"],
            "a11y_issues": a11y["issues"],
            "a11y_warnings": a11y["warnings"],
            "manual_override": existing.get("manual_override", False) if existing else False,
            "synced_at": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        imported += 1
        a11y_status = "PASS" if a11y["passed"] else f"WARN ({len(a11y['issues'])} issues)"
        print(f"  + Imported '{tid}' [{audience}] (from {rel_path}) | WCAG={a11y_status}")
        print(f"      Use case: {use_case}")
        for iss in a11y["issues"]:
            print(f"      ! A11y issue: {iss}")

    man["templates"] = [by_id[k] for k in sorted(by_id.keys())]
    man_path.write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[Work KB | {prof_name}] Sync complete: {imported} imported/updated, {skipped} unchanged, {len(man['templates'])} total registered.")