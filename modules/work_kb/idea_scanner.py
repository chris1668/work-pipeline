import os
"""Automated Google Drive Ideas Drop-Folder Scanner, Series Planner, Archiver & PII Quarantine."""
import datetime
import hashlib
import html
import json
import pathlib
import re
import shutil
import sys
import time

from core.docx_ingest import ingest_note_file
from core.privacy_gate import scan_and_sanitize
from core.provider_router import check_provider_allowed, generate_gemini_agy, generate_local_ollama
from modules.work_kb.drive_sync import mirror_folder

HERMES_SCRIPTS  = pathlib.Path(os.environ.get("LOCALAPPDATA") or (pathlib.Path.home() / "AppData" / "Local")) / "hermes" / "scripts"
SUPPORTED_EXTS  = {".txt", ".md", ".docx"}
IGNORED_NAMES   = {"desktop.ini", "thumbs.db", "readme.txt", "readme.md"}
ARCHIVE_SUBDIR  = "processed"
BLOCKED_SUBDIR  = "blocked_pii"
MANAGED_SUBDIRS = {ARCHIVE_SUBDIR, BLOCKED_SUBDIR}


def _load_json(path: pathlib.Path, default):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else default


def _save_json(path: pathlib.Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _slugify(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")[:55] or "idea"


def _file_sha256_16(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _acquire_watcher_lock(kdir: pathlib.Path, stale_sec: int = 1800) -> pathlib.Path | None:
    lock = kdir / "watcher.lock"
    if lock.exists():
        try:
            age = time.time() - lock.stat().st_mtime
            if age < stale_sec:
                return None
            lock.unlink(missing_ok=True)
        except Exception:
            return None
    try:
        lock.write_text(datetime.datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
        return lock
    except Exception:
        return None


def _append_watcher_log(kdir: pathlib.Path, line: str) -> None:
    try:
        log_path = kdir / "watcher.log"
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {line}\n")
    except Exception:
        pass


def _notify_signal(msg: str) -> None:
    if str(HERMES_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(HERMES_SCRIPTS))
    try:
        import modpack_maintenance as _mm
        if hasattr(_mm, "notify_signal"):
            _mm.notify_signal(msg)
    except Exception:
        pass


def _move_to_managed_subdir(src_file: pathlib.Path, ideas_root: pathlib.Path, subdir: str) -> tuple[pathlib.Path | None, str]:
    """Move a source file into ideas/<subdir>/ preserving relative subfolders without overwriting prior files."""
    try:
        rel = src_file.relative_to(ideas_root)
        dest = ideas_root / subdir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            candidate = dest.with_name(f"{dest.stem}_{ts}{dest.suffix}")
            idx = 2
            while candidate.exists():
                candidate = dest.with_name(f"{dest.stem}_{ts}_{idx}{dest.suffix}")
                idx += 1
            dest = candidate
        shutil.move(str(src_file), str(dest))
        return dest, ""
    except Exception as exc:
        return None, str(exc)


def _archive_processed_file(src_file: pathlib.Path, ideas_root: pathlib.Path) -> tuple[pathlib.Path | None, str]:
    return _move_to_managed_subdir(src_file, ideas_root, ARCHIVE_SUBDIR)


def _quarantine_blocked_file(
    src_file: pathlib.Path,
    ideas_root: pathlib.Path,
    orig_rel: str,
    digest: str,
    blockers: list[str],
    warnings: list[str] | None = None,
) -> tuple[pathlib.Path | None, pathlib.Path | None, str]:
    """Move a PII-blocked file into ideas/blocked_pii/ and write a sibling reason report."""
    dest, err = _move_to_managed_subdir(src_file, ideas_root, BLOCKED_SUBDIR)
    if not dest:
        return None, None, err

    ts_now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    dest_rel = dest.relative_to(ideas_root).as_posix()
    report_path = dest.with_name(f"{dest.stem}_PII_REPORT.txt")

    lines = [
        "============================================================",
        "ORG PRIVACY GATE - PII QUARANTINE REPORT",
        "============================================================",
        "Status:          BLOCKED (Not sent to cloud AI / Not built)",
        f"Timestamp:       {ts_now}",
        f"Original File:   {orig_rel}",
        f"Quarantined To:  {dest_rel}",
        f"SHA-256 (16):    {digest}",
        "",
        f"BLOCKING ISSUES DETECTED ({len(blockers)}):",
    ]
    if blockers:
        for idx, b in enumerate(blockers, 1):
            lines.append(f"  {idx}. {b}")
    else:
        lines.append("  1. Blocked by Org Privacy Gate (no detailed reason recorded).")

    if warnings:
        lines.append("")
        lines.append(f"ADDITIONAL WARNINGS ({len(warnings)}):")
        for idx, w in enumerate(warnings, 1):
            lines.append(f"  {idx}. {w}")

    lines.extend([
        "",
        "HOW TO FIX AND REPROCESS:",
        "  1. Open the quarantined source file next to this report.",
        "  2. Remove or replace every flagged item above (for example, replace",
        "     real staff/student emails with student.demo@example.org).",
        "     Note: Bare organization domains configured in privacy_policy.json",
        "     are allowed and automatically scrubbed before any cloud call.",
        f"  3. Move the cleaned file back into: {ideas_root}",
        "  4. The automated watcher will detect the updated hash and build it.",
        "",
    ])

    try:
        report_path.write_text("\n".join(lines), encoding="utf-8")
        return dest, report_path, ""
    except Exception as exc:
        return dest, None, f"Moved file to {dest}, but failed writing report: {exc}"


def _extract_json_obj(raw: str) -> dict | None:
    text = raw.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
    if m:
        text = m.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        obj = json.loads(text[start:end + 1])
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _heuristic_plan(stem: str, sanitized_text: str) -> dict:
    title = stem.replace("_", " ").replace("-", " ").strip().title() or "Untitled KB Article"
    low = sanitized_text.lower()
    has_admin = any(k in low for k in ["technician", "tech ", "delete the local", "home folder", "local admin", "jamf pro", "sudo ", "laps"])
    has_user = any(k in low for k in ["student", "staff", "login screen", "self service", "company portal", "papercut", "chromebook"])

    if has_admin and has_user:
        return {
            "is_series": True,
            "series_title": title,
            "rationale": "Heuristic split: file contains both end-user self-service steps and internal TIS technician recovery steps.",
            "articles": [
                {
                    "title": f"{title} (Staff & Student Guide)",
                    "audience": "external",
                    "template": "",
                    "summary": f"End-user self-service guide derived from {stem}.",
                    "focused_notes": sanitized_text,
                },
                {
                    "title": f"{title} (Internal TIS Runbook)",
                    "audience": "internal",
                    "template": "internal-tis-documentation-template",
                    "summary": f"Internal TIS technician troubleshooting runbook derived from {stem}.",
                    "focused_notes": sanitized_text,
                },
            ],
        }
    audience = "internal" if (has_admin and not has_user) else "external"
    return {
        "is_series": False,
        "series_title": title,
        "rationale": "Single focused article.",
        "articles": [{
            "title": title,
            "audience": audience,
            "template": "",
            "summary": f"Freshservice KB article derived from {stem}.",
            "focused_notes": sanitized_text,
        }],
    }


def _plan_articles_from_file(
    stem: str,
    sanitized_text: str,
    org_cfg: dict,
    templates_meta: list[dict],
    planner_provider: str,
    max_articles: int,
) -> dict:
    if planner_provider == "heuristic":
        return _heuristic_plan(stem, sanitized_text)

    tpl_lines = "\n".join(
        f"- {t['id']} [{t.get('audience', 'both')}]: {t.get('use_case', '')}"
        for t in templates_meta
    )
    prompt = f"""Analyze the sanitized K-12 IT notes below and plan the exact Freshservice Knowledge Base article OR multi-article series to generate from this file.

AVAILABLE FRESHSERVICE TEMPLATES:
{tpl_lines}

RULES:
1. HEADLESS SINGLE-TURN EXECUTION: Do NOT create files, do NOT write implementation_plan.md, and do NOT ask questions. Return ONLY valid raw JSON (no markdown fences, no commentary).
2. Decide cleanly:
   - Return 1 article if the file describes a single focused topic for one audience.
   - Return 2 linked articles (external + internal) if the file mixes end-user steps with technician/admin-only recovery steps.
   - Return a multi-article series (2 to {max_articles} articles max) if the file clearly outlines multiple distinct guides, workflows, or sequential parts.
3. For each planned article, pick the best matching template id from AVAILABLE FRESHSERVICE TEMPLATES above, set audience to "external" or "internal", and copy/organize the relevant facts from the source notes into focused_notes without inventing org-specific URLs, servers, or credentials.
4. Keep every detail strictly grounded in the source notes; mark missing environment specifics as [VERIFY IN ENV].

REQUIRED JSON SCHEMA:
{{
  "is_series": true or false,
  "series_title": "Short overall topic or series name",
  "rationale": "One sentence explaining why 1 article vs a series was chosen",
  "articles": [
    {{
      "title": "Clear KB article title",
      "audience": "external" or "internal",
      "template": "one of the template ids listed above",
      "summary": "1-2 sentence goal of this article",
      "focused_notes": "Detailed, self-contained sanitized notes and steps for this specific article"
    }}
  ]
}}

SOURCE FILE STEM: {stem}
SANITIZED CONTENT:
{sanitized_text[:18000]}
"""
    try:
        if planner_provider == "local":
            raw = generate_local_ollama(org_cfg, "Return ONLY valid raw JSON matching the requested schema.", prompt)
        else:
            raw = generate_gemini_agy(prompt)
        parsed = _extract_json_obj(raw)
    except Exception as exc:
        print(f"  [WARN] AI planner failed ({exc}); falling back to heuristic split.")
        return _heuristic_plan(stem, sanitized_text)

    if not parsed or not isinstance(parsed.get("articles"), list) or not parsed["articles"]:
        print("  [WARN] Planner returned invalid JSON; falling back to heuristic split.")
        return _heuristic_plan(stem, sanitized_text)

    cleaned_articles = []
    valid_tpls = {t["id"] for t in templates_meta}
    for item in parsed["articles"][:max_articles]:
        if not isinstance(item, dict) or not item.get("title"):
            continue
        aud = str(item.get("audience", "external")).strip().lower()
        if aud not in {"external", "internal"}:
            aud = "external"
        tpl = str(item.get("template", "")).strip()
        if tpl not in valid_tpls:
            tpl = ""
        fnotes = str(item.get("focused_notes", "")).strip() or sanitized_text
        cleaned_articles.append({
            "title": str(item["title"]).strip()[:110],
            "audience": aud,
            "template": tpl,
            "summary": str(item.get("summary", "")).strip(),
            "focused_notes": fnotes,
        })

    if not cleaned_articles:
        return _heuristic_plan(stem, sanitized_text)

    return {
        "is_series": bool(parsed.get("is_series")) or len(cleaned_articles) > 1,
        "series_title": str(parsed.get("series_title") or stem).strip(),
        "rationale": str(parsed.get("rationale") or "").strip(),
        "articles": cleaned_articles,
    }


def _write_series_bundle(
    kdir: pathlib.Path,
    profile_dir: pathlib.Path,
    source_rel: str,
    plan: dict,
    built_results: list[dict],
) -> pathlib.Path:
    series_slug = _slugify(plan.get("series_title") or pathlib.Path(source_rel).stem)
    sdir = kdir / "outputs" / f"series_{series_slug}"
    sdir.mkdir(parents=True, exist_ok=True)

    _save_json(sdir / "series_plan.json", {
        "source_file": source_rel,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "plan": plan,
        "built_articles": built_results,
    })

    rows = []
    for idx, res in enumerate(built_results, 1):
        folder_name = pathlib.Path(res["out_dir"]).name
        rows.append(
            f"<tr>"
            f"<td>{idx}</td>"
            f"<td><strong>{html.escape(res['title'])}</strong></td>"
            f"<td>{html.escape(res['audience'])}</td>"
            f"<td>{html.escape(res['template'])}</td>"
            f"<td>Privacy: {'PASS' if res['privacy_pass'] else 'BLOCKED'} | WCAG: {'PASS' if res['a11y_pass'] else 'WARN'}</td>"
            f"<td><a href=\"../{html.escape(folder_name)}/preview.html\">Open Preview</a> | "
            f"<a href=\"../{html.escape(folder_name)}/freshservice_paste.html\">Freshservice HTML</a></td>"
            f"</tr>"
        )

    index_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>KB Series: {html.escape(plan.get('series_title', series_slug))}</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 120 120'%3E%3Crect x='4' y='4' width='112' height='112' rx='24' fill='%230d1117' stroke='%2330363d' stroke-width='3'/%3E%3Cpath d='M60 20 C42 20 28 34 28 52 C28 74 60 100 60 100 C60 100 92 74 92 52 C92 34 78 20 60 20 Z' fill='none' stroke='%2358a6ff' stroke-width='6'/%3E%3Ccircle cx='60' cy='52' r='11' fill='%233fb950'/%3E%3C/svg%3E" />
<style>
  body {{ font-family: Segoe UI, Arial, sans-serif; max-width: 980px; margin: 24px auto; padding: 0 16px; color: #1f2937; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 16px; }}
  th, td {{ border: 1px solid #d1d5db; padding: 10px 12px; text-align: left; }}
  th {{ background: #f3f4f6; }}
  .meta {{ background: #f9fafb; border-left: 4px solid #F33735; padding: 12px 16px; margin-bottom: 16px; }}
</style>
</head>
<body>
  <h1>KB Series: {html.escape(plan.get('series_title', series_slug))}</h1>
  <div class="meta">
    <div><strong>Source Idea File:</strong> {html.escape(source_rel)}</div>
    <div><strong>Planner Rationale:</strong> {html.escape(plan.get('rationale', ''))}</div>
    <div><strong>Generated:</strong> {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
  </div>
  <table>
    <thead>
      <tr>
        <th scope="col">#</th>
        <th scope="col">Article Title</th>
        <th scope="col">Audience</th>
        <th scope="col">Template</th>
        <th scope="col">Audits</th>
        <th scope="col">Outputs</th>
      </tr>
    </thead>
    <tbody>
      {''.join(rows)}
    </tbody>
  </table>
</body>
</html>
"""
    (sdir / "series_index.html").write_text(index_html, encoding="utf-8")
    mirror_folder(sdir, profile_dir)
    return sdir


def scan_ideas_folder(
    prof_name: str,
    profile_dir: pathlib.Path,
    build_cb,
    provider: str = "gemini",
    plan_only: bool = False,
    force: bool = False,
    max_articles: int = 6,
    notify: bool = False,
    folder_override: str | None = None,
) -> dict:
    org_cfg = _load_json(profile_dir / "org_context.json", {})
    check_provider_allowed(org_cfg, provider)

    ideas_root_str = (folder_override or org_cfg.get("kb_drive_ideas_dir") or "").strip()
    if not ideas_root_str:
        raise SystemExit("No kb_drive_ideas_dir configured in org_context.json.")
    ideas_root = pathlib.Path(ideas_root_str)

    empty = {"processed": 0, "skipped": 0, "blocked": 0, "quarantined": 0, "built": 0, "archived": 0}
    if ideas_root.anchor and not pathlib.Path(ideas_root.anchor).exists():
        print(f"[Work KB | {prof_name}] Drive '{ideas_root.anchor}' is not mounted. Start Google Drive for Desktop and retry.")
        return empty
    if not ideas_root.exists():
        print(f"[Work KB | {prof_name}] Ideas folder not found yet: {ideas_root}")
        return empty

    kdir = profile_dir / "work_kb"
    lock_file = _acquire_watcher_lock(kdir)
    if lock_file is None:
        print(f"[Work KB | {prof_name}] Another scan-ideas run is already active; skipping tick.")
        return empty
    try:
        return _scan_ideas_locked(
            prof_name, profile_dir, kdir, org_cfg, ideas_root, build_cb,
            provider, plan_only, force, max_articles, notify
        )
    finally:
        lock_file.unlink(missing_ok=True)


def _scan_ideas_locked(
    prof_name: str,
    profile_dir: pathlib.Path,
    kdir: pathlib.Path,
    org_cfg: dict,
    ideas_root: pathlib.Path,
    build_cb,
    provider: str,
    plan_only: bool,
    force: bool,
    max_articles: int,
    notify: bool,
) -> dict:
    state_path = kdir / "ideas_inbox_state.json"
    state = _load_json(state_path, {"files": {}})
    blog_path = kdir / "ideas_backlog.json"
    blog = _load_json(blog_path, {"next_id": 1, "ideas": []})
    tpl_man = _load_json(kdir / "templates" / "template_manifest.json", {"templates": []})
    templates_meta = tpl_man.get("templates", [])

    planner_provider = "heuristic" if provider == "copilot_pack" else provider

    # Collect active files while ignoring ideas/processed/, ideas/blocked_pii/, and hidden/temp files
    candidates = []
    for f in sorted(ideas_root.rglob("*")):
        if not f.is_file():
            continue
        rel_parts = f.relative_to(ideas_root).parts
        if not rel_parts:
            continue
        if rel_parts[0].lower() in MANAGED_SUBDIRS:
            continue
        if f.name.lower() in IGNORED_NAMES or f.name.lower().startswith("_readme") or f.name.startswith("~$"):
            continue
        if any(part.startswith(".") for part in rel_parts):
            continue
        candidates.append(f)

    summary = {"processed": 0, "skipped": 0, "blocked": 0, "quarantined": 0, "built": 0, "archived": 0}
    if not candidates:
        print(f"[Work KB | {prof_name}] No pending files in {ideas_root} (excluding '{ARCHIVE_SUBDIR}/' and '{BLOCKED_SUBDIR}/').")
        return summary

    signal_notes = []

    for f in candidates:
        rel = f.relative_to(ideas_root).as_posix()
        ext = f.suffix.lower()

        if ext == ".gdoc":
            print(f"  [SKIP .gdoc] {rel} -> Google Docs shortcut cannot be read offline. Save/Export as .docx, .txt, or .md in this folder.")
            summary["skipped"] += 1
            continue
        if ext not in SUPPORTED_EXTS:
            summary["skipped"] += 1
            continue

        if not force and (time.time() - f.stat().st_mtime) < 15:
            print(f"  [SETTLING] {rel} modified less than 15s ago; waiting for Google Drive sync to finish.")
            summary["skipped"] += 1
            continue

        digest = _file_sha256_16(f)
        prev = state["files"].get(rel)
        if prev and prev.get("sha256_16") == digest and not force:
            prev_status = prev.get("status")
            if prev_status == "built":
                if not plan_only:
                    arch_dest, arch_err = _archive_processed_file(f, ideas_root)
                    if arch_dest:
                        prev["archived_to"] = arch_dest.relative_to(ideas_root).as_posix()
                        prev["archived_at"] = datetime.datetime.now().isoformat(timespec="seconds")
                        _save_json(state_path, state)
                        print(f"  [ARCHIVED] Moved previously built '{rel}' -> {arch_dest}")
                        summary["archived"] += 1
                    else:
                        print(f"  [WARN] Could not archive previously built '{rel}': {arch_err}")
                        summary["skipped"] += 1
                else:
                    summary["skipped"] += 1
                continue
            if prev_status == "blocked_pii":
                if not plan_only:
                    q_dest, q_rep, q_err = _quarantine_blocked_file(
                        f, ideas_root, rel, digest, prev.get("blockers", []), prev.get("warnings", [])
                    )
                    if q_dest:
                        prev["quarantined_to"] = q_dest.relative_to(ideas_root).as_posix()
                        prev["report_path"] = q_rep.relative_to(ideas_root).as_posix() if q_rep else ""
                        prev["quarantined_at"] = datetime.datetime.now().isoformat(timespec="seconds")
                        _save_json(state_path, state)
                        print(f"  [QUARANTINED] Moved previously PII-blocked '{rel}' -> {q_dest}")
                        if q_rep:
                            print(f"  [REPORT] Written -> {q_rep}")
                        summary["quarantined"] += 1
                    else:
                        print(f"  [WARN] Could not quarantine previously blocked '{rel}': {q_err}")
                        summary["skipped"] += 1
                else:
                    summary["skipped"] += 1
                continue
            if plan_only and prev_status == "planned":
                summary["skipped"] += 1
                continue

        print(f"\n[IDEA FILE] {rel} (sha:{digest})")
        media_dir = kdir / "outputs" / f"inbox_{_slugify(f.stem)}_{digest[:6]}_media"
        try:
            ing = ingest_note_file(f, media_dir)
        except Exception as exc:
            print(f"  [ERROR] Could not read {rel}: {exc}")
            continue

        raw_text = (ing.get("text") or "").strip()
        if not raw_text:
            print(f"  [SKIP] Empty file: {rel}")
            summary["skipped"] += 1
            continue

        # Pre-flight Org Privacy Gate BEFORE any planner/LLM call
        priv = scan_and_sanitize(raw_text, profile_dir, audience="internal")
        if not priv.passed:
            print("  [BLOCKED] Org Privacy Gate rejected this file before cloud planning:")
            for b in priv.blockers:
                print(f"    - {b}")

            q_rel = ""
            rep_rel = ""
            if not plan_only:
                q_dest, q_rep, q_err = _quarantine_blocked_file(
                    f, ideas_root, rel, digest, priv.blockers, priv.warnings
                )
                if q_dest:
                    q_rel = q_dest.relative_to(ideas_root).as_posix()
                    rep_rel = q_rep.relative_to(ideas_root).as_posix() if q_rep else ""
                    summary["quarantined"] += 1
                    print(f"  [QUARANTINED] Moved blocked file -> {q_dest}")
                    if q_rep:
                        print(f"  [REPORT] Reason report written -> {q_rep}")
                if q_err:
                    print(f"  [WARN] Quarantine issue for '{rel}': {q_err}")
            else:
                print(f"  [PLAN-ONLY] File left in place; run without --plan-only to quarantine into {BLOCKED_SUBDIR}/.")

            state["files"][rel] = {
                "sha256_16": digest,
                "status": "blocked_pii",
                "blockers": priv.blockers,
                "warnings": priv.warnings,
                "quarantined_to": q_rel,
                "report_path": rep_rel,
                "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            }
            _save_json(state_path, state)
            summary["blocked"] += 1
            q_note = f" -> quarantined to {q_rel} (report: {rep_rel})" if q_rel else ""
            signal_notes.append(f"BLOCKED PII in '{rel}' ({len(priv.blockers)} issue(s)){q_note}")
            continue

        flagged_imgs = [m for m in ing.get("image_metadata", []) if m.get("pii_detected")]
        if flagged_imgs:
            print("  [BLOCKED] Screenshot Privacy Gate detected visible PII in extracted image(s):")
            findings_list = []
            for m in flagged_imgs:
                desc = f"{m['filename']}: {'; '.join(m.get('pii_findings', [])) or 'Visible PII detected'}"
                findings_list.append(desc)
                print(f"    - {desc}")
            state["files"][rel] = {
                "sha256_16": digest,
                "status": "blocked_image_pii",
                "blockers": findings_list,
                "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            }
            _save_json(state_path, state)
            summary["blocked"] += 1
            signal_notes.append(f"BLOCKED IMAGE PII in '{rel}' ({len(flagged_imgs)} screenshot(s))")
            continue

        if ing.get("images") and media_dir.exists():
            vis_ok = sum(1 for m in ing.get("image_metadata", []) if m.get("vision_status") == "ok")
            print(f"  Vision Alt-Text: {len(ing['images'])} image(s) metadata-stripped & captioned locally ({vis_ok} via vision)")
            mirror_folder(media_dir, profile_dir)

        plan = _plan_articles_from_file(
            stem=f.stem,
            sanitized_text=priv.sanitized_text,
            org_cfg=org_cfg,
            templates_meta=templates_meta,
            planner_provider=planner_provider,
            max_articles=max_articles,
        )
        arts = plan["articles"]
        kind = f"SERIES ({len(arts)} articles)" if len(arts) > 1 else "SINGLE ARTICLE"
        print(f"  Plan: {kind} | {plan.get('series_title', f.stem)}")
        if plan.get("rationale"):
            print(f"  Rationale: {plan['rationale']}")

        created_ids = []
        series_outline = "\n".join(
            f"  Part {idx}: {a['title']} ({a['audience']}) - {a.get('summary', '')}"
            for idx, a in enumerate(arts, 1)
        )

        for idx, a in enumerate(arts, 1):
            idea_id = blog["next_id"]
            blog["next_id"] = idea_id + 1
            blog["ideas"].append({
                "id": idea_id,
                "title": a["title"],
                "audience": a["audience"],
                "template_hint": a.get("template", ""),
                "recommend_split": False,
                "source_file": rel,
                "source_sha256": digest,
                "series_title": plan.get("series_title", "") if len(arts) > 1 else "",
                "series_part": f"{idx}/{len(arts)}" if len(arts) > 1 else "",
                "notes": [a["focused_notes"]],
                "images": list(ing.get("images", [])),
                "image_metadata": list(ing.get("image_metadata", [])),
                "status": "planned",
                "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
            })
            created_ids.append((idea_id, idx, a))
            print(f"    -> Queued Idea #{idea_id} [{a['audience']}] (tpl={a.get('template') or 'auto'}): {a['title']}")

        _save_json(blog_path, blog)
        summary["processed"] += 1

        if plan_only:
            state["files"][rel] = {
                "sha256_16": digest,
                "status": "planned",
                "idea_ids": [cid for cid, _, _ in created_ids],
                "series_title": plan.get("series_title", ""),
                "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            }
            _save_json(state_path, state)
            continue

        built_results = []
        for idea_id, idx, a in created_ids:
            series_ctx = ""
            if len(arts) > 1:
                series_ctx = (
                    f"\nSERIES CONTEXT: This is Part {idx} of {len(arts)} in the series '{plan['series_title']}'.\n"
                    f"Full series map:\n{series_outline}\n"
                    f"Focus strictly on this part's scope and briefly reference sibling articles under Additional Help where helpful."
                )
            try:
                res = build_cb(
                    idea_id=idea_id,
                    prof_name=prof_name,
                    profile_dir=profile_dir,
                    audience=a["audience"],
                    template=a.get("template") or None,
                    provider=provider,
                    series_context=series_ctx,
                    strict_template=False,
                )
                if res:
                    built_results.append(res)
                    summary["built"] += 1
            except Exception as exc:
                print(f"  [ERROR] Failed building Idea #{idea_id} ({a['title']}): {exc}")

        if len(built_results) > 1:
            sdir = _write_series_bundle(kdir, profile_dir, rel, plan, built_results)
            print(f"  Series Index written & mirrored -> {sdir / 'series_index.html'}")

        all_built = len(created_ids) > 0 and len(built_results) == len(created_ids)
        archived_rel = ""
        if all_built:
            arch_dest, arch_err = _archive_processed_file(f, ideas_root)
            if arch_dest:
                archived_rel = arch_dest.relative_to(ideas_root).as_posix()
                summary["archived"] += 1
                print(f"  [ARCHIVED] Moved source file -> {arch_dest}")
            else:
                print(f"  [WARN] Built successfully, but could not move '{rel}' to {ARCHIVE_SUBDIR}/: {arch_err}")

        state["files"][rel] = {
            "sha256_16": digest,
            "status": "built" if all_built else "partial",
            "idea_ids": [cid for cid, _, _ in created_ids],
            "series_title": plan.get("series_title", ""),
            "archived_to": archived_rel,
            "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        _save_json(state_path, state)
        arch_note = f" -> archived to {archived_rel}" if archived_rel else ""
        signal_notes.append(f"'{rel}' -> {len(built_results)}/{len(created_ids)} article(s) built & synced{arch_note}")

    print(
        f"\n[Work KB | {prof_name}] Ideas Scan Complete: "
        f"processed={summary['processed']}, built={summary['built']}, archived={summary['archived']}, "
        f"quarantined={summary['quarantined']}, skipped={summary['skipped']}, blocked_pii={summary['blocked']}"
    )

    if signal_notes:
        _append_watcher_log(kdir, " | ".join(signal_notes))
    if notify and signal_notes:
        _notify_signal("[Work KB | Ideas Watcher] " + " | ".join(signal_notes))

    return summary