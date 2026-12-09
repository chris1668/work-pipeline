import datetime
import json
import pathlib
import re

from core.privacy_gate import scan_and_sanitize, rehydrate
from core.docx_ingest import ingest_note_file
from core.provider_router import check_provider_allowed, generate_local_ollama, generate_gemini_agy
from modules.work_kb.a11y_gate import audit_html, clean_freshservice_fragment
from modules.work_kb.template_sync import sync_templates_inbox
from modules.work_kb.drive_sync import mirror_folder, sync_all_outputs
from modules.work_kb.idea_scanner import scan_ideas_folder
from adapters.freshservice_html import write_dual_outputs


def _load_json(path: pathlib.Path, default):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else default


def _save_json(path: pathlib.Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _slugify(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")[:60] or "article"


def _kb_dir(profile_dir: pathlib.Path) -> pathlib.Path:
    d = profile_dir / "work_kb"
    (d / "templates").mkdir(parents=True, exist_ok=True)
    (d / "outputs").mkdir(parents=True, exist_ok=True)
    return d


def _extract_html_fragment(raw: str) -> str:
    text = raw.strip()
    m = re.search(r"```(?:html|htm)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
    if m:
        text = m.group(1).strip()
    first_tag = text.find("<")
    last_tag = text.rfind(">")
    if first_tag != -1 and last_tag != -1 and last_tag > first_tag:
        text = text[first_tag:last_tag + 1]
    return clean_freshservice_fragment(text)


def _report_drive_mirror(local_dir: pathlib.Path, profile_dir: pathlib.Path) -> pathlib.Path | None:
    dest, err = mirror_folder(local_dir, profile_dir)
    if dest:
        print(f"  Google Drive Sync: {dest}")
    elif err:
        print(f"  [WARN] Google Drive Sync: {err}")
    return dest


def cmd_templates_list(args, prof_name: str, profile_dir: pathlib.Path):
    kdir = _kb_dir(profile_dir)
    man = _load_json(kdir / "templates" / "template_manifest.json", {"templates": []})
    print(f"[Work KB | Profile: {prof_name}] Registered Freshservice Templates ({len(man['templates'])}):")
    if not man["templates"]:
        print("  (none yet - drop .txt/.html files in templates_inbox/ and run: work kb template-sync)")
        return
    for t in man["templates"]:
        lock = " [LOCKED]" if t.get("manual_override") else ""
        print(f"  - {t['id']} [{t['audience']}]{lock}: {t['use_case']} (headings={t.get('headings', [])}, a11y_pass={t.get('a11y_pass')})")


def cmd_template_sync(args, prof_name: str, profile_dir: pathlib.Path):
    sync_templates_inbox(prof_name, profile_dir, force=args.force)


def cmd_sync_drive(args, prof_name: str, profile_dir: pathlib.Path):
    count, root, err = sync_all_outputs(profile_dir)
    if err:
        print(f"[Work KB | {prof_name}] Drive sync skipped: {err}")
        return
    print(f"[Work KB | {prof_name}] Synced {count} generated folder(s) -> {root}")


def cmd_template_add(args, prof_name: str, profile_dir: pathlib.Path):
    tdir = _kb_dir(profile_dir) / "templates"
    if args.file:
        raw = pathlib.Path(args.file).read_text(encoding="utf-8-sig", errors="replace")
    elif args.html:
        raw = args.html
    else:
        raise SystemExit("Provide --file <path.html> or --html '<markup>'.")

    cleaned = clean_freshservice_fragment(raw)
    a11y = audit_html(cleaned)
    dest = tdir / f"{args.id}.html"
    dest.write_text(cleaned, encoding="utf-8")

    man_path = tdir / "template_manifest.json"
    man = _load_json(man_path, {"templates": []})
    man["templates"] = [t for t in man["templates"] if t["id"] != args.id]
    man["templates"].append({
        "id": args.id,
        "file": dest.name,
        "audience": args.audience,
        "use_case": args.use_case,
        "headings": a11y["heading_sequence"],
        "a11y_pass": a11y["passed"],
        "a11y_warnings": a11y["warnings"],
        "manual_override": True,
        "added_at": datetime.datetime.now().isoformat(timespec="seconds"),
    })
    _save_json(man_path, man)
    print(f"[Work KB] Saved template '{args.id}' ({args.audience}) -> {dest}")
    print(f"Baseline A11y: pass={a11y['passed']} | headings={a11y['heading_sequence']} | issues={a11y['issues']}")


def cmd_idea_add(args, prof_name: str, profile_dir: pathlib.Path):
    priv = scan_and_sanitize(args.text, profile_dir, audience=args.audience)
    if not priv.passed:
        print("[Work KB] BLOCKED by K-12 Privacy Gate:")
        for b in priv.blockers:
            print(f"  - {b}")
        raise SystemExit(2)

    blog_path = _kb_dir(profile_dir) / "ideas_backlog.json"
    blog = _load_json(blog_path, {"next_id": 1, "ideas": []})
    idea_id = blog["next_id"]
    blog["next_id"] = idea_id + 1

    low = args.text.lower()
    has_admin = any(k in low for k in ["technician", "tech ", "delete", "reset the local", "home folder", "admin", "jamf pro", "sudo"])
    has_user = any(k in low for k in ["student", "staff", "login screen", "self service", "company portal", "papercut"])
    recommend_split = has_admin and has_user

    entry = {
        "id": idea_id,
        "title": args.title or args.text[:72].strip(),
        "audience": args.audience,
        "recommend_split": recommend_split,
        "notes": [priv.sanitized_text],
        "images": [],
        "status": "draft_idea",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    blog["ideas"].append(entry)
    _save_json(blog_path, blog)

    print(f"[Work KB] Logged Idea #{idea_id} ({args.audience}) - {entry['title']}")
    if recommend_split:
        print("RECOMMENDATION: Covers both end-user steps and tech-only recovery. Build TWO linked Work KB articles:")
        print(f"  1) work kb build {idea_id} --audience external")
        print(f"  2) work kb build {idea_id} --audience internal")
    if priv.placeholders_applied:
        print(f"Sanitized tokens applied: {priv.placeholders_applied}")


def cmd_ideas_list(args, prof_name: str, profile_dir: pathlib.Path):
    blog = _load_json(_kb_dir(profile_dir) / "ideas_backlog.json", {"ideas": []})
    print(f"[Work KB | Profile: {prof_name}] Backlog ({len(blog['ideas'])} items):")
    for i in blog["ideas"]:
        split_tag = " [SPLIT REC]" if i.get("recommend_split") else ""
        ser_tag = f" [SERIES {i['series_part']}]" if i.get("series_part") else ""
        print(f"  #{i['id']} [{i['audience']} | {i['status']}]{split_tag}{ser_tag}: {i['title']} (notes={len(i['notes'])}, imgs={len(i['images'])})")


def cmd_ingest(args, prof_name: str, profile_dir: pathlib.Path):
    src = pathlib.Path(args.file)
    kdir = _kb_dir(profile_dir)
    blog_path = kdir / "ideas_backlog.json"
    blog = _load_json(blog_path, {"next_id": 1, "ideas": []})

    if args.idea:
        matches = [i for i in blog["ideas"] if i["id"] == args.idea]
        if not matches:
            raise SystemExit(f"Work KB Idea #{args.idea} not found.")
        idea = matches[0]
    else:
        idea = {
            "id": blog["next_id"],
            "title": src.stem.replace("_", " ").replace("-", " ").title(),
            "audience": args.audience,
            "recommend_split": False,
            "notes": [],
            "images": [],
            "status": "ingested",
            "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        blog["next_id"] += 1
        blog["ideas"].append(idea)

    media_dir = kdir / "outputs" / f"idea_{idea['id']}_media"
    res = ingest_note_file(src, media_dir)
    priv = scan_and_sanitize(res["text"], profile_dir, audience=idea["audience"])
    if not priv.passed:
        print("[Work KB] BLOCKED by K-12 Privacy Gate during ingest:")
        for b in priv.blockers:
            print(f"  - {b}")
        raise SystemExit(2)

    flagged_imgs = [m for m in res.get("image_metadata", []) if m.get("pii_detected")]
    if flagged_imgs:
        print("[Work KB] BLOCKED by Screenshot Privacy Gate during ingest (kept strictly local):")
        for m in flagged_imgs:
            print(f"  - {m['filename']}: {'; '.join(m.get('pii_findings', [])) or 'Visible PII detected'}")
        raise SystemExit(2)

    idea["notes"].append(priv.sanitized_text)
    idea["images"].extend(res["images"])
    idea.setdefault("image_metadata", []).extend(res.get("image_metadata", []))
    _save_json(blog_path, blog)
    vis_ok = sum(1 for m in res.get("image_metadata", []) if m.get("vision_status") == "ok")
    print(f"[Work KB] Ingested '{src.name}' into Idea #{idea['id']} (images={len(res['images'])}, vision_alt={vis_ok}, privacy=PASS).")
    if res["images"] and media_dir.exists():
        _report_drive_mirror(media_dir, profile_dir)


def _select_template(
    kdir: pathlib.Path,
    template_id: str | None,
    audience: str,
    title: str = "",
    notes: str = "",
    strict_template: bool = True,
) -> tuple[str, str]:
    tdir = kdir / "templates"
    man = _load_json(tdir / "template_manifest.json", {"templates": []})
    by_id = {t["id"]: t for t in man.get("templates", [])}

    def _read(tid: str) -> tuple[str, str]:
        return tid, (tdir / by_id[tid]["file"]).read_text(encoding="utf-8-sig")

    if template_id:
        if template_id in by_id:
            return _read(template_id)
        if strict_template:
            raise SystemExit(f"Work KB template '{template_id}' not found. Available: {sorted(by_id.keys())}")

    low = (title + " " + notes).lower()

    if audience == "internal":
        for tid, meta in by_id.items():
            if meta.get("audience") == "internal" or "internal" in tid:
                return _read(tid)

    os_hits = sum([
        bool(re.search(r"\b(windows|win11|win 11|company portal)\b", low)),
        bool(re.search(r"\b(macos|mac os|macbook|osx|self service|jamf)\b", low)),
        bool(re.search(r"\b(chromebook|chromeos|chrome os)\b", low)),
    ])
    if os_hits >= 2 and "accordion-style-guide-template" in by_id:
        return _read("accordion-style-guide-template")

    if any(k in low for k in ["training resource", "resource link", "useful links", "directory of links"]) and "resource-links-templates" in by_id:
        return _read("resource-links-templates")

    has_steps = any(k in low for k in ["step", "install", "click", "sign in", "log in", "reset", "open ", "select ", "how to"])
    if not has_steps and any(k in low for k in ["policy", "overview", "about ", "what is", "faq", "informational"]) and "informational-article-template" in by_id:
        return _read("informational-article-template")

    if "basic-how-to-guide-template" in by_id:
        return _read("basic-how-to-guide-template")

    for t in man.get("templates", []):
        if t.get("audience") in {audience, "both"}:
            return _read(t["id"])

    fallback = "<h2>Summary</h2><p>Summary.</p><h2>Steps</h2><ol><li>Step 1</li></ol>"
    return "default-accessible-fallback", fallback


def run_build_for_idea(
    idea_id: int,
    prof_name: str,
    profile_dir: pathlib.Path,
    audience: str | None = None,
    template: str | None = None,
    provider: str = "gemini",
    series_context: str = "",
    strict_template: bool = True,
) -> dict | None:
    kdir = _kb_dir(profile_dir)
    org_cfg = _load_json(profile_dir / "org_context.json", {})
    check_provider_allowed(org_cfg, provider)

    blog_path = kdir / "ideas_backlog.json"
    blog = _load_json(blog_path, {"ideas": []})
    matches = [i for i in blog["ideas"] if i["id"] == idea_id]
    if not matches:
        raise SystemExit(f"Work KB Idea #{idea_id} not found.")
    idea = matches[0]
    eff_audience = audience or idea["audience"]

    priv = scan_and_sanitize("\n\n".join(idea["notes"]), profile_dir, audience="internal")
    if not priv.passed:
        print("[Work KB] BUILD BLOCKED by K-12 Privacy Gate:")
        for b in priv.blockers:
            print(f"  - {b}")
        raise SystemExit(2)

    tpl_choice = template or idea.get("template_hint") or None
    tpl_id, tpl_html = _select_template(
        kdir, tpl_choice, eff_audience, idea["title"], priv.sanitized_text, strict_template=strict_template
    )
    img_hint = ""
    img_meta = list(idea.get("image_metadata") or [])
    if not img_meta and idea.get("images"):
        seen_manifests = set()
        for img_p in idea["images"]:
            mp = pathlib.Path(img_p).parent / "alt_text_manifest.json"
            if mp.exists() and str(mp) not in seen_manifests:
                seen_manifests.add(str(mp))
                img_meta.extend(_load_json(mp, {}).get("images", []))
    flagged_imgs = [m for m in img_meta if m.get("pii_detected")]
    if flagged_imgs:
        print("[Work KB] BUILD BLOCKED by Screenshot Privacy Gate (blur/replace flagged images first):")
        for m in flagged_imgs:
            print(f"  - {m.get('filename')}: {'; '.join(m.get('pii_findings', [])) or 'Visible PII detected'}")
        raise SystemExit(2)
    if img_meta:
        lines = [f'  - {m["filename"]}: alt="{m["alt_text"]}"' for m in img_meta]
        img_hint = (
            "\nPlace each extracted screenshot at its matching [IMAGE: filename] step using "
            '<img src="[UPLOAD: filename]" alt="..." /> with these verified WCAG alt texts:\n'
            + "\n".join(lines)
        )
    elif idea.get("images"):
        names = [pathlib.Path(x).name for x in idea["images"]]
        img_hint = f'\nInclude image placeholders with descriptive WCAG alt text for: {names} using <img src="[UPLOAD: filename]" alt="..." />.'

    audience_guard = (
        "6. EXTERNAL AUDIENCE FIREWALL: Write ONLY end-user-safe steps in plain English. OMIT all technician-only/admin actions (local user deletion, home folder recovery, Jamf Pro, sudo, local admin resets). Tell the user to submit an IT Support ticket if self-service steps fail."
        if eff_audience == "external"
        else "6. INTERNAL TIS RUNBOOK: Organize troubleshooting into clear technician escalation tiers with exact verification checkpoints."
    )

    prompt = f"""Draft a polished Freshservice Solutions Work KB article.
Audience: {eff_audience} ({org_cfg.get('audiences', {}).get(eff_audience, '')})
Environment Stack: {', '.join(org_cfg.get('tech_stack', []))}
Title: {idea['title']}

Rules:
1. Preserve the exact HTML structure, inline classes/styles (including exact color codes like #F33735), and section headings of the TEMPLATE below. Replace all placeholder text with complete, accurate, professional content.
2. HEADLESS SINGLE-TURN EXECUTION: Do NOT create files, do NOT write an implementation_plan.md, and do NOT ask clarifying questions. Proceed immediately using defaults (preserve template inline colors verbatim and use [VERIFY IN ENV] for unknown internal names). Output ONLY the clean HTML fragment (no markdown fences, no commentary, no <html>/<body> wrapper).
3. Enforce WCAG 2.1 AA: sequential headings (never skip heading levels), <th scope="col"> on tables, descriptive link labels (never 'click here'), meaningful alt text on every <img>.
4. Mark any org-specific detail not present in the notes as [VERIFY IN ENV].
5. Never include student/staff PII, real usernames, or real credentials.
{audience_guard}{img_hint}{series_context}

TEMPLATE HTML ({tpl_id}):
{tpl_html}

SANITIZED NOTES:
{priv.sanitized_text}
"""

    out_dir = kdir / "outputs" / f"{idea['id']:03d}_{_slugify(idea['title'])}_{eff_audience}"
    out_dir.mkdir(parents=True, exist_ok=True)

    if provider == "copilot_pack":
        pack_path = out_dir / "copilot_prompt.txt"
        pack_path.write_text(prompt, encoding="utf-8")
        _save_json(out_dir / "privacy_audit.json", priv.to_dict())
        print(f"[Work KB] Scrubbed M365 Copilot prompt pack written -> {pack_path} (template={tpl_id})")
        drive_dest = _report_drive_mirror(out_dir, profile_dir)
        idea["status"] = "copilot_pack_ready"
        _save_json(blog_path, blog)
        return {
            "idea_id": idea["id"],
            "title": idea["title"],
            "audience": eff_audience,
            "template": tpl_id,
            "out_dir": str(out_dir),
            "drive_dir": str(drive_dest) if drive_dest else "",
            "privacy_pass": True,
            "a11y_pass": True,
        }

    if provider == "local":
        raw_reply = generate_local_ollama(org_cfg, "Return ONLY the clean WCAG 2.1 AA Freshservice HTML fragment matching the provided template.", prompt)
    else:
        raw_reply = generate_gemini_agy(prompt)

    draft_html = _extract_html_fragment(raw_reply)
    low_html = draft_html.lower()
    if "implementation_plan.md" in low_html or not any(tag in low_html for tag in ("<h2", "<h3", "<p", "<div", "<ol", "<ul")):
        raise RuntimeError(
            "Provider returned non-HTML/conversational output instead of a Freshservice HTML fragment:\n"
            + raw_reply[:600]
        )

    final_html = rehydrate(draft_html, profile_dir)
    post_priv = scan_and_sanitize(final_html, profile_dir, audience=eff_audience)
    a11y = audit_html(final_html)

    preview_path, paste_path = write_dual_outputs(out_dir, idea["title"], final_html, post_priv.to_dict(), a11y, provider, tpl_id)
    _save_json(out_dir / "privacy_audit.json", post_priv.to_dict())
    idea["status"] = "built"
    _save_json(blog_path, blog)

    print(f"[Work KB] Built Idea #{idea['id']} ({eff_audience}) | Template: {tpl_id} | Provider: {provider}")
    print(f"  Preview (browser): {preview_path}")
    print(f"  Freshservice HTML: {paste_path}")
    drive_dest = _report_drive_mirror(out_dir, profile_dir)
    print(f"  Privacy Gate: {'PASS' if post_priv.passed else 'BLOCKED'} (warnings={len(post_priv.warnings)}) | WCAG A11y: {'PASS' if a11y['passed'] else 'NEEDS FIX'} (issues={len(a11y['issues'])})")
    if post_priv.warnings:
        for w in post_priv.warnings:
            print(f"    ! Privacy/Audience Warning: {w}")
    if a11y["issues"]:
        for iss in a11y["issues"]:
            print(f"    ! WCAG Issue: {iss}")

    return {
        "idea_id": idea["id"],
        "title": idea["title"],
        "audience": eff_audience,
        "template": tpl_id,
        "out_dir": str(out_dir),
        "drive_dir": str(drive_dest) if drive_dest else "",
        "privacy_pass": post_priv.passed,
        "a11y_pass": a11y["passed"],
    }


def cmd_build(args, prof_name: str, profile_dir: pathlib.Path):
    run_build_for_idea(
        idea_id=args.id,
        prof_name=prof_name,
        profile_dir=profile_dir,
        audience=args.audience,
        template=args.template,
        provider=args.provider,
    )


def cmd_scan_ideas(args, prof_name: str, profile_dir: pathlib.Path):
    scan_ideas_folder(
        prof_name=prof_name,
        profile_dir=profile_dir,
        build_cb=run_build_for_idea,
        provider=args.provider,
        plan_only=args.plan_only,
        force=args.force,
        max_articles=args.max_articles,
        notify=args.notify,
        folder_override=args.folder,
    )


def cmd_render(args, prof_name: str, profile_dir: pathlib.Path):
    kdir = _kb_dir(profile_dir)
    blog = _load_json(kdir / "ideas_backlog.json", {"ideas": []})
    matches = [i for i in blog["ideas"] if i["id"] == args.id]
    title = matches[0]["title"] if matches else f"Work KB Article {args.id}"
    audience = args.audience or (matches[0]["audience"] if matches else "internal")

    raw = pathlib.Path(args.html_file).read_text(encoding="utf-8-sig")
    final_html = rehydrate(_extract_html_fragment(raw), profile_dir)
    post_priv = scan_and_sanitize(final_html, profile_dir, audience=audience)
    a11y = audit_html(final_html)

    out_dir = kdir / "outputs" / f"{args.id:03d}_{_slugify(title)}_{audience}"
    preview_path, paste_path = write_dual_outputs(out_dir, title, final_html, post_priv.to_dict(), a11y, "copilot_import", args.template or "imported")
    _save_json(out_dir / "privacy_audit.json", post_priv.to_dict())
    print(f"[Work KB] Rendered Copilot HTML -> {preview_path} & {paste_path}")
    _report_drive_mirror(out_dir, profile_dir)


def register_subparser(kb_parser):
    sub = kb_parser.add_subparsers(dest="kb_cmd", required=True)
    sub.add_parser("templates", help="List Freshservice Work KB templates").set_defaults(kb_func=cmd_templates_list)
    ts = sub.add_parser("template-sync", aliases=["sync-templates"], help="Auto-import .txt/.html templates from templates_inbox/")
    ts.add_argument("--force", action="store_true")
    ts.set_defaults(kb_func=cmd_template_sync)
    sub.add_parser("sync-drive", help="Mirror all generated Work KB folders to Google Drive").set_defaults(kb_func=cmd_sync_drive)
    sub.add_parser("ideas", help="List Work KB backlog ideas").set_defaults(kb_func=cmd_ideas_list)

    sc = sub.add_parser("scan-ideas", help="Scan Google Drive ideas/ folder, plan single/series articles, build & sync to generated/")
    sc.add_argument("--provider", choices=["local", "gemini", "copilot_pack"], default="gemini")
    sc.add_argument("--plan-only", action="store_true", help="Plan and queue articles in backlog without building HTML yet")
    sc.add_argument("--force", action="store_true", help="Re-process previously scanned files")
    sc.add_argument("--max-articles", type=int, default=6, help="Max articles allowed per idea file (default: 6)")
    sc.add_argument("--notify", action="store_true", help="Ping Signal when new files are processed or blocked")
    sc.add_argument("--folder", help="Override ideas folder path")
    sc.set_defaults(kb_func=cmd_scan_ideas)

    t_add = sub.add_parser("template-add", help="Register a Freshservice HTML template")
    t_add.add_argument("id")
    t_add.add_argument("--audience", choices=["internal", "external", "both"], default="both")
    t_add.add_argument("--use-case", required=True)
    t_add.add_argument("--file")
    t_add.add_argument("--html")
    t_add.set_defaults(kb_func=cmd_template_add)

    idea = sub.add_parser("idea", help="Log a new Work KB idea/problem note")
    idea.add_argument("text")
    idea.add_argument("--title")
    idea.add_argument("--audience", choices=["internal", "external"], default="internal")
    idea.set_defaults(kb_func=cmd_idea_add)

    ing = sub.add_parser("ingest", help="Ingest Notepad .txt/.md or Word/OneNote .docx")
    ing.add_argument("file")
    ing.add_argument("--idea", type=int)
    ing.add_argument("--audience", choices=["internal", "external"], default="internal")
    ing.set_defaults(kb_func=cmd_ingest)

    bld = sub.add_parser("build", help="Draft + audit + render dual Work KB HTML outputs")
    bld.add_argument("id", type=int)
    bld.add_argument("--audience", choices=["internal", "external"])
    bld.add_argument("--template")
    bld.add_argument("--provider", choices=["local", "gemini", "copilot_pack"], default="gemini")
    bld.set_defaults(kb_func=cmd_build)

    rnd = sub.add_parser("render", help="Audit & render HTML returned from M365 Copilot")
    rnd.add_argument("--id", type=int, required=True)
    rnd.add_argument("--html-file", required=True)
    rnd.add_argument("--audience", choices=["internal", "external"])
    rnd.add_argument("--template")
    rnd.set_defaults(kb_func=cmd_render)