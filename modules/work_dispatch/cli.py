"""CLI subcommands for `work dispatch` (shorthand `wd`)."""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import tempfile

from core import knowledge_mirror as km
from modules.work_dispatch import engine as eng
from modules.work_dispatch import server as srv


def _run_selftest(profile_dir: pathlib.Path) -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp_prof = pathlib.Path(td)
        (tmp_prof / "privacy_policy.json").write_text(
            json.dumps({
                "enforce_zero_pii": True,
                "allowed_dummy_domains": ["example.org"],
                "allowed_public_emails": [],
                "org_blocklist": [],
                "placeholder_map": {},
                "internal_only_terms": ["local admin", "sudo "],
            }, indent=2),
            encoding="utf-8",
        )
        (tmp_prof / "work_dispatch").mkdir(parents=True, exist_ok=True)
        (tmp_prof / "work_dispatch" / "zone_config.json").write_text(
            json.dumps({
                "zone_name": "Zone A",
                "freshservice_group_matches": ["zone a"],
                "assigned_tech_names": ["Alex Tech"],
                "teammates": [],
                "stale_waiting_days": 3,
                "auto_wipe_hour_local": 19,
                "dashboard_url": "http://127.0.0.1:8788",
                "sites": {
                    "North High School": {"aliases": ["north high"], "address": "100 Example Ave, Example City, OR", "cluster_order": 1},
                    "Oak Middle School": {"aliases": ["oak middle"], "address": "200 Oak Rd, Example City, OR", "cluster_order": 2},
                },
                "gear_rules": [],
                "watched_tabs": [],
            }, indent=2),
            encoding="utf-8",
        )

        # 1. Test Knowledge Mirror + Audience Firewall
        km.upsert_doc(tmp_prof, "freshservice_internal", "kb-int-1", "Jamf Connect Local Recovery", "Use sudo sysadminctl and local admin reset.", url="https://kb.example.org/int/1", review_due="2026-12-10")
        km.upsert_doc(tmp_prof, "freshservice_external", "kb-ext-1", "Classroom Miracast Quick Guide", "Reconnect ScreenBeam receiver via Windows+K.", url="https://kb.example.org/ext/1")
        km.upsert_doc(tmp_prof, "second_brain_onenote", "2b-1", "North High AV & IDF Notes", "Room 210 projector uses HDMI-2 input.")

        staff_hits = km.search(tmp_prof, "Jamf Miracast", staff_safe_only=True)
        assert all(r["source_type"] != "freshservice_internal" for r in staff_hits), "Audience firewall leak!"
        assert len(km.list_renewals(tmp_prof, days_ahead=30)) == 1, "Renewal tracker failed!"

        # 2. Test Zone Filtering + P0 Impact Scoring + Route + Safe Screen Scrub
        eng.ingest_payload(tmp_prof, {
            "tab_id": "freshservice_tickets",
            "tickets": [
                {"id": "1001", "group": "Zone A", "assignee": "Alex Tech", "site": "North High School", "subject": "Projector Miracast not working in Room 104", "snippet": "Teacher jdoe@demo-org.edu cannot cast during class.", "priority": "Low", "status": "Open", "url": "https://org.freshservice.com/a/tickets/1001"},
                {"id": "1002", "group": "Zone A", "assignee": "Unassigned", "site": "Oak Middle School", "subject": "Waiting on user - PaperCut printer", "snippet": "Followed up 4 days ago", "priority": "Low", "status": "Pending - Waiting on User", "days_waiting": 4, "url": "https://org.freshservice.com/a/tickets/1002"},
                {"id": "9999", "group": "Zone B", "assignee": "Other Tech", "site": "West High School", "subject": "Unrelated zone ticket", "snippet": "Should be filtered out"},
            ],
        })
        plan = eng.build_daily_plan(tmp_prof, safe_screen=True)
        assert len(plan["site_cards"]) == 2, f"Expected 2 Zone A sites, got {len(plan['site_cards'])}"
        assert plan["site_cards"][0]["site"] == "North High School", "P0 site should route first!"
        assert plan["site_cards"][0]["p0_count"] == 1, "Miracast classroom display down must elevate to P0!"
        assert "jdoe@demo-org.edu" not in plan["site_cards"][0]["tickets"][0]["snippet_display"], "Safe Screen scrub failed!"
        assert len(plan["ready_to_close"]) == 1, "Stale waiting ticket should flag ready-to-close!"
        assert "google.com/maps/dir" in plan["google_maps_url"], "Multi-stop Google Maps URL missing!"

        # 3. Test Checkbox Toggle
        eng.toggle_checked(tmp_prof, "ticket:1001", True)
        plan2 = eng.build_daily_plan(tmp_prof, safe_screen=True)
        assert plan2["site_cards"][0]["site"] == "Oak Middle School", "Completed site should drop behind remaining open site!"

    print("[SELFTEST PASS] Local KB Mirror (FTS5 + Audience Firewall), Zone A Zone Filter, P0 Impact Scoring, Route Maps, Safe-Screen Scrub & Checkboxes all OK.")


def dispatch_command(args: argparse.Namespace, prof_name: str, prof_dir: pathlib.Path) -> None:
    cmd = args.wd_cmd
    if cmd == "selftest":
        _run_selftest(prof_dir)
    elif cmd == "serve":
        srv.serve(prof_dir, host=args.host, port=args.port)
    elif cmd == "plan":
        plan = eng.build_daily_plan(prof_dir, safe_screen=True)
        print(eng.format_brief_text(plan))
    elif cmd == "done":
        res = eng.toggle_checked(prof_dir, f"ticket:{args.ticket_id}", True)
        print(f"[OK] Checked off ticket #{args.ticket_id} (done={res['checked']}).")
    elif cmd == "at":
        site = eng.set_current_site(prof_dir, " ".join(args.site))
        print(f"[OK] Current field site set to: {site}")
        print(eng.format_brief_text(eng.build_daily_plan(prof_dir, safe_screen=True)))
    elif cmd == "export":
        paths = eng.export_scrubbed_gameplan_md(prof_dir)
        print("[OK] Exported scrubbed game plan:\n  - " + "\n  - ".join(paths))
    elif cmd == "clear":
        eng.clear_daily_session(prof_dir)
        print("[OK] Cleared ephemeral daily dispatch cache (local KB mirror preserved).")
    elif cmd == "kb-search":
        hits = km.search(prof_dir, " ".join(args.query), staff_safe_only=(args.audience == "external"), limit=8)
        if not hits:
            print("No matches in local KB mirror.")
            return
        for h in hits:
            print(f"- [{h['source_type']}] {h['title']} ({h['url'] or 'local'})\n  {h['summary'][:160]}")
    elif cmd == "kb-import":
        p = pathlib.Path(args.file)
        if not p.exists():
            raise SystemExit(f"File not found: {p}")
        text = p.read_text(encoding="utf-8", errors="replace")
        doc_id = args.id or f"imp-{p.stem}"
        title = args.title or p.stem.replace("_", " ").replace("-", " ")
        res = km.upsert_doc(
            prof_dir,
            source_type=args.source_type,
            doc_id=doc_id,
            title=title,
            content=text,
            url=args.url,
            review_due=args.review_due,
        )
        print(f"[OK] Indexed '{res['title']}' ({res['doc_id']}) into {res['source_type']}.")
    elif cmd == "kb-review":
        res = eng.review_renewal_local(prof_dir, args.doc_id)
        if not res.get("ok"):
            raise SystemExit(res.get("error"))
        print(f"=== KB RENEWAL BRIEF: {res['doc']['title']} ===\n")
        print(res["brief"])
    elif cmd == "token":
        tok = srv.get_or_create_token(prof_dir)
        print(f"[OK] Local extension token ready (length={len(tok)}) at {eng.dispatch_dir(prof_dir) / '.dispatch_token'}")


def register_subparser(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="wd_cmd", required=True)
    sub.add_parser("selftest", help="Run non-destructive unit tests for Work Dispatch & KB Mirror")
    p_srv = sub.add_parser("serve", help="Start 127.0.0.1:8788 Work Dispatch Dashboard & extension receiver")
    p_srv.add_argument("--host", default=srv.DEFAULT_HOST)
    p_srv.add_argument("--port", type=int, default=srv.DEFAULT_PORT)
    sub.add_parser("plan", help="Print PII-scrubbed daily field-zone brief & route")
    p_done = sub.add_parser("done", help="Mark a ticket checked off")
    p_done.add_argument("ticket_id")
    p_at = sub.add_parser("at", help="Update current school site and re-order route")
    p_at.add_argument("site", nargs="+")
    sub.add_parser("export", help="Write scrubbed TODAY_GAMEPLAN.md (local + Drive fallback)")
    sub.add_parser("clear", help="Clear ephemeral daily session cache")
    p_ks = sub.add_parser("kb-search", help="Search local KB Mirror + 2nd Brain + Software + Catalog")
    p_ks.add_argument("query", nargs="+")
    p_ks.add_argument("--audience", choices=["all", "external"], default="all")
    p_ki = sub.add_parser("kb-import", help="Import a local HTML/MD/TXT article into the KB Mirror")
    p_ki.add_argument("file")
    p_ki.add_argument("--source-type", choices=list(km.ALL_SOURCE_TYPES), default="freshservice_external")
    p_ki.add_argument("--id", default="")
    p_ki.add_argument("--title", default="")
    p_ki.add_argument("--url", default="")
    p_ki.add_argument("--review-due", default="")
    p_kr = sub.add_parser("kb-review", help="Generate a local Ollama Renewal Brief for a mirrored KB article")
    p_kr.add_argument("doc_id")
    sub.add_parser("token", help="Ensure local Chrome extension auth token exists")
    parser.set_defaults(wd_func=dispatch_command)
