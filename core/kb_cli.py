import argparse
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.privacy_gate import scan_and_sanitize, rehydrate
from core.a11y_gate import audit_html, clean_freshservice_fragment
from core.docx_ingest import ingest_note_file
from adapters.freshservice_html import write_dual_outputs


def get_active_profile_dir() -> tuple[str, pathlib.Path]:
    ap_file = ROOT / "active_profile.json"
    if ap_file.exists():
        ptr = json.loads(ap_file.read_text(encoding="utf-8-sig"))
        name = str(ptr.get("active_profile") or "_example_org")
    else:
        name = "_example_org"
    return name, ROOT / "profiles" / name


def load_json(path: pathlib.Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save_json(path: pathlib.Path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "article"


def find_agy() -> str | None:
    found = shutil.which("agy")
    if found:
        return found
    candidate = pathlib.Path(os.environ.get("LOCALAPPDATA") or (pathlib.Path.home() / "AppData" / "Local")) / "agy" / "bin" / "agy.exe"
    return str(candidate) if candidate.exists() else None


def call_local_ollama(org_cfg: dict, prompt: str) -> str:
    oc = org_cfg["local_ollama"]
    payload = json.dumps({
        "model": oc["model"],
        "stream": False,
        "think": oc.get("think", False),
        "options": {"num_ctx": oc.get("num_ctx", 12288)},
        "messages": [
            {"role": "system", "content": "You are an IT documentation specialist. Return clean semantic HTML fragment only, matching the provided template structure and WCAG 2.1 AA accessibility rules."},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(oc["url"], data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data.get("message", {}).get("content", "")


def call_gemini_agy(prompt: str) -> str:
    agy = find_agy()
    if not agy:
        raise RuntimeError("agy.exe not found. Ensure Antigravity CLI is installed and signed in.")
    proc = subprocess.run(
        [agy, "-p", prompt, "--mode=plan", "--sandbox"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"agy failed ({proc.returncode}): {proc.stderr.strip()[:400]}")
    return proc.stdout.strip()


def cmd_templates_list(args):
    prof_name, pdir = get_active_profile_dir()
    man = load_json(pdir / "templates" / "template_manifest.json", {"templates": []})
    print(f"[Profile: {prof_name}] Registered Freshservice Templates ({len(man['templates'])}):")
    if not man["templates"]:
        print("  (none yet — add with: kb template add <id> --audience <internal|external|both> --use-case \"...\" --file <path>)")
        return
    for t in man["templates"]:
        print(f"  - {t['id']} [{t['audience']}]: {t['use_case']} (headings={t.get('headings', [])}, a11y_pass={t.get('a11y_pass')})")


def cmd_template_add(args):
    _, pdir = get_active_profile_dir()
    tdir = pdir / "templates"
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
    man = load_json(man_path, {"templates": []})
    man["templates"] = [t for t in man["templates"] if t["id"] != args.id]
    man["templates"].append({
        "id": args.id,
        "file": dest.name,
        "audience": args.audience,
        "use_case": args.use_case,
        "headings": a11y["heading_sequence"],
        "a11y_pass": a11y["passed"],
        "a11y_warnings": a11y["warnings"],
        "added_at": datetime.datetime.now().isoformat(timespec="seconds"),
    })
    save_json(man_path, man)
    print(f"OK: Saved template '{args.id}' ({args.audience}) -> {dest}")
    print(f"Baseline A11y: pass={a11y['passed']} | headings={a11y['heading_sequence']} | issues={a11y['issues']}")


def cmd_idea_add(args):
    _, pdir = get_active_profile_dir()
    note_text = args.text
    priv = scan_and_sanitize(note_text, pdir, audience="internal")
    if not priv.passed:
        print("BLOCKED by K-12 Privacy Gate:")
        for b in priv.blockers:
            print(f"  - {b}")
        raise SystemExit(2)

    blog_path = pdir / "ideas_backlog.json"
    blog = load_json(blog_path, {"next_id": 1, "ideas": []})
    idea_id = blog["next_id"]
    blog["next_id"] = idea_id + 1

    # Heuristic check: recommend Internal + External split if both user symptoms and admin actions appear
    low = note_text.lower()
    has_admin = any(k in low for k in ["technician", "tech ", "delete", "reset the local", "home folder", "admin", "jamf pro", "sudo"])
    has_user = any(k in low for k in ["student", "staff", "login screen", "self service", "company portal", "papercut"])
    recommend_split = has_admin and has_user

    entry = {
        "id": idea_id,
        "title": args.title or note_text[:72].strip(),
        "audience": args.audience,
        "recommend_split": recommend_split,
        "notes": [priv.sanitized_text],
        "images": [],
        "status": "draft_idea",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    blog["ideas"].append(entry)
    save_json(blog_path, blog)

    print(f"OK: Logged Idea #{idea_id} — {entry['title']}")
    if recommend_split:
        print("RECOMMENDATION: This covers both end-user steps and tech-only recovery. Build TWO linked articles (External User Guide + Internal Tech Runbook).")
    if priv.placeholders_applied:
        print(f"Sanitized tokens applied: {priv.placeholders_applied}")


def cmd_ingest(args):
    _, pdir = get_active_profile_dir()
    src = pathlib.Path(args.file)
    blog_path = pdir / "ideas_backlog.json"
    blog = load_json(blog_path, {"next_id": 1, "ideas": []})

    if args.idea:
        matches = [i for i in blog["ideas"] if i["id"] == args.idea]
        if not matches:
            raise SystemExit(f"Idea #{args.idea} not found.")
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

    media_dir = pdir / "outputs" / f"idea_{idea['id']}_media"
    res = ingest_note_file(src, media_dir)
    priv = scan_and_sanitize(res["text"], pdir, audience=idea["audience"])
    if not priv.passed:
        print("BLOCKED by K-12 Privacy Gate during file ingest:")
        for b in priv.blockers:
            print(f"  - {b}")
        raise SystemExit(2)

    idea["notes"].append(priv.sanitized_text)
    idea["images"].extend(res["images"])
    save_json(blog_path, blog)
    print(f"OK: Ingested '{src.name}' into Idea #{idea['id']} (images extracted: {len(res['images'])}, privacy: PASS).")
    if res["images"]:
        print("NOTE: Verify extracted screenshots use dummy test accounts before uploading to Freshservice.")


def select_template(pdir: pathlib.Path, template_id: str | None, audience: str) -> tuple[str, str]:
    tdir = pdir / "templates"
    man = load_json(tdir / "template_manifest.json", {"templates": []})
    if template_id:
        for t in man["templates"]:
            if t["id"] == template_id:
                return t["id"], (tdir / t["file"]).read_text(encoding="utf-8-sig")
        raise SystemExit(f"Template '{template_id}' not found.")
    for t in man["templates"]:
        if t["audience"] in {audience, "both"}:
            return t["id"], (tdir / t["file"]).read_text(encoding="utf-8-sig")
    # Safe accessible fallback template until user uploads their Freshservice HTML templates
    fallback = """<h2>Overview</h2>
<p>Brief summary of the issue or goal.</p>
<h2>Prerequisites</h2>
<ul><li>Requirement 1</li></ul>
<h2>Step-by-Step Instructions</h2>
<ol><li>Step 1</li></ol>
<h2>Verification</h2>
<p>How to confirm the task succeeded.</p>"""
    return "default-accessible-fallback", fallback


def cmd_build(args):
    _, pdir = get_active_profile_dir()
    org_cfg = load_json(pdir / "org_context.json", {})
    blog = load_json(pdir / "ideas_backlog.json", {"ideas": []})
    matches = [i for i in blog["ideas"] if i["id"] == args.id]
    if not matches:
        raise SystemExit(f"Idea #{args.id} not found.")
    idea = matches[0]
    audience = args.audience or idea["audience"]

    # Enforce strict provider allowlist
    allowed_cloud = set(org_cfg.get("allowed_cloud_providers", []))
    if args.provider == "gemini" and "gemini" not in allowed_cloud:
        raise SystemExit("BLOCKED: Gemini is not in allowed_cloud_providers for this profile.")
    if args.provider == "copilot_pack" and "copilot" not in allowed_cloud:
        raise SystemExit("BLOCKED: Copilot is not in allowed_cloud_providers for this profile.")

    combined_notes = "\n\n".join(idea["notes"])
    priv = scan_and_sanitize(combined_notes, pdir, audience=audience)
    if not priv.passed:
        print("BUILD BLOCKED by K-12 Privacy Gate:")
        for b in priv.blockers:
            print(f"  - {b}")
        raise SystemExit(2)

    tpl_id, tpl_html = select_template(pdir, args.template, audience)
    img_hint = ""
    if idea["images"]:
        names = [pathlib.Path(x).name for x in idea["images"]]
        img_hint = f"\nInclude image placeholders for these screenshots with descriptive WCAG alt text: {names} using <img src=\"[UPLOAD: filename]\" alt=\"...\" />."

    prompt = f"""Draft a polished Freshservice Solutions KB article.
Audience: {audience} ({org_cfg.get('audiences', {}).get(audience, '')})
Environment Stack: {', '.join(org_cfg.get('tech_stack', []))}
Title: {idea['title']}

Rules:
1. Follow the exact HTML structure and styling conventions of the TEMPLATE below.
2. Output ONLY the clean HTML fragment (no markdown fences, no <html>/<body> wrapper).
3. Enforce WCAG 2.1 AA: sequential headings (no skipped levels), <th scope="col"> on tables, descriptive link text, meaningful alt text on every <img>.
4. Mark any org-specific detail not present in the notes as [VERIFY IN ENV].
5. Never include student/staff PII or real credentials.{img_hint}

TEMPLATE HTML:
{tpl_html}

SANITIZED NOTES:
{priv.sanitized_text}
"""

    out_dir = pdir / "outputs" / f"{idea['id']:03d}_{slugify(idea['title'])}_{audience}"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.provider == "copilot_pack":
        pack_path = out_dir / "copilot_prompt.txt"
        pack_path.write_text(prompt, encoding="utf-8")
        save_json(out_dir / "privacy_audit.json", priv.to_dict())
        print(f"OK: Scrubbed Copilot prompt pack written -> {pack_path}")
        print("Paste into district Microsoft 365 Copilot, save HTML reply, then run: kb render --id <id> --html-file <reply.html>")
        return

    if args.provider == "local":
        draft_html = call_local_ollama(org_cfg, prompt)
    elif args.provider == "gemini":
        draft_html = call_gemini_agy(prompt)
    else:
        raise SystemExit(f"Unsupported provider: {args.provider}")

    # Strip accidental markdown code fences
    draft_html = re.sub(r"^```(?:html)?\s*|\s*```$", "", draft_html.strip(), flags=re.IGNORECASE)
    final_html = rehydrate(draft_html, pdir)

    # Final outbound privacy + audience check on generated HTML
    post_priv = scan_and_sanitize(final_html, pdir, audience=audience)
    a11y = audit_html(final_html)

    preview_path, paste_path = write_dual_outputs(
        out_dir=out_dir,
        title=idea["title"],
        raw_html=final_html,
        privacy_report=post_priv.to_dict(),
        a11y_report=a11y,
        provider_used=args.provider,
        template_id=tpl_id,
    )
    save_json(out_dir / "privacy_audit.json", post_priv.to_dict())

    print(f"OK: Built article for Idea #{idea['id']} ({audience}) via {args.provider}")
    print(f"  Preview (browser): {preview_path}")
    print(f"  Freshservice HTML: {paste_path}")
    print(f"  Privacy Gate: {'PASS' if post_priv.passed else 'BLOCKED'} | Warnings: {len(post_priv.warnings)}")
    print(f"  WCAG A11y Gate: {'PASS' if a11y['passed'] else 'NEEDS FIX'} | Issues: {len(a11y['issues'])}")


def cmd_render(args):
    _, pdir = get_active_profile_dir()
    blog = load_json(pdir / "ideas_backlog.json", {"ideas": []})
    matches = [i for i in blog["ideas"] if i["id"] == args.id]
    title = matches[0]["title"] if matches else f"Article {args.id}"
    audience = args.audience or (matches[0]["audience"] if matches else "internal")
    raw = pathlib.Path(args.html_file).read_text(encoding="utf-8-sig")
    raw = re.sub(r"^```(?:html)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    final_html = rehydrate(raw, pdir)
    post_priv = scan_and_sanitize(final_html, pdir, audience=audience)
    a11y = audit_html(final_html)
    out_dir = pdir / "outputs" / f"{args.id:03d}_{slugify(title)}_{audience}"
    preview_path, paste_path = write_dual_outputs(out_dir, title, final_html, post_priv.to_dict(), a11y, "copilot_import", args.template or "imported")
    save_json(out_dir / "privacy_audit.json", post_priv.to_dict())
    print(f"OK: Rendered imported Copilot HTML -> {preview_path} & {paste_path}")


def cmd_profile(args):
    if args.action == "list":
        cur, _ = get_active_profile_dir()
        for p in sorted((ROOT / "profiles").iterdir()):
            if p.is_dir():
                mark = " (active)" if p.name == cur else ""
                print(f"  - {p.name}{mark}")
    elif args.action == "switch":
        target = ROOT / "profiles" / args.name
        if not target.exists():
            raise SystemExit(f"Profile '{args.name}' does not exist.")
        save_json(ROOT / "active_profile.json", {"active_profile": args.name})
        print(f"OK: Switched active profile to '{args.name}'.")


def main():
    ap = argparse.ArgumentParser(prog="kb", description="Portable WorkPipeline KB CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("templates", help="List registered templates").set_defaults(func=cmd_templates_list)

    t_add = sub.add_parser("template-add", help="Register a Freshservice HTML template")
    t_add.add_argument("id")
    t_add.add_argument("--audience", choices=["internal", "external", "both"], default="both")
    t_add.add_argument("--use-case", required=True)
    t_add.add_argument("--file")
    t_add.add_argument("--html")
    t_add.set_defaults(func=cmd_template_add)

    idea = sub.add_parser("idea", help="Log a new KB idea/problem note (DLP-gated)")
    idea.add_argument("text")
    idea.add_argument("--title")
    idea.add_argument("--audience", choices=["internal", "external"], default="internal")
    idea.set_defaults(func=cmd_idea_add)

    ing = sub.add_parser("ingest", help="Ingest Notepad .txt/.md or Word/OneNote .docx")
    ing.add_argument("file")
    ing.add_argument("--idea", type=int)
    ing.add_argument("--audience", choices=["internal", "external"], default="internal")
    ing.set_defaults(func=cmd_ingest)

    bld = sub.add_parser("build", help="Draft + audit + render dual HTML outputs")
    bld.add_argument("id", type=int)
    bld.add_argument("--audience", choices=["internal", "external"])
    bld.add_argument("--template")
    bld.add_argument("--provider", choices=["local", "gemini", "copilot_pack"], default="gemini")
    bld.set_defaults(func=cmd_build)

    rnd = sub.add_parser("render", help="Audit & render HTML returned from M365 Copilot")
    rnd.add_argument("--id", type=int, required=True)
    rnd.add_argument("--html-file", required=True)
    rnd.add_argument("--audience", choices=["internal", "external"])
    rnd.add_argument("--template")
    rnd.set_defaults(func=cmd_render)

    prf = sub.add_parser("profile", help="List or switch job cartridges")
    prf.add_argument("action", choices=["list", "switch"])
    prf.add_argument("name", nargs="?")
    prf.set_defaults(func=cmd_profile)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
