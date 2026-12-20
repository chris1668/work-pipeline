"""CLI subcommands for `work dispatch` (shorthand `wd`)."""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import os
import pathlib
import secrets
import tempfile

from core import knowledge_mirror as km
from core import privacy_gate as pg
from modules.work_dispatch import engine as eng
from modules.work_dispatch import phase_c as pc
from modules.work_dispatch import phase_c_ui as pcu
from modules.work_dispatch import phase_d as pd
from modules.work_dispatch import commitments as cmt
from modules.work_dispatch import server as srv
from modules.work_kb import studio as kbs
from modules.work_kb import studio_ui as kbu


def _send_signal_brief(text: str) -> bool:
    sp = pathlib.Path(os.environ.get("LOCALAPPDATA") or (pathlib.Path.home() / "AppData" / "Local")) / "hermes" / "scripts" / "signal_ping.py"
    if not sp.exists():
        print(f"[SIGNAL-SKIP] signal_ping.py not found at {sp}")
        return False
    spec = importlib.util.spec_from_file_location("hermes_signal_ping", str(sp))
    if not spec or not spec.loader:
        return False
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.send_ping(text)
    return True


def _run_local_override_gui(profile_dir: pathlib.Path) -> None:
    import tkinter as tk
    from tkinter import messagebox

    cur = eng.load_local_override(profile_dir)
    root = tk.Tk()
    root.title("Work Dispatch — Local Personal Settings (Gitignored)")
    root.geometry("540x280")
    root.resizable(False, False)
    root.attributes("-topmost", True)

    frame = tk.Frame(root, padx=16, pady=14)
    frame.pack(fill="both", expand=True)

    tk.Label(frame, text="Saved strictly locally to local_override.json (never committed to Git or sent over Signal).", fg="#1D4ED8", anchor="w").pack(fill="x", pady=(0, 10))

    tk.Label(frame, text="1. Quiet-Morning Planning Space Label (e.g. Tech Office / Home Base):", anchor="w").pack(fill="x")
    e_space = tk.Entry(frame, font=("Segoe UI", 10), fg="black", bg="white")
    e_space.insert(0, str(cur.get("planning_space_label") or "Planning Space / Tech Office"))
    e_space.pack(fill="x", pady=(2, 10), ipady=3)

    row2 = tk.Frame(frame)
    row2.pack(fill="x", pady=(0, 10))
    f_start = tk.Frame(row2)
    f_start.pack(side="left", fill="x", expand=True, padx=(0, 8))
    tk.Label(f_start, text="2. Workday Start (HH:MM, 24h):", anchor="w").pack(fill="x")
    e_start = tk.Entry(f_start, font=("Segoe UI", 10), fg="black", bg="white")
    e_start.insert(0, str(cur.get("workday_start_time") or "07:00"))
    e_start.pack(fill="x", pady=(2, 0), ipady=3)

    f_comm = tk.Frame(row2)
    f_comm.pack(side="left", fill="x", expand=True)
    tk.Label(f_comm, text="3. Default Commute Minutes:", anchor="w").pack(fill="x")
    e_comm = tk.Entry(f_comm, font=("Segoe UI", 10), fg="black", bg="white")
    e_comm.insert(0, str(cur.get("commute_minutes") or 15))
    e_comm.pack(fill="x", pady=(2, 0), ipady=3)

    def on_save():
        try:
            comm = max(0, int(e_comm.get().strip()))
        except ValueError:
            messagebox.showwarning("Invalid Commute", "Commute minutes must be a whole number.")
            return
        cur["planning_space_label"] = e_space.get().strip() or "Planning Space / Tech Office"
        cur["workday_start_time"] = e_start.get().strip() or "07:00"
        cur["commute_minutes"] = comm
        out_p = eng.save_local_override(profile_dir, cur)
        messagebox.showinfo("Saved", f"Saved local settings to:\n{out_p}")
        root.destroy()

    btns = tk.Frame(frame)
    btns.pack(fill="x", pady=(10, 0))
    tk.Button(btns, text="Cancel", width=10, command=root.destroy).pack(side="right")
    tk.Button(btns, text="Save Local Settings", width=20, command=on_save, bg="#2563EB", fg="white").pack(side="right", padx=(0, 8))
    root.mainloop()


def _run_selftest(profile_dir: pathlib.Path) -> None:
    prev_dt = pd._SELFTEST_NOW_DT
    pd._SELFTEST_NOW_DT = datetime.datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
    try:
        _run_selftest_body(profile_dir)
    finally:
        pd._SELFTEST_NOW_DT = prev_dt


def _run_selftest_body(profile_dir: pathlib.Path) -> None:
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
                "priority_sites": ["North High School"],
                "stale_waiting_days": 3,
                "chromebook_stale_days": 5,
                "chromebook_deprioritize_enabled": True,
                "outlook_dedupe_enabled": True,
                "summer_project_mode": False,
                "teams_filter": {
                    "enabled": True,
                    "allow_dms": True,
                    "allow_pinned": True,
                    "allowed_channels": ["support", "general", "zone a"],
                    "summer_project_channels": ["summer", "refresh", "project"],
                    "muted_channels": ["watercooler", "random"],
                },
                "morning_brief": {
                    "workday_start_time": "07:00",
                    "default_commute_minutes": 15,
                    "planning_space_label": "Tech Office",
                },
                "auto_wipe_hour_local": 19,
                "dashboard_url": "http://127.0.0.1:8788",
                "sites": {
                    "North High School": {"aliases": ["north high"], "address": "100 Example Ave, Example City, OR", "cluster_order": 1},
                    "Oak Middle School": {"aliases": ["oak middle"], "address": "200 Oak Rd, Example City, OR", "cluster_order": 2},
                    "Pine Elementary": {"aliases": ["pine elementary"], "address": "300 Pine St, Example City, OR", "cluster_order": 3},
                },
                "gear_rules": [],
                "watched_tabs": [],
            }, indent=2),
            encoding="utf-8",
        )

        # 1. Knowledge Mirror + Audience Firewall
        km.upsert_doc(tmp_prof, "freshservice_internal", "kb-int-1", "Jamf Connect Local Recovery", "Use sudo sysadminctl and local admin reset.", url="https://kb.example.org/int/1", review_due="2026-12-10")
        km.upsert_doc(tmp_prof, "freshservice_external", "kb-ext-1", "Classroom Miracast Quick Guide", "Reconnect ScreenBeam receiver via Windows+K.", url="https://kb.example.org/ext/1")
        km.upsert_doc(tmp_prof, "second_brain_onenote", "2b-1", "North High AV & IDF Notes", "Room 210 projector uses HDMI-2 input.")

        staff_hits = km.search(tmp_prof, "Jamf Miracast", staff_safe_only=True)
        assert all(r["source_type"] != "freshservice_internal" for r in staff_hits), "Audience firewall leak!"
        assert len(km.list_renewals(tmp_prof, days_ahead=30)) == 1, "Renewal tracker failed!"

        # 2. Zone Filtering + P0 Impact + Chromebook Deprioritization + Outlook Dedupe + Teams Filter
        eng.ingest_payload(tmp_prof, {
            "tab_id": "freshservice_tickets",
            "tickets": [
                {"id": "1001", "group": "Zone A", "assignee": "Alex Tech", "site": "North High School", "subject": "Projector Miracast not working in Room 104", "snippet": "Teacher jdoe@demo-org.edu cannot cast during class.", "priority": "Low", "status": "Open", "url": "https://org.freshservice.com/a/tickets/1001"},
                {"id": "1002", "group": "Zone A", "assignee": "Unassigned", "site": "Oak Middle School", "subject": "Waiting on user - PaperCut printer", "snippet": "Followed up 4 days ago", "priority": "Low", "status": "Pending - Waiting on User", "days_waiting": 4, "url": "https://org.freshservice.com/a/tickets/1002"},
                {"id": "1003", "group": "Zone A", "assignee": "Alex Tech", "site": "Pine Elementary", "subject": "Student Chromebook cracked screen", "snippet": "Won't boot cleanly", "priority": "Medium", "status": "Open", "days_waiting": 1, "url": "https://org.freshservice.com/a/tickets/1003"},
                {"id": "1004", "group": "Zone A", "assignee": "Alex Tech", "site": "Oak Middle School", "subject": "Chromebook repair - out of loaner devices", "snippet": "Zero spares left for Room 202", "priority": "Low", "status": "Open", "days_waiting": 0, "url": "https://org.freshservice.com/a/tickets/1004"},
                {"id": "1005", "group": "Zone A", "assignee": "Alex Tech", "site": "Pine Elementary", "subject": "Chromebook missing keyboard key", "snippet": "Waiting in repair bin", "priority": "Low", "status": "Open", "days_waiting": 6, "url": "https://org.freshservice.com/a/tickets/1005"},
                {"id": "9999", "group": "Zone B", "assignee": "Other Tech", "site": "West High School", "subject": "Unrelated zone ticket", "snippet": "Should be filtered out"},
            ],
        })
        eng.ingest_payload(tmp_prof, {
            "tab_id": "outlook_web",
            "comms_tasks": [
                {"id": "mail-fs-1", "source": "outlook", "title": "Re: [Ticket #1001] Projector Miracast not working", "snippet": "Freshservice: Requester replied with prep period 2nd hour"},
                {"id": "mail-real-1", "source": "outlook", "title": "Principal Check-in Schedule", "snippet": "Can we meet Thursday morning?"},
            ],
        })
        eng.ingest_payload(tmp_prof, {
            "tab_id": "teams_web",
            "comms_tasks": [
                {"id": "tm-support", "source": "teams", "channel_name": "Support", "title": "Support: Wi-Fi AP question", "snippet": "Need assist", "is_pinned": False, "is_dm": False},
                {"id": "tm-pinned", "source": "teams", "channel_name": "Pinned Crew", "title": "Pinned Crew: Coverage swap", "snippet": "Covering afternoon", "is_pinned": True, "is_dm": False},
                {"id": "tm-dm", "source": "teams", "channel_name": "Sam Coordinator", "title": "Sam Coordinator: Quick DM", "snippet": "Call me", "is_pinned": False, "is_dm": True},
                {"id": "tm-noise", "source": "teams", "channel_name": "Watercooler", "title": "Watercooler: Lunch poll", "snippet": "Tacos", "is_pinned": False, "is_dm": False},
                {"id": "tm-summer", "source": "teams", "channel_name": "Summer Refresh", "title": "Summer Refresh: Lab cart list", "snippet": "Ready to image", "is_pinned": False, "is_dm": False},
            ],
        })

        plan = eng.build_daily_plan(tmp_prof, safe_screen=True)
        assert len(plan["site_cards"]) == 3, f"Expected 3 Zone A sites, got {len(plan['site_cards'])}"
        assert plan["site_cards"][0]["site"] == "North High School", "P0 site should route first!"
        assert plan["site_cards"][0]["p0_count"] == 1, "Miracast classroom display down must elevate to P0!"
        assert "jdoe@demo-org.edu" not in plan["site_cards"][0]["tickets"][0]["snippet_display"], "Safe Screen scrub failed!"
        assert len(plan["ready_to_close"]) == 1, "Stale waiting ticket should flag ready-to-close!"
        assert "google.com/maps/dir" in plan["google_maps_url"], "Multi-stop Google Maps URL missing!"

        # Phase A assertions
        by_tid = {t["id"]: t for c in plan["site_cards"] for t in c["tickets"]}
        assert by_tid["1003"]["deprioritized"] is True and by_tid["1003"]["impact_tier"] == "P3", "Fresh Chromebook repair must deprioritize to P3!"
        assert by_tid["1004"]["deprioritized"] is False and by_tid["1004"]["impact_tier"] in ("P0", "P1"), "Out-of-devices Chromebook ticket must escalate!"
        assert by_tid["1005"]["deprioritized"] is False and by_tid["1005"]["impact_tier"] == "P2", "Stale Chromebook repair (>=5d) must NOT deprioritize!"

        assert plan["phase_a_stats"]["outlook_deduped"] == 1, "Outlook Freshservice email failed to deduplicate!"
        assert by_tid["1001"]["outlook_reply_ping"] is True, "Outlook reply badge should attach to Ticket #1001!"
        comm_ids = {c["id"] for c in plan["comms_tasks"]}
        assert "mail-fs-1" not in comm_ids and "mail-real-1" in comm_ids, "Outlook dedupe filtering mismatch!"
        assert {"tm-support", "tm-pinned", "tm-dm"}.issubset(comm_ids), "Allowed Teams channels/pinned/DM should pass!"
        assert "tm-noise" not in comm_ids and "tm-summer" not in comm_ids, "Noise & Summer channel should be filtered when Summer Mode is OFF!"

        # Toggle Summer Project Mode ON and confirm Summer channel appears
        eng.set_summer_project_mode(tmp_prof, True)
        plan_sum = eng.build_daily_plan(tmp_prof, safe_screen=True)
        assert "tm-summer" in {c["id"] for c in plan_sum["comms_tasks"]}, "Summer Project channel must appear when Summer Mode is ON!"
        eng.set_summer_project_mode(tmp_prof, False)

        # Morning Brief assertions
        mb = plan["morning_brief"]
        assert mb["first_stop"] == "North High School" and mb["suggested_leave_time"] == "6:45 AM", f"Unexpected morning brief: {mb}"
        brief_txt = eng.format_morning_brief_text(mb)
        assert "[6:00 AM START-OF-DAY BRIEF" in brief_txt

        # 3. Checkbox Toggle
        eng.toggle_checked(tmp_prof, "ticket:1001", True)
        plan2 = eng.build_daily_plan(tmp_prof, safe_screen=True)
        assert plan2["site_cards"][0]["site"] == "Oak Middle School", "Completed site should drop behind remaining open high-impact site!"

        # 4. Phase B KB Studio & Unified Nav checks
        art_dir = tmp_prof / "work_kb" / "outputs" / "001_demo-guide_external"
        art_dir.mkdir(parents=True, exist_ok=True)
        (art_dir / "freshservice_paste.html").write_text("<h2>Steps</h2><ol><li>Open Settings.</li></ol>", encoding="utf-8")
        (art_dir / "privacy_audit.json").write_text(json.dumps({"passed": True, "warnings": [], "blockers": []}), encoding="utf-8")
        ov = kbs.studio_overview(tmp_prof)
        assert len(ov["ready_to_publish"]) == 1, "KB Studio ready-to-publish queue failed!"
        assert len(ov["due_for_review"]["items"]) == 1, "KB Studio due-for-review queue failed!"
        # 1x1 PNG upload + insert + publish status
        png_1x1 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=="
        up = kbs.save_uploaded_image(tmp_prof, "demo-shot.png", png_1x1)
        assert up["ok"] and up["name"] == "demo-shot.png", "Screenshot upload failed!"
        ins = kbs.insert_image_into_article(tmp_prof, "001_demo-guide_external", "demo-shot.png", alt_text="Settings window showing update button")
        assert "[UPLOAD: demo-shot.png]" in ins["paste_html"], "Screenshot insertion into paste HTML failed!"
        assert "/api/kb-studio/image?name=demo-shot.png" in ins["preview_html"], "Live preview image proxy failed!"
        st_up = kbs.set_publish_status(tmp_prof, "001_demo-guide_external", "published", "https://kb.example.org/ext/1")
        assert st_up["status"] == "published", "Publish workflow status update failed!"
        assert 'id="wp-unified-nav"' in kbu.inject_unified_nav("<html><body>Hi</body></html>", active="sysadmin"), "Unified nav injection failed!"

        # 5. Phase C Metrics, PD Tracker & Android Geofence checks
        csv_sample = (
            "Ticket ID,Subject,Agent,Group,Location,Status,Priority\n"
            "2001,Printer Jam,Alex Tech,Zone A,North High School,Resolved,Medium\n"
            "2002,Projector Bulb,Peer Tech One,Zone A,Oak Middle School,Closed,High\n"
            "2003,Audio Issue,Peer Tech Two,Peer Tier 1,Pine Elementary,Open,Low\n"
        )
        imp = pc.import_metrics_csv(tmp_prof, csv_sample)
        assert imp["ok"] and imp["imported_rows"] == 3, "Metrics CSV import failed!"
        msum = pc.build_metrics_summary(tmp_prof, safe_screen=True)
        assert msum["me"]["resolved"] >= 1 and msum["all_peer_count"] >= 2, f"Metrics summary mismatch: {msum}"
        assert all(a["display_name"] != "Peer Tech One" for a in msum["leaderboard"]), "Metrics Safe Screen anonymization failed!"

        g1 = pc.add_pd_goal(tmp_prof, "Automate MDM scripts", "technical", "2027-06-01")["goal"]
        pc.update_pd_goal(tmp_prof, g1["id"], progress=40, evidence_note="Built automated deployment check")
        wins = pc.suggest_recent_wins(tmp_prof)
        assert len(wins) >= 1, "PD recent wins auto-linker returned empty!"
        assert "Automate MDM scripts" in pc.format_boss_checkin_summary(tmp_prof), "Boss check-in summary failed!"

        gtok = pc.get_or_create_geo_token(tmp_prof)
        wrong_tok = secrets.token_urlsafe(18)
        assert pc.verify_geo_token(tmp_prof, gtok) is True and pc.verify_geo_token(tmp_prof, wrong_tok) is False, "Geo token auth failed!"
        gev = pc.handle_geofence_event(tmp_prof, {"_type": "transition", "event": "enter", "desc": "Oak Middle School"})
        assert gev["action"] == "pinned_current_site" and gev["current_site"] == "Oak Middle School", f"Geofence enter failed: {gev}"
        gleave = pc.handle_geofence_event(tmp_prof, {"_type": "transition", "event": "leave", "desc": "Oak Middle School"})
        assert gleave["action"] == "cleared_current_site" and gleave["current_site"] == "", f"Geofence leave failed: {gleave}"

        # 6. Phase C.2 Impact-Weighted Mix, Chromebook % & Weekly/Zone Trends
        csv_mix = (
            "Ticket ID,Subject,Agent,Group,Location,Status,Priority,Created Time,Resolved Time\n"
            "3001,Projector Miracast down in classroom,Alex Tech,Zone A,North High School,Resolved,High,2026-12-01,2026-12-01\n"
            "3002,Wi-Fi AP offline in gym,Alex Tech,Zone A,Oak Middle School,Closed,High,2026-12-02,2026-12-02\n"
            "3003,Chromebook cracked screen,Peer CB Tech,Zone A,Oak Middle School,Resolved,Low,2026-12-01,2026-12-01\n"
            "3004,Chromebook missing key,Peer CB Tech,Zone A,Oak Middle School,Resolved,Low,2026-12-02,2026-12-02\n"
            "3005,Chromebook broken hinge,Peer CB Tech,Zone A,Oak Middle School,Resolved,Low,2026-12-03,2026-12-03\n"
        )
        imp2 = pc.import_metrics_csv(tmp_prof, csv_mix)
        assert imp2["ok"] and imp2["imported_rows"] == 5, "Phase C.2 mix CSV import failed!"
        m2 = pc.build_metrics_summary(tmp_prof, safe_screen=False, days_window=90)
        cb_agent = next((a for a in m2["leaderboard"] if a["display_name"] == "Peer CB Tech"), None)
        assert cb_agent and cb_agent["cb_pct"] == 100.0, f"Expected 100% CB mix for Peer CB Tech: {cb_agent}"
        assert m2["me"]["impact_score"] > cb_agent["impact_score"], "High-impact rescues should outscore batch CB repairs!"
        assert len(m2["category_breakdown"]) >= 2 and len(m2["weekly_trends"]) >= 1, "Category/weekly breakdowns missing!"

        # 7. Phase D: Chat/Calendar Anchors, ETA Timeline, Geofence Dynamic Rerouting, Overrides, Radar & IDEA-030 Dedupe
        with tempfile.TemporaryDirectory() as td_d:
            prof_d = pathlib.Path(td_d)
            (prof_d / "privacy_policy.json").write_text((tmp_prof / "privacy_policy.json").read_text(encoding="utf-8"), encoding="utf-8")
            (prof_d / "work_dispatch").mkdir(parents=True, exist_ok=True)
            (prof_d / "work_dispatch" / "zone_config.json").write_text(
                json.dumps({
                    "zone_name": "Zone A",
                    "freshservice_group_matches": ["zone a"],
                    "assigned_tech_names": ["Alex Tech"],
                    "priority_sites": ["North High School"],
                    "stale_waiting_days": 3,
                    "chromebook_stale_days": 5,
                    "chromebook_deprioritize_enabled": True,
                    "outlook_dedupe_enabled": True,
                    "teams_filter": {"enabled": True, "allow_dms": True, "allow_pinned": True, "allowed_channels": ["support", "zone a"], "muted_channels": ["watercooler"]},
                    "morning_brief": {"workday_start_time": "07:00", "default_commute_minutes": 15, "planning_space_label": "Tech Office"},
                    "sites": {
                        "North High School": {"aliases": ["north high"], "address": "100 Example Ave, Example City, OR", "cluster_order": 1, "in_primary_zone": True, "lat": 44.9000, "lon": -123.0300},
                        "Oak Middle School": {"aliases": ["oak middle"], "address": "200 Oak Rd, Example City, OR", "cluster_order": 2, "in_primary_zone": True, "lat": 44.9150, "lon": -123.0250},
                        "Pine Elementary": {"aliases": ["pine elementary", "pine elem"], "address": "300 Pine St, Example City, OR", "cluster_order": 3, "in_primary_zone": True, "lat": 44.9300, "lon": -123.0200},
                        "Cedar Elementary": {"aliases": ["cedar elementary", "cedar elem"], "address": "400 Cedar Ln, Example City, OR", "cluster_order": 4, "in_primary_zone": True, "lat": 44.9180, "lon": -123.0210},
                        "Meadow Park School": {"aliases": ["meadow park"], "address": "500 Meadow Way, Example City, OR", "cluster_order": 5, "in_primary_zone": False, "lat": 44.9500, "lon": -123.0500},
                    },
                    "gear_rules": [],
                    "watched_tabs": [],
                }, indent=2),
                encoding="utf-8",
            )
            eng.ingest_payload(prof_d, {
                "tab_id": "freshservice_tickets",
                "tickets": [
                    {"id": "4001", "group": "Zone A", "assignee": "Alex Tech", "site": "North High School", "subject": "Classroom projector down in Room 101", "snippet": "Cannot teach", "status": "Open"},
                    {"id": "4002", "group": "Zone A", "assignee": "Alex Tech", "site": "Oak Middle School", "subject": "Staff printer offline", "snippet": "Office printer offline", "status": "Open"},
                    {"id": "4003", "group": "Zone A", "assignee": "Unassigned", "site": "Cedar Elementary", "subject": "Waiting on user - audio cable", "snippet": "No reply 3 days", "status": "Pending - Waiting on User", "days_waiting": 3},
                ],
            })
            # Teams thread calls out starting at Oak Middle + 7:45 AM meetup at Pine Elementary
            eng.ingest_payload(prof_d, {
                "tab_id": "teams_web",
                "teams_thread": {
                    "chat_title": "Zone A Support",
                    "is_dm": False,
                    "is_pinned": True,
                    "url": "https://teams.example.org/chat/1",
                    "messages": [
                        {"author": "Teammate", "time": "6:30 AM", "text": "Morning crew - we are starting at Oak Middle School first today, then heading north."},
                        {"author": "Coordinator", "time": "6:35 AM", "text": "Reminder: prep check-in meetup at Pine Elementary at 7:45 AM."},
                    ],
                },
            })
            # Outlook clutter (closed ticket alert + newsletter) vs real coordinator ask
            eng.ingest_payload(prof_d, {
                "tab_id": "outlook_web",
                "comms_tasks": [
                    {"id": "m-closed", "source": "outlook", "title": "Ticket #8888 has been closed", "snippet": "Freshservice notification"},
                    {"id": "m-news", "source": "outlook", "title": "Weekly Bulletin & Viva Insights", "snippet": "All staff newsletter"},
                    {"id": "m-real", "source": "outlook", "title": "Can you check North High gym mic?", "snippet": "Need help before assembly"},
                ],
            })

            plan_d = eng.build_daily_plan(prof_d, safe_screen=True)
            pd_data = plan_d["phase_d"]
            assert plan_d["site_cards"][0]["site"] == "Oak Middle School", f"Teams start anchor should promote Oak Middle to Stop #1, got {plan_d['site_cards'][0]['site']}"
            assert plan_d["morning_brief"]["first_stop"] == "Oak Middle School", "Morning brief must honor Teams start anchor!"
            assert len(pd_data["timeline"]) >= 3, f"Timeline missing stops: {pd_data['timeline']}"
            assert any(t["site"] == "Pine Elementary" and t["meetup_label"] == "7:45 AM" for t in pd_data["timeline"]), "Timed meetup missing from timeline!"
            # IDEA-030 check: closed ticket & newsletter filtered out; real ask kept
            d_cids = {c["id"] for c in plan_d["comms_tasks"]}
            assert "m-closed" not in d_cids and "m-news" not in d_cids and "m-real" in d_cids, f"IDEA-030 comms filter failed: {d_cids}"
            # Radar should catch Cedar Elementary (corridor near Oak Middle + unassigned primary-zone)
            radar_sites = {r["site"] for r in pd_data["radar"]}
            assert "Cedar Elementary" in radar_sites, f"Expected Cedar Elementary on Missed/Corridor Radar, got {radar_sites}"

            # Geofence dynamic rerouting on an unplanned campus (Meadow Park School)
            gev_u = pc.handle_geofence_event(prof_d, {"_type": "transition", "event": "enter", "desc": "Meadow Park School"})
            assert gev_u["action"] == "pinned_current_site" and gev_u["current_site"] == "Meadow Park School"
            plan_geo = eng.build_daily_plan(prof_d, safe_screen=True)
            assert plan_geo["site_cards"][0]["site"] == "Meadow Park School", "Unplanned geofence arrival must promote into Stop #1 cockpit!"
            assert plan_geo["site_cards"][0]["arrived_at"], "Geofence arrival timestamp missing!"
            assert "origin=" in plan_geo["google_maps_url"], "Google Maps URL should route from current geofence origin!"

            # Mark Meadow Park Done & Advance + manual override test
            pd.apply_route_override(prof_d, {"action": "site_done", "site": "Meadow Park School"})
            plan_after = eng.build_daily_plan(prof_d, safe_screen=True)
            assert any(c["site"] == "Meadow Park School" for c in plan_after["phase_d"]["completed_sites"]), "Completed site missing from Completed strip!"
            assert plan_after["site_cards"][0]["site"] == "Oak Middle School", "Route should advance cleanly after marking site done!"

            pd.apply_route_override(prof_d, {"action": "pin_time", "site": "North High School", "time": "10:15 AM"})
            plan_pin = eng.build_daily_plan(prof_d, safe_screen=True)
            nh_card = next(c for c in plan_pin["site_cards"] if c["site"] == "North High School")
            assert nh_card["pinned_time"] == "10:15 AM", "Pin time override failed!"

            # 8. Phase D.2: Malware->P0 Prime Driver, Room/Staff extraction, Room-Done Queue, Lunch/Breaks & Tomorrow Pin surviving wipe
            eng.ingest_payload(prof_d, {
                "tab_id": "freshservice_tickets",
                "tickets": [
                    {"id": "4099", "group": "Zone A", "assignee": "Alex Tech", "site": "Pine Elementary", "subject": "Malware alert on teacher laptop in Room 214", "snippet": "Defender quarantine alert for Ms. Carter", "status": "Open", "priority": "Low"},
                ],
            })
            plan_d2 = eng.build_daily_plan(prof_d, safe_screen=True)
            t4099 = next(t for c in plan_d2["site_cards"] for t in c["tickets"] if t["id"] == "4099")
            assert t4099["impact_tier"] == "P0" and t4099["prime_driver"] is True and t4099["prime_kind"] == "security", f"Malware ticket must elevate to P0 security Prime Driver: {t4099}"
            assert t4099["room_display"] == "214" and t4099["has_affected_staff"] is True, f"Room/Staff extraction failed: {t4099}"
            assert "Carter" not in t4099["affected_staff_display"], "Safe Screen must mask staff name!"

            rd = pd.record_room_done(prof_d, {"ticket_id": "4099", "shorthand": "ran full scan, cleaned extension, verified safe", "source": "signal"})
            assert rd["ok"] and rd["queued"]
            plan_q = eng.build_daily_plan(prof_d, safe_screen=True)
            assert any(n["ticket_id"] == "4099" for n in plan_q["phase_d"]["pending_room_notes"]), "Pending room notes queue missing #4099!"
            pd.mark_room_logged(prof_d, "4099", True)
            plan_logged = eng.build_daily_plan(prof_d, safe_screen=True)
            assert not any(n["ticket_id"] == "4099" for n in plan_logged["phase_d"]["pending_room_notes"]), "Logged room should clear from pending queue!"

            pd.apply_route_override(prof_d, {"action": "toggle_break", "break_num": 1})
            pd.apply_route_override(prof_d, {"action": "set_lunch", "lunch_start": "12:00 PM"})
            today_str = datetime.date.today().isoformat()
            pd.manage_tomorrow_plan(prof_d, {"action": "set_start", "site": "Cedar Elementary", "target_date": today_str})
            eng.clear_daily_session(prof_d)
            plan_next = eng.build_daily_plan(prof_d, safe_screen=True)
            assert plan_next["phase_d"]["start_anchor"] and plan_next["phase_d"]["start_anchor"]["site"] == "Cedar Elementary", "Tomorrow pin must survive nightly wipe!"

            # 9. Smart Morning Start Anchor (5-Intent Classifier), 3-Tier Outward Corridor, Closed-Ticket Pruning & Multi-Signal SDS Delivery Planner
            prof_c = pathlib.Path(td) / "corridor_test"
            (prof_c / "work_dispatch").mkdir(parents=True, exist_ok=True)
            (prof_c / "org_context.json").write_text(
                json.dumps({"org_name": "Example District", "local_llm": {"model": "qwen3.5:9b"}}),
                encoding="utf-8",
            )
            (prof_c / "privacy_policy.json").write_text(json.dumps({"custom_redact_terms": []}), encoding="utf-8")
            (prof_c / "work_dispatch" / "zone_config.json").write_text(
                json.dumps({
                    "zone_name": "Zone A",
                    "freshservice_group_matches": ["zone a"],
                    "assigned_tech_names": ["Alex Tech", "atech"],
                    "teammates": ["Jordan Field"],
                    "teams_filter": {"enabled": True, "allowed_channels": ["zone a", "field"]},
                    "sites": {
                        "Gateway One School": {"aliases": ["gateway one"], "address": "101 Gate Rd", "cluster_order": 5, "lat": 44.88, "lon": -123.06},
                        "Extension School": {"aliases": ["extension"], "address": "102 Ext Rd", "cluster_order": 4, "lat": 44.90, "lon": -123.03},
                        "Feeder Middle School": {"aliases": ["feeder middle"], "address": "103 Feeder Rd", "cluster_order": 3, "lat": 44.89, "lon": -123.04},
                        "Central Tech Hub": {"aliases": ["tech hub", "central hub"], "address": "104 Hub Rd", "cluster_order": 1, "lat": 44.90, "lon": -123.00},
                        "Outer Valley School": {"aliases": ["outer valley"], "address": "105 Outer Rd", "cluster_order": 2, "lat": 44.86, "lon": -123.02},
                    },
                    "commute_corridor": {
                        "enabled": True,
                        "tier_1_gateways": ["Gateway One School"],
                        "tier_1b_extensions": ["Extension School"],
                        "tier_2_feeders": ["Feeder Middle School"],
                        "tier_3_hub_sites": ["Central Tech Hub"],
                    },
                    "delivery_logistics": {
                        "enabled": True,
                        "pickup_hub_site": "Central Tech Hub",
                        "zone_tags": ["#zonea"],
                        "delivery_tags": ["#delivery"],
                        "staging_keywords": ["placed on the sds", "ready for delivery"],
                    },
                }),
                encoding="utf-8",
            )
            # Ingest tickets across tiers + a supply delivery ticket with projector keyword + a resolved ticket
            eng.ingest_payload(prof_c, {
                "tab_id": "freshservice_tickets",
                "source_view_url": "https://helpdesk.example.org/a/tickets/filters/open",
                "full_list_snapshot": True,
                "tickets": [
                    {"id": "5001", "group": "Zone A", "assignee": "Alex Tech", "site": "Outer Valley School", "subject": "Printer jam in office", "snippet": "Needs roller check", "status": "Open", "priority": "Medium"},
                    {"id": "5002", "group": "Zone A", "assignee": "Alex Tech", "site": "Gateway One School", "subject": "Audio hum in Room 12", "snippet": "Check speaker cable", "status": "Open", "priority": "Medium"},
                    {"id": "5003", "group": "Zone A", "assignee": "Unassigned", "site": "Feeder Middle School", "subject": "Projector HDMI adapter delivery", "snippet": "Item is ready for delivery and placed on the SDS", "status": "Open", "priority": "High"},
                    {"id": "5004", "group": "Zone A", "assignee": "Alex Tech", "site": "Extension School", "subject": "Old closed ticket", "snippet": "Fixed yesterday", "status": "Resolved", "priority": "High"},
                ],
            })
            # Teammate solo status ('Starting at Outer Valley School') MUST NOT hijack Alex Tech's start site!
            eng.ingest_payload(prof_c, {
                "tab_id": "teams_web",
                "teams_thread": {
                    "chat_title": "Zone A Field Chat",
                    "messages": [
                        {"author": "Jordan Field", "time": "6:50 AM", "text": "Starting at Outer Valley School this morning"},
                        {"author": "Warehouse Desk", "time": "6:55 AM", "text": "#delivery #zonea Ticket #5003 HDMI adapter waiting for delivery to Feeder Middle School"},
                    ],
                },
            })
            plan_c = eng.build_daily_plan(prof_c, safe_screen=False)
            pdc = plan_c["phase_d"]
            # Closed ticket #5004 pruned immediately
            c_tids = {t["id"] for c in plan_c["site_cards"] for t in c["tickets"]}
            assert "5004" not in c_tids, f"Resolved ticket #5004 must be pruned immediately: {c_tids}"
            # Teammate status went to teammate_site_coverage, NOT start_anchor
            assert pdc["start_anchor"] is None, f"Solo teammate status must never override start_anchor: {pdc['start_anchor']}"
            assert any(tc["site"] == "Outer Valley School" for tc in pdc["teammate_site_coverage"]), "Teammate coverage missing!"
            # Outward Corridor Tier 1 Gateway One School leads Stop #1 & Morning Brief even though cluster_order=5!
            assert plan_c["site_cards"][0]["site"] == "Gateway One School", f"Tier 1 corridor gateway should lead Stop #1, got {plan_c['site_cards'][0]['site']}"
            assert plan_c["morning_brief"]["first_stop"] == "Gateway One School", f"Morning brief should route to Tier 1 gateway: {plan_c['morning_brief']}"
            # Staged delivery #5003 must NOT be P0/prime_driver, and must correlate hashtag + teams_nl + ticket_notes into 1 card!
            t5003 = next(t for c in plan_c["site_cards"] for t in c["tickets"] if t["id"] == "5003")
            assert t5003["impact_tier"] == "P2" and t5003["prime_driver"] is False, f"Delivery ticket #5003 must not trigger P0 emergency: {t5003}"
            assert len(pdc["staged_deliveries"]) == 1, f"Expected 1 deduplicated staged_delivery card, got {pdc['staged_deliveries']}"
            sd0 = pdc["staged_deliveries"][0]
            assert set(sd0["signals_matched"]) >= {"hashtag", "teams_nl", "ticket_notes"}, f"Expected 3-signal correlation: {sd0}"
            assert sd0["recommendation_code"] == "pick_up_today", f"Expected route-aware Pick Up Today on Route: {sd0}"
            pd.apply_route_override(prof_c, {"action": "set_delivery_status", "delivery_id": sd0["delivery_id"], "status": "grab_today"})
            # Group directive provenance + confirm/override test
            eng.ingest_payload(prof_c, {
                "tab_id": "teams_web",
                "teams_thread": {
                    "chat_title": "Zone A Field Chat",
                    "messages": [
                        {"author": "Field Coordinator", "time": "7:02 AM", "text": "Team, let's start at Extension School for morning cart move"},
                    ],
                },
            })
            plan_dir = eng.build_daily_plan(prof_c, safe_screen=False)
            sa_dir = plan_dir["phase_d"]["start_anchor"]
            assert sa_dir and sa_dir["intent"] == "group_or_relayed_directive" and sa_dir["needs_confirmation"] is True, sa_dir
            pd.apply_route_override(prof_c, {"action": "dismiss_directive_start", "site": "Extension School"})
            plan_dis = eng.build_daily_plan(prof_c, safe_screen=False)
            assert plan_dis["phase_d"]["start_anchor"] is None, "Dismissed group directive should clear start_anchor!"

            # HOT-20261214-002 regression: teammate "Morning team, I'm starting at ..." + unattributed adhoc summary
            # must populate Teammate Site Coverage ONLY, while self-authored fuzzy corridor phrase wins cleanly!
            eng.ingest_payload(prof_c, {
                "tab_id": "comms_noise",
                "comms_tasks": [
                    {"id": "teams-adhoc-leak", "source": "teams:Zone A Field Chat", "channel_name": "Zone A Field Chat", "author": "", "title": "Starting at Central Tech Hub for morning check", "snippet": ""},
                ],
            })
            eng.ingest_payload(prof_c, {
                "tab_id": "teams_web",
                "teams_thread": {
                    "chat_title": "Zone A Field Chat",
                    "messages": [
                        {"author": "Jordan Field", "time": "7:05 AM", "text": "Morning team, I'm starting at Central Tech Hub today"},
                    ],
                },
            })
            plan_tm = eng.build_daily_plan(prof_c, safe_screen=False)
            assert plan_tm["phase_d"]["start_anchor"] is None, f"Teammate greeting / authorless task hijacked start_anchor: {plan_tm['phase_d']['start_anchor']}"
            assert any(tc["site"] == "Central Tech Hub" for tc in plan_tm["phase_d"]["teammate_site_coverage"]), plan_tm["phase_d"]["teammate_site_coverage"]

            eng.ingest_payload(prof_c, {
                "tab_id": "teams_web",
                "teams_thread": {
                    "chat_title": "Zone A Field Chat",
                    "messages": [
                        {"author": "Jordan Field", "time": "7:05 AM", "text": "Morning team, I'm starting at Central Tech Hub today"},
                        {"author": "Alex Tech", "time": "7:08 AM", "text": "i was sstarting somehwere between Gateway One, Extension or another school"},
                    ],
                },
            })
            plan_self = eng.build_daily_plan(prof_c, safe_screen=False)
            sa_self = plan_self["phase_d"]["start_anchor"]
            assert sa_self and sa_self["intent"] == "self_authored" and sa_self["site"] == "Gateway One School", f"Fuzzy self-authored corridor failed: {sa_self}"

            # 10. Phase E (Approved Option A): Adaptive Temporal Field Copilot, Move-vs-Stay Planner & Persistent commitments_ledger.json
            cmt_add = cmt.manage_commitment(prof_c, {
                "action": "add",
                "site": "Gateway One School",
                "room": "114",
                "summary": "Bring spare USB-C dock for science lab teacher",
                "trigger": "next_visit",
                "source": "onsite",
            })
            assert cmt_add["ok"] and cmt_add["item"]["site"] == "Gateway One School", cmt_add
            # Simulate geofence arrival at Gateway One School -> verify On-Site temporal phase, site promise recall & Move-vs-Stay stay_and_clear!
            eng.set_current_site(prof_c, "Gateway One School")
            plan_pe = eng.build_daily_plan(prof_c, safe_screen=False)
            pde = plan_pe["phase_d"]
            assert pde["temporal_copilot"]["phase"] == "onsite_execution" and pde["temporal_copilot"]["recommended_mode"] == "onsite", pde["temporal_copilot"]
            assert len(pde["commitments"]["focus_site_promises"]) == 1, f"Expected site promise recall on Gateway One School: {pde['commitments']}"
            assert pde["move_vs_stay"]["decision"] == "stay_and_clear", f"Expected stay_and_clear for 1 local P2 room with no external P0: {pde['move_vs_stay']}"

            # Simulate 7:00 PM nightly wipe -> commitments_ledger.json MUST survive overnight!
            eng.clear_daily_session(prof_c)
            plan_post_wipe = eng.build_daily_plan(prof_c, safe_screen=False)
            assert plan_post_wipe["phase_d"]["commitments"]["open_count"] == 1, "commitments_ledger.json must survive nightly daily_state wipe!"
            cmt.manage_commitment(prof_c, {"action": "done", "id": cmt_add["item"]["id"]})
            assert cmt.load_ledger(prof_c)["items"][0]["status"] == "done"
            assert 'rel="icon"' in srv.DASHBOARD_HTML and "<svg" in srv.FAVICON_SVG, "Work Dispatch favicon missing!"
            assert 'rel="icon"' in pcu.INSIGHTS_HTML and 'rel="icon"' in kbu.KB_STUDIO_HTML, "Insights/KB Studio favicon missing!"

            # 11. HOT-20261215-002 & Milestone L Part 3: Geofence Auto-Start + Conflict Guard, Soft-Intent/Thread-Reply/Weekday Guard,
            # Ticket-Implied Likely-Start Forecaster, Live SSE /api/stream?once=1 & Mobile Zero-Overflow Viewport Lock
            prof_ml = pathlib.Path(td) / "milestone_l_test"
            (prof_ml / "work_dispatch").mkdir(parents=True, exist_ok=True)
            (prof_ml / "org_context.json").write_text(json.dumps({"org_name": "Example District"}), encoding="utf-8")
            (prof_ml / "privacy_policy.json").write_text(json.dumps({"custom_redact_terms": []}), encoding="utf-8")
            (prof_ml / "work_dispatch" / "zone_config.json").write_text(
                (prof_c / "work_dispatch" / "zone_config.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            # Pin clock to Tuesday 2026-12-15 07:15 AM
            prev_clock = pd._SELFTEST_NOW_DT
            pd._SELFTEST_NOW_DT = datetime.datetime(2026, 12, 15, 7, 15, 0)
            try:
                eng.ingest_payload(prof_ml, {
                    "tab_id": "freshservice_tickets",
                    "tickets": [
                        {"id": "6001", "group": "Zone A", "assignee": "Alex Tech", "site": "Gateway One School", "subject": "Monitor cable check", "snippet": "Minor desk cable", "status": "Open", "priority": "Low"},
                        {"id": "6002", "group": "Zone A", "assignee": "Alex Tech", "site": "Extension School", "subject": "Deliver spare laptop dock", "snippet": "Picked up for delivery first thing tomorrow", "internal_notes": "Picked up for delivery in my van", "status": "Open", "priority": "Medium", "last_touched_by_me": True},
                        {"id": "6003", "group": "Zone A", "assignee": "Alex Tech", "site": "Feeder Middle School", "subject": "Room 104 speaker check", "snippet": "Low audio", "status": "Open", "priority": "Medium"},
                    ],
                })
                # (a) Weekday stale-day + negated-weekday guard (Monday or "Monday not Tuesday" read on Tuesday MUST NOT hijack Tuesday!)
                # + Solo teammate soft-intent & short thread-reply MUST stay in teammate_site_coverage ONLY!
                (prof_ml / "work_dispatch" / "location_log.json").write_text(
                    json.dumps({
                        "date": "2026-12-14",
                        "events": [{"time": "2026-12-14T15:35:00", "event": "enter", "site": "Central Tech Hub", "source": "owntracks", "method": "name"}],
                    }),
                    encoding="utf-8",
                )
                eng.ingest_payload(prof_ml, {
                    "tab_id": "teams_web",
                    "teams_thread": {
                        "chat_title": "Zone A Field Chat",
                        "messages": [
                            {"author": "Alex Tech", "time": "2026-12-14 06:50", "text": "Starting at Central Tech Hub Monday"},
                            {"author": "Alex Tech", "time": "6:55 AM", "text": "Start at Central Tech Hub Monday not Tuesday, not starting at Central Tech Hub today"},
                            {"author": "Jordan Field", "time": "7:01 AM", "text": "Looking at heading to Central Tech Hub today"},
                            {"author": "Coordinator", "time": "7:02 AM", "text": "Projector check open at Outer Valley School"},
                            {"author": "Jordan Field", "time": "7:03 AM", "text": "I'll take that first, on my way"},
                        ],
                    },
                })
                # Pre-launch check at 6:30 AM before rollout
                pd._SELFTEST_NOW_DT = datetime.datetime(2026, 12, 15, 6, 30, 0)
                plan_pre = eng.build_daily_plan(prof_ml, safe_screen=False)
                assert plan_pre["phase_d"]["temporal_copilot"]["phase"] == "morning_pre_launch", plan_pre["phase_d"]["temporal_copilot"]

                pd._SELFTEST_NOW_DT = datetime.datetime(2026, 12, 15, 7, 15, 0)
                plan_fc = eng.build_daily_plan(prof_ml, safe_screen=False)
                pd_fc = plan_fc["phase_d"]
                assert pd_fc["start_anchor"] is None, f"Stale/negated Monday msg or teammate soft-intent hijacked start_anchor: {pd_fc['start_anchor']}"
                cov_sites = {tc["site"] for tc in pd_fc["teammate_site_coverage"]}
                assert {"Central Tech Hub", "Outer Valley School"}.issubset(cov_sites), pd_fc["teammate_site_coverage"]
                assert pd_fc["temporal_copilot"]["phase"] == "in_transit_corridor", pd_fc["temporal_copilot"]
                # Ticket-implied Likely-Start Forecaster picks Extension School (EOD pickup carryover + self-touch + corridor extension!)
                lfc = pd_fc["likely_start_forecast"]
                assert lfc["site"] == "Extension School" and lfc["score"] >= 60, f"Expected Extension School from EOD carryover forecast: {lfc}"
                assert plan_fc["morning_brief"]["first_stop"] == "Extension School", f"Morning brief should surface likely-start forecast: {plan_fc['morning_brief']}"
                assert pd_fc["start_provenance"]["source_kind"] == "ticket_implied", pd_fc["start_provenance"]

                # (b) Soft-intent phrasing matrix + ticket-ref start + thread-context short reply
                soft_cases = [
                    ("I'll start at Feeder Middle School", "Feeder Middle School"),
                    ("Looking at heading to Gateway One School", "Gateway One School"),
                    ("Planning to start at Extension School", "Extension School"),
                    ("Thinking I'll swing by Feeder Middle School first", "Feeder Middle School"),
                    ("Might hit Gateway One School on the way in", "Gateway One School"),
                    ("Grabbing the Feeder Middle/Rm 104 issue first", "Feeder Middle School"),
                    ("I'll grab #6002 first", "Extension School"),
                ]
                for phrase_txt, exp_site in soft_cases:
                    eng.ingest_payload(prof_ml, {
                        "tab_id": "teams_web",
                        "teams_thread": {
                            "chat_title": "Zone A Field Chat",
                            "messages": [{"author": "Alex Tech", "time": "7:04 AM", "text": phrase_txt}],
                        },
                    })
                    p_chk = eng.build_daily_plan(prof_ml, safe_screen=False)
                    got_sa = p_chk["phase_d"]["start_anchor"]
                    assert got_sa and got_sa["site"] == exp_site, f"Soft-intent '{phrase_txt}' expected {exp_site}, got {got_sa}"

                eng.ingest_payload(prof_ml, {
                    "tab_id": "teams_web",
                    "teams_thread": {
                        "chat_title": "Zone A Field Chat",
                        "messages": [
                            {"author": "Coordinator", "time": "7:06 AM", "text": "Anyone near ticket #6001 today?"},
                            {"author": "Alex Tech", "time": "7:07 AM", "text": "Sounds good, I'll take that first, on my way"},
                        ],
                    },
                })
                plan_tr = eng.build_daily_plan(prof_ml, safe_screen=False)
                assert plan_tr["phase_d"]["start_anchor"]["site"] == "Gateway One School", f"Short reply thread-context resolution failed: {plan_tr['phase_d']['start_anchor']}"
                assert plan_tr["phase_d"]["live_teams_location"] and plan_tr["phase_d"]["live_teams_location"]["site"] == "Gateway One School", plan_tr["phase_d"]["live_teams_location"]

                # (c) HOT-20261215-002 Core Fix: Geofence Arrival Auto-Updates Start Site Silently (No Conflict -> No Manual Override!)
                gev_auto = pc.handle_geofence_event(prof_ml, {"_type": "transition", "event": "enter", "desc": "Extension School"})
                assert gev_auto["current_site"] == "Extension School", gev_auto
                plan_auto = eng.build_daily_plan(prof_ml, safe_screen=False)
                pd_auto = plan_auto["phase_d"]
                assert pd_auto["start_location_conflict"] is None, f"Should NOT alert when no meeting/directive conflicts: {pd_auto['start_location_conflict']}"
                assert pd_auto["start_anchor"]["site"] == "Extension School" and pd_auto["start_anchor"]["intent"] == "live_location_auto", pd_auto["start_anchor"]
                assert plan_auto["morning_brief"]["first_stop"] == "Extension School", plan_auto["morning_brief"]
                assert pd_auto["start_provenance"]["source_kind"] == "geofence_arrival", pd_auto["start_provenance"]
                assert pd_auto["temporal_copilot"]["phase"] == "onsite_execution", pd_auto["temporal_copilot"]

                # (d) HOT-20261215-002 Conflict Guard: Calendar Meeting at another site triggers alert + 1-tap dismiss silences it!
                eng.ingest_payload(prof_ml, {
                    "tab_id": "outlook_calendar",
                    "meetings": [
                        {"time": "7:45 AM", "title": "Principal AV walkthrough at Feeder Middle School", "location": "Feeder Middle School", "duration_mins": 30},
                    ],
                })
                plan_conf = eng.build_daily_plan(prof_ml, safe_screen=False)
                sc_conf = plan_conf["phase_d"]["start_location_conflict"]
                assert sc_conf and sc_conf["active"] and sc_conf["expected_site"] == "Feeder Middle School" and sc_conf["conflict_kind"] == "meeting", sc_conf
                assert plan_conf["phase_d"]["active_site"] == "Extension School", "Active cockpit must still follow actual geofence site!"
                pd.apply_route_override(prof_ml, {"action": "dismiss_start_conflict", "conflict_key": sc_conf["conflict_key"]})
                plan_dismissed = eng.build_daily_plan(prof_ml, safe_screen=False)
                assert plan_dismissed["phase_d"]["start_location_conflict"] is None, "Dismissed conflict must stay silent!"

                # (d2) Mid-day timestamp recency & Between-Stops Move-vs-Stay auto-follow:
                # 1) At 10:30 AM, a fresh Teams "heading to Feeder Middle School" in DM supersedes stale 7:15 AM geofence hold!
                pd._SELFTEST_NOW_DT = datetime.datetime(2026, 12, 15, 10, 35, 0)
                eng.ingest_payload(prof_ml, {
                    "tab_id": "teams_web",
                    "teams_thread": {
                        "chat_title": "Coordinator DM",
                        "is_dm": True,
                        "messages": [
                            {"author": "Alex Tech", "time": "10:30 AM", "text": "Heading over to Feeder Middle School now"},
                        ],
                    },
                })
                # Re-ingest older 7:07 AM channel AFTER 10:30 AM DM to prove actual message timestamp recency beats scrape time!
                eng.ingest_payload(prof_ml, {
                    "tab_id": "teams_web",
                    "teams_thread": {
                        "chat_title": "Zone A Field Chat",
                        "messages": [
                            {"author": "Alex Tech", "time": "7:07 AM", "text": "On my way to Gateway One School"},
                        ],
                    },
                })
                plan_mid = eng.build_daily_plan(prof_ml, safe_screen=False)
                assert plan_mid["phase_d"]["live_teams_location"]["site"] == "Feeder Middle School", f"Timestamp recency failed: {plan_mid['phase_d']['live_teams_location']}"
                assert plan_mid["phase_d"]["active_site"] == "Feeder Middle School", plan_mid["phase_d"]["active_site"]
                assert plan_mid["phase_d"]["temporal_copilot"]["phase"] == "in_transit_corridor", plan_mid["phase_d"]["temporal_copilot"]

                # 2) Geofence enter at Feeder Middle (10:42 AM) -> On-Site Cockpit; Geofence leave (11:05 AM) -> Between-Stops Move-vs-Stay!
                pd._SELFTEST_NOW_DT = datetime.datetime(2026, 12, 15, 10, 42, 0)
                pc.handle_geofence_event(prof_ml, {"_type": "transition", "event": "enter", "desc": "Feeder Middle School"})
                plan_arr_mid = eng.build_daily_plan(prof_ml, safe_screen=False)
                assert plan_arr_mid["phase_d"]["temporal_copilot"]["phase"] == "onsite_execution", plan_arr_mid["phase_d"]["temporal_copilot"]
                pd._SELFTEST_NOW_DT = datetime.datetime(2026, 12, 15, 11, 5, 0)
                eng.ingest_payload(prof_ml, {
                    "tab_id": "teams_web",
                    "teams_thread": {"chat_title": "Coordinator DM", "is_dm": True, "messages": []},
                })
                eng.ingest_payload(prof_ml, {
                    "tab_id": "teams_web",
                    "teams_thread": {"chat_title": "Zone A Field Chat", "messages": []},
                })
                pc.handle_geofence_event(prof_ml, {"_type": "transition", "event": "leave", "desc": "Feeder Middle School"})
                plan_between = eng.build_daily_plan(prof_ml, safe_screen=False)
                assert plan_between["phase_d"]["temporal_copilot"]["phase"] == "between_stops_move_vs_stay", plan_between["phase_d"]["temporal_copilot"]

                # (d3) Reversible PII Gatekeeper Scrub & Fail-Closed Rehydrate check
                raw_pii = "Check Room 104 for Ms. Taylor (jtaylor@demo-school.edu) at Gateway One School."
                scrubbed_pii, pii_map = pg.reversible_scrub(raw_pii, prof_ml)
                assert "jtaylor@demo-school.edu" not in scrubbed_pii and "Gateway One School" not in scrubbed_pii and "<EMAIL_01>" in scrubbed_pii, scrubbed_pii
                assert pg.reversible_rehydrate(scrubbed_pii, pii_map) == raw_pii, "Reversible PII rehydration mismatch!"
                try:
                    pg.reversible_rehydrate("Corrupted <PERSON_99> token", pii_map, fail_closed=True)
                    raise AssertionError("Fail-closed rehydrate should reject unresolved token!")
                except ValueError:
                    pass

                # (e) Live SSE /api/stream?once=1 + /api/state?since=<ver> Fast-Delta + Mobile Zero-Overflow Viewport Lock check
                import threading as _th
                import urllib.request as _ureq

                tsrv = srv.make_server(prof_ml, host="127.0.0.1", port=0)
                tport = tsrv.server_address[1]
                t_thread = _th.Thread(target=tsrv.serve_forever, daemon=True)
                t_thread.start()
                try:
                    with _ureq.urlopen(f"http://127.0.0.1:{tport}/api/stream?once=1&safe=0", timeout=5) as resp:
                        ctype = resp.headers.get("Content-Type", "")
                        body_sse = resp.read().decode("utf-8")
                    assert "text/event-stream" in ctype, f"Expected text/event-stream, got {ctype}"
                    assert "event: state\n" in body_sse and "data: " in body_sse, f"Malformed SSE frame: {body_sse[:200]}"
                    data_line = next(ln[len("data: "):] for ln in body_sse.splitlines() if ln.startswith("data: "))
                    sse_obj = json.loads(data_line)
                    assert sse_obj.get("state_version") and sse_obj["state_version"] == plan_between["state_version"], "Semantic state_version mismatch!"
                    with _ureq.urlopen(f"http://127.0.0.1:{tport}/api/state?safe=0&since={sse_obj['state_version']}", timeout=5) as resp_delta:
                        delta_obj = json.loads(resp_delta.read().decode("utf-8"))
                    assert delta_obj.get("unchanged") is True and delta_obj.get("state_version") == sse_obj["state_version"], f"Fast-delta unchanged check failed: {delta_obj}"
                    with _ureq.urlopen(f"http://127.0.0.1:{tport}/", timeout=5) as resp_h:
                        rendered_html = resp_h.read().decode("utf-8")
                    assert "viewport-fit=cover" in rendered_html and "overflow-x:clip" in rendered_html, "Mobile zero-overflow viewport lock missing on Dashboard!"
                    assert "text-size-adjust:100%" in rendered_html and "font-size:16px!important" in rendered_html, "Mobile text-size-adjust / iOS 16px input guard missing on Dashboard!"
                    assert ".pd-mode-bar{position:sticky;top:0" not in rendered_html, "Mobile sticky top:0 collision on .pd-mode-bar regressed!"
                    assert "Pin Current View" in rendered_html and "Why This Start:" in rendered_html and "pd-move-vs-stay-vehicle" in rendered_html, "Mobility auto-follow / provenance UI missing!"
                    assert "pd-pin-view-btn" in rendered_html and "pd-start-conflict-banner" in rendered_html and "EventSource" in rendered_html, "Mobility SSE auto-follow UI missing!"
                    assert "Field Copilot" in rendered_html and "wp-theme-toggle" in rendered_html and "pd-moment-ctas" in rendered_html and "pdApplyShorthandChip" in rendered_html, "HOT-20261215-011 Dispatch branding / moment-actionable UI missing!"
                    assert 'href="/pwa/manifest.json" crossorigin="use-credentials"' in rendered_html and 'onclick="' in rendered_html, "PWA manifest missing!"
                    assert 'content="#0f172a"' in rendered_html and "serviceWorker.register('/sw.js', {scope: '/'})" in rendered_html, "PWA theme-color / SW registration missing!"
                    for _pp, _ct in (("/pwa/manifest.json", "application/manifest+json"), ("/manifest.json", "application/manifest+json"),
                                     ("/pwa/icon-192.png", "image/png"), ("/pwa/icon-512.png", "image/png"),
                                     ("/pwa/apple-touch-icon.png", "image/png"), ("/sw.js", "application/javascript")):
                        with _ureq.urlopen(f"http://127.0.0.1:{tport}{_pp}", timeout=5) as _rp:
                            assert _rp.headers.get("Content-Type", "").startswith(_ct), f"{_pp} content-type {_rp.headers.get('Content-Type')}"
                            _body = _rp.read()
                            assert _body, f"{_pp} empty"
                            if _ct == "image/png":
                                assert _body[:8] == b"\x89PNG\r\n\x1a\n", f"{_pp} not a PNG"
                            if _pp == "/sw.js":
                                assert _rp.headers.get("Service-Worker-Allowed") == "/" and b"addEventListener('fetch'" in _body, "sw.js header/fetch listener missing"
                    outage_js_slice = rendered_html.split("const ob = document.getElementById('outage-banner')", 1)[1].split("document.getElementById('meetings-list')", 1)[0]
                    assert "JSON.stringify" not in outage_js_slice, "HTML attribute double-quote JSON.stringify regression in outage-banner!"
                    with _ureq.urlopen(f"http://127.0.0.1:{tport}/api/health", timeout=5) as resp_hlth:
                        hlth_obj = json.loads(resp_hlth.read().decode("utf-8"))
                    assert hlth_obj.get("ok") and len(str(hlth_obj.get("code_sha") or "")) == 12, f"/api/health code_sha missing: {hlth_obj}"
                    with _ureq.urlopen(f"http://127.0.0.1:{tport}/manifest.webmanifest", timeout=5) as resp_man:
                        man_obj = json.loads(resp_man.read().decode("utf-8"))
                    assert man_obj.get("short_name") == "Field Copilot", f"Manifest short_name mismatch: {man_obj}"
                    assert "viewport-fit=cover" in pcu.INSIGHTS_HTML and "minmax(min(100%" in pcu.INSIGHTS_HTML and "text-size-adjust:100%" in pcu.INSIGHTS_HTML and "font-size:16px!important" in pcu.INSIGHTS_HTML and 'id="cat-table" class="muted table-wrap"' in pcu.INSIGHTS_HTML, "Mobile responsive grid / text-size-adjust / table-wrap missing on Insights!"
                    assert "viewport-fit=cover" in kbu.KB_STUDIO_HTML and "minmax(min(100%" in kbu.KB_STUDIO_HTML and "text-size-adjust:100%" in kbu.KB_STUDIO_HTML and "font-size:16px!important" in kbu.KB_STUDIO_HTML, "Mobile responsive grid / text-size-adjust / iOS input guard missing on KB Studio!"

                    # (f) HOT-20261215-011: Informative Service Outage Alert enrichment + ack + Moment Cockpit heading_to
                    eng.ingest_payload(prof_ml, {
                        "tab_id": "freshservice_status",
                        "outage_alerts": [
                            {"title": "Investigating", "status": "active", "url": "https://status.freshservice.com"},
                            {"title": "Campus Wi-Fi intermittent at Feeder Middle School", "status": "active", "severity": "major", "summary": "APs dropping clients in 200 wing.", "affected_components": ["Campus Wireless"]},
                            {"title": "Service Status Alert", "status": "active", "url": "https://www.google.com/appsstatus/dashboard/", "page_title": "Google Workspace Status Dashboard"},
                        ],
                    })
                    pd.apply_route_override(prof_ml, {"action": "heading_to", "site": "Feeder Middle School"})
                    plan_out = eng.build_daily_plan(prof_ml, safe_screen=False)
                    oa_list = plan_out["outage_alerts"]
                    assert len(oa_list) == 3 and oa_list[0]["service"] == "Freshservice / Helpdesk Portal", oa_list
                    assert oa_list[0]["what_happening"] and oa_list[0]["who_affected"] and oa_list[0]["how_affected"], f"Outage must include What/Who/How: {oa_list[0]}"
                    assert "Feeder Middle School" in oa_list[1]["affected_sites"] and "6003" in oa_list[1]["related_ticket_ids"], f"Outage site/ticket cross-ref failed: {oa_list[1]}"
                    assert oa_list[2]["service"] == "Google Workspace / Chromebooks", f"AppsStatus vendor inference failed: {oa_list[2]}"
                    mc_now = plan_out["phase_d"]["moment_cockpit"]
                    assert plan_out["phase_d"]["temporal_copilot"]["phase"] == "in_transit_corridor", plan_out["phase_d"]["temporal_copilot"]
                    assert mc_now["ctas"] and any(c["action"] == "set_current" for c in mc_now["ctas"]), f"In-transit moment CTAs missing: {mc_now}"
                    pd.apply_route_override(prof_ml, {"action": "ack_outage", "outage_id": oa_list[0]["id"]})
                    plan_ack = eng.build_daily_plan(prof_ml, safe_screen=False)
                    assert plan_ack["outage_alerts"][0]["acknowledged"] is True, "Outage acknowledgement failed to persist!"

                    # (g) HOT-20261215-009: Phone Duty Rotation, Tomorrow Start Plan, Pattern Learning, Traffic Calibration, Weather Jacket & Winter Potluck
                    from modules.work_dispatch import field_context as _fc

                    z_09 = json.loads((prof_ml / "work_dispatch" / "zone_config.json").read_text(encoding="utf-8"))
                    z_09["phone_support"] = {
                        "enabled": True,
                        "my_team": "Zone A",
                        "team_zones": ["Zone A", "Zone B", "Zone C"],
                    }
                    z_09["sites"]["Extension High School"] = {
                        "aliases": ["extension hs"],
                        "address": "600 Ext Blvd, Example City, OR",
                        "cluster_order": 5,
                        "lat": 44.8920,
                        "lon": -123.0250,
                        "zone": "Zone A",
                        "in_primary_zone": True,
                    }
                    (prof_ml / "work_dispatch" / "zone_config.json").write_text(json.dumps(z_09, indent=2), encoding="utf-8")

                    # Clear earlier test overrides & set Tuesday 2026-12-15 07:30 AM (morning peak traffic!)
                    pd.apply_route_override(prof_ml, {"action": "reset"})
                    pd.apply_route_override(prof_ml, {"action": "clear_current"})
                    pd.manage_tomorrow_plan(prof_ml, {"action": "clear"})
                    pd._SELFTEST_NOW_DT = datetime.datetime(2026, 12, 15, 7, 30, 0)

                    # 1) Phone support chat parsing + tomorrow start ("highschool" normalization)
                    eng.ingest_payload(prof_ml, {
                        "tab_id": "teams_web",
                        "teams_thread": {
                            "chat_title": "Zone A Field Chat",
                            "messages": [
                                {"author": "Coordinator", "time": "7:12 AM", "text": "Our team has phones this week. Pat got volunteered for phones Wednesday, Friday is still up in the air."},
                                {"author": "Alex Tech", "time": "7:15 AM", "text": "I'll take phones Tuesday today. Also I plan to start at Extension Highschool tomorrow before our WOW meeting."},
                            ],
                        },
                    })
                    ps_view = _fc.build_phone_support_view(prof_ml, z_09, now_dt=pd._SELFTEST_NOW_DT)
                    assert ps_view["is_our_week"] is True and ps_view["today_status"] == "me", f"Phone support today status failed: {ps_view}"
                    day_map = {d["day"]: d for d in ps_view["days"]}
                    assert day_map["Wed"]["assignee"] == "Pat" and day_map["Wed"]["status"] == "volunteered", day_map["Wed"]
                    assert day_map["Fri"]["status"] == "up_in_air", day_map["Fri"]

                    ndp_09 = pd.load_next_day_plan(prof_ml)
                    assert ndp_09["start_site"] == "Extension High School" and ndp_09.get("start_source") == "teams_tomorrow", f"Tomorrow start not saved: {ndp_09}"

                    # 2) Historical start-location pattern learning (3 past Tuesdays at Gateway One School!)
                    for past_d in ("2026-11-24", "2026-12-01", "2026-12-08"):
                        _fc.record_start_arrival(
                            prof_ml,
                            "Gateway One School",
                            f"{past_d}T07:05:00",
                            planned_site="Gateway One School",
                            meeting_sites=["Central Tech Hub"],
                            now_dt=pd._SELFTEST_NOW_DT,
                        )
                    pat_prof = _fc.compute_start_pattern_profile(prof_ml, z_09, pd._SELFTEST_NOW_DT, active_meeting_sites=["Central Tech Hub"])
                    assert pat_prof["top_pattern_site"] == "Gateway One School" and pat_prof["plan_accuracy_pct"] == 100, pat_prof

                    # 3) Geofence travel-time calibration + morning peak traffic brief
                    _fc.record_travel_leg(prof_ml, "Gateway One School", "Feeder Middle School", "2026-12-15T07:35:00", "2026-12-15T07:53:00")
                    leg_cal = _fc.estimate_leg_travel(prof_ml, "Gateway One School", "Feeder Middle School", 7 * 60 + 40, z_09, allow_network=False)
                    assert leg_cal["source"] == "calibrated" and leg_cal["mins"] >= 18, leg_cal

                    # 4) Weather rain-jacket timing (start_of_day vs later_on) + Winter season + WOW Winter Potluck
                    loc_ov_09 = eng.load_local_override(prof_ml)
                    loc_ov_09["home_coords"] = {"lat": 44.87, "lon": -123.08}
                    loc_ov_09["mock_weather"] = [
                        {"hour": h, "temp_f": 41 if h < 10 else 48, "precip_prob": 75 if h < 10 else 10, "precip_in": 0.08 if h < 10 else 0.0, "weather_code": 61 if h < 10 else 2, "wind_mph": 10}
                        for h in range(7, 18)
                    ]
                    eng.save_local_override(prof_ml, loc_ov_09)
                    w_start = _fc.get_weather_overlay(prof_ml, z_09, loc_ov_09, now_dt=pd._SELFTEST_NOW_DT, allow_network=False)
                    assert w_start["rain_jacket_timing"] == "start_of_day" and "start of day" in w_start["jacket_summary"].lower(), w_start

                    w_later = _fc.classify_weather_advisory([
                        {"hour": h, "temp_f": 52, "precip_prob": 10 if h < 14 else 70, "precip_in": 0.0 if h < 14 else 0.05, "weather_code": 2 if h < 14 else 61, "wind_mph": 8}
                        for h in range(7, 18)
                    ], now_dt=pd._SELFTEST_NOW_DT)
                    assert w_later["rain_jacket_timing"] == "later_on" and "2:00 PM" in w_later["jacket_summary"], w_later

                    # 5) Persistent WOW Winter Potluck meeting + HTTP POST endpoints
                    req_mtg = _ureq.Request(
                        f"http://127.0.0.1:{tport}/api/route/meeting",
                        data=json.dumps({
                            "action": "add",
                            "title": "WOW Winter Potluck & All-Hands",
                            "time": "9:00 AM",
                            "date": "2026-12-16",
                            "location": "Central Tech Hub",
                            "notes": "Bring warm crockpot dish",
                            "mandatory": True,
                        }).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with _ureq.urlopen(req_mtg, timeout=5) as r_m:
                        assert json.loads(r_m.read().decode("utf-8"))["ok"] is True

                    req_ps = _ureq.Request(
                        f"http://127.0.0.1:{tport}/api/route/phone-support",
                        data=json.dumps({"action": "set_day", "day": "Fri", "status": "teammate", "assignee": "Sam"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with _ureq.urlopen(req_ps, timeout=5) as r_p:
                        assert json.loads(r_p.read().decode("utf-8"))["ok"] is True

                    plan_09 = eng.build_daily_plan(prof_ml, safe_screen=False)
                    pd_09 = plan_09["phase_d"]
                    assert pd_09["season_info"]["season"] == "winter", pd_09["season_info"]
                    assert pd_09["weather_overlay"]["rain_jacket_timing"] == "start_of_day", pd_09["weather_overlay"]
                    assert pd_09["start_travel_brief"]["site"] and pd_09["start_travel_brief"]["traffic_delay_mins"] > 0, pd_09["start_travel_brief"]
                    assert any(m["theme_kind"] == "winter_potluck" and m["is_tomorrow"] for m in pd_09["enriched_meetings"]), pd_09["enriched_meetings"]
                    assert any(d["day"] == "Fri" and d["assignee"] == "Sam" for d in pd_09["phone_support"]["days"]), pd_09["phone_support"]
                    assert "pd-phone-support-card" in rendered_html and "pd-potluck-card" in rendered_html and "pd-weather-strip" in rendered_html and "pdCycleSeason" in rendered_html, "HOT-20261215-009 UI hooks missing!"
                    assert "wp-feedback-drawer" in rendered_html and "wpScrubPii" in rendered_html, "Zero-PII feedback widget missing from Dispatch root HTML!"

                    syn_email = f"guest.{secrets.token_urlsafe(6).lower()}@example.org"
                    req_fb1 = _ureq.Request(
                        f"http://127.0.0.1:{tport}/api/feedback",
                        data=json.dumps({
                            "category": "sis_companion",
                            "claimed_circle": "client",
                            "title": "Classroom bell awareness",
                            "text": f"Teacher {syn_email} 555-867-5309 needs passing-period dispatch quiet hours.",
                        }).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with _ureq.urlopen(req_fb1, timeout=5) as r_fb1:
                        fb1 = json.loads(r_fb1.read().decode("utf-8"))
                        assert fb1["ok"] is True and fb1["trust_tier"] == "casual_or_client" and fb1["governance_state"] == "QUARANTINED_INBOX", fb1
                        assert "<EMAIL_REDACTED>" in fb1["item"]["clean_text"] and "<PHONE_REDACTED>" in fb1["item"]["clean_text"], fb1
                        assert syn_email not in fb1["item"]["clean_text"], "Raw synthetic email leaked into feedback ledger!"

                    with _ureq.urlopen(req_fb1, timeout=5) as r_fb2:
                        fb2 = json.loads(r_fb2.read().decode("utf-8"))
                        assert fb2["ok"] is True and fb2["deduplicated"] is True and fb2["occurrence_count"] == 2, fb2

                    with _ureq.urlopen(f"http://127.0.0.1:{tport}/api/feedback", timeout=5) as r_fbg:
                        fbg = json.loads(r_fbg.read().decode("utf-8"))
                        assert fbg["ok"] is True and fbg["counts"]["quarantined_inbox"] == 1 and len(fbg["items"]) == 1, fbg
                finally:
                    tsrv.shutdown()
                    tsrv.server_close()

                # (h) IDEA-030: Morning Start-Site Teams Classifier Edge Cases & Privacy-Walled Coordinator Task Deduplication
                prof_30 = pathlib.Path(td) / "idea030_test"
                (prof_30 / "work_dispatch").mkdir(parents=True, exist_ok=True)
                (prof_30 / "org_context.json").write_text(json.dumps({"org_name": "Example District"}), encoding="utf-8")
                (prof_30 / "privacy_policy.json").write_text(json.dumps({"custom_redact_terms": []}), encoding="utf-8")
                (prof_30 / "work_dispatch" / "zone_config.json").write_text(json.dumps(z_09, indent=2), encoding="utf-8")

                # 1. Start-site classifier edge cases
                assert pd.classify_teams_location_intent("Coordinator", "Are you starting at Central Tech Hub?", z_09) == "general_mention"
                assert pd.classify_teams_location_intent("Coordinator", "Anyone starting at Gateway One School?", z_09) == "general_mention"
                assert pd.classify_teams_location_intent("Coordinator", "Can you start at Feeder Middle School?", z_09) == "direct_assignment"
                assert pd.classify_teams_location_intent("Coordinator", "Jordan Field, can you start at Feeder Middle School?", z_09) == "solo_teammate_status"
                assert pd.classify_teams_location_intent("Coordinator", "Start at Extension School today", z_09, is_dm=True) == "direct_assignment"
                assert pd.is_self_author("Alex Tech (IT)", z_09) is True
                assert pd.is_self_author("Participant", z_09) is False
                assert pd.extract_start_site_from_text("Was planning to start at Central Tech Hub, actually starting at Gateway One School instead", z_09) == "Gateway One School"
                assert pd.extract_start_site_from_text("No longer starting at Central Tech Hub; cancelled start at Feeder Middle School", z_09) == ""

                # Same-sentence comma-split today + tomorrow + newer direct_assignment overriding older self_authored
                pd.manage_tomorrow_plan(prof_30, {"action": "clear"})
                eng.ingest_payload(prof_30, {
                    "tab_id": "teams_web",
                    "teams_thread": {
                        "chat_title": "Zone A Field Chat",
                        "messages": [
                            {"author": "Participant", "time": "6:20 AM", "text": "Are you starting at Central Tech Hub?"},
                            {"author": "Alex Tech (IT)", "time": "6:30 AM", "text": "Starting at Extension High School tomorrow, and Gateway One School today"},
                        ],
                    },
                })
                plan_30a = eng.build_daily_plan(prof_30, safe_screen=False)
                assert plan_30a["phase_d"]["start_anchor"]["site"] == "Gateway One School", plan_30a["phase_d"]["start_anchor"]
                assert pd.load_next_day_plan(prof_30)["start_site"] == "Extension High School", pd.load_next_day_plan(prof_30)
                assert all(tc["teammate"] != "Participant" for tc in plan_30a["phase_d"]["teammate_site_coverage"]), "Placeholder 'Participant' leaked into teammate coverage!"

                # Newer 7:10 AM direct assignment supersedes older 6:30 AM self start; live_teams_location updates morning_brief
                eng.ingest_payload(prof_30, {
                    "tab_id": "teams_web",
                    "teams_thread": {
                        "chat_title": "Zone A Field Chat",
                        "messages": [
                            {"author": "Alex Tech", "time": "6:30 AM", "text": "Starting at Gateway One School today"},
                            {"author": "Coordinator", "time": "7:10 AM", "text": "Can you start at Feeder Middle School instead?"},
                        ],
                    },
                })
                plan_30b = eng.build_daily_plan(prof_30, safe_screen=False)
                assert plan_30b["phase_d"]["start_anchor"]["site"] == "Feeder Middle School", plan_30b["phase_d"]["start_anchor"]
                assert plan_30b["phase_d"]["start_anchor"]["intent"] == "direct_assignment"

                eng.ingest_payload(prof_30, {
                    "tab_id": "teams_web",
                    "teams_thread": {
                        "chat_title": "Coordinator DM",
                        "is_dm": True,
                        "messages": [
                            {"author": "Alex Tech", "time": "7:20 AM", "text": "Heading over to Extension School now"},
                        ],
                    },
                })
                plan_30c = eng.build_daily_plan(prof_30, safe_screen=False)
                assert plan_30c["morning_brief"]["first_stop"] == "Extension School", f"Morning brief must honor live_teams_location: {plan_30c['morning_brief']}"

                # 2. Coordinator & Inbox Ticket Deduplication (SR/INC IDs, fuzzy site+topic, closed tickets, snapshot retirement)
                eng.ingest_payload(prof_30, {
                    "tab_id": "freshservice_tickets",
                    "tickets": [
                        {"id": "SR-7001", "group": "Zone A", "assignee": "Alex Tech", "site": "Gateway One School", "subject": "Classroom projector down in Room 114", "snippet": "No HDMI signal on wall plate", "status": "Open"},
                        {"id": "INC-7002", "group": "Zone A", "assignee": "Alex Tech", "site": "Feeder Middle School", "subject": "Front office printer offline", "snippet": "PaperCut queue stalled", "status": "Open"},
                        {"id": "7099", "group": "Zone A", "assignee": "Alex Tech", "site": "Extension School", "subject": "Old speaker hum", "snippet": "Resolved", "status": "Resolved"},
                    ],
                })
                eng.ingest_payload(prof_30, {
                    "tab_id": "outlook_web",
                    "comms_tasks": [
                        {"id": "mail-old-stale", "source": "outlook", "title": "Old stale email", "snippet": "Should retire on next outlook snapshot"},
                    ],
                })
                eng.ingest_payload(prof_30, {
                    "tab_id": "outlook_web",
                    "comms_tasks": [
                        {"id": "mail-sr7001", "source": "outlook", "title": "Re: [Ticket #7001] Classroom projector down", "snippet": "Requester replied with prep period 3rd hour"},
                        {"id": "mail-closed-7099", "source": "outlook", "title": "Ticket #7099 Old speaker hum", "snippet": "Follow up check"},
                    ],
                })
                eng.ingest_payload(prof_30, {
                    "tab_id": "teams_web",
                    "comms_tasks": [
                        {"id": "teams-unread-old", "source": "teams", "channel_name": "Zone A Field Chat", "title": "Zone A Field Chat: check SR-7001", "snippet": "projector in Room 114"},
                    ],
                })
                eng.ingest_payload(prof_30, {
                    "tab_id": "teams_web",
                    "comms_tasks": [
                        {"id": "teams-coord-sr7001", "source": "teams", "channel_name": "Zone A Field Chat", "title": "Coordinator: check SR-7001 projector", "snippet": "Room 114 projector"},
                        {"id": "teams-coord-fuzzy", "source": "teams", "channel_name": "Zone A Field Chat", "title": "Gateway One Rm 114 projector wall plate down", "snippet": "Teacher cannot cast"},
                        {"id": "teams-coord-closed", "source": "teams", "channel_name": "Zone A Field Chat", "title": "Ticket #7099 closed earlier today", "snippet": ""},
                        {"id": "teams-coord-distinct-site", "source": "teams", "channel_name": "Zone A Field Chat", "title": "Gateway One gym scoreboard audio check", "snippet": "Prep before Friday game"},
                        {"id": "teams-coord-kb", "source": "teams", "channel_name": "Zone A Field Chat", "title": "Review 3 KB articles due Friday", "snippet": "2 remaining to check"},
                        {"id": "teams-dup-kb", "source": "teams", "channel_name": "Zone A Field Chat", "title": "Review 3 KB articles due Friday", "snippet": "Duplicate ask"},
                    ],
                })
                plan_30d = eng.build_daily_plan(prof_30, safe_screen=True)
                cids_30 = {c["id"] for c in plan_30d["comms_tasks"]}
                assert "mail-old-stale" not in cids_30 and "teams-unread-old" not in cids_30, f"Stale snapshot items did not retire: {cids_30}"
                assert "mail-sr7001" not in cids_30 and "mail-closed-7099" not in cids_30, f"SR/closed Outlook mail leaked: {cids_30}"
                assert "teams-coord-sr7001" not in cids_30 and "teams-coord-fuzzy" not in cids_30 and "teams-coord-closed" not in cids_30, f"Duplicate coordinator/closed ticket tasks leaked: {cids_30}"
                assert {"teams-coord-distinct-site", "teams-coord-kb"}.issubset(cids_30), f"Distinct non-ticket coordinator tasks were wrongly dropped: {cids_30}"
                assert "teams-dup-kb" not in cids_30, f"Duplicate KB ask was not collapsed: {cids_30}"
                assert plan_30d["phase_a_stats"]["coordinator_deduped"] >= 5, plan_30d["phase_a_stats"]
                sr7001 = next(t for c in plan_30d["site_cards"] for t in c["tickets"] if t["id"] == "SR-7001")
                assert sr7001["outlook_reply_ping"] is True, "SR-7001 reply ping failed to attach after prefix normalization!"
            finally:
                pd._SELFTEST_NOW_DT = prev_clock

    print("[SELFTEST PASS] Phase A-E + Milestone L Mobility Field Copilot OK: Geofence Auto-Start, Conflict Guard, Soft-Intent/Thread/Weekday Guard, Forecaster & Live SSE.")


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
    elif cmd == "room-done":
        note_txt = " ".join(getattr(args, "notes", []) or []).strip()
        res = pd.record_room_done(prof_dir, {"ticket_id": args.ticket_id, "shorthand": note_txt, "source": "signal"})
        print(f"[ROOM-DONE] Ticket #{res.get('ticket_id')} queued for Desk Notes." if res.get("ok") else f"[ERR] {res.get('error')}")
    elif cmd == "break":
        res = pd.apply_route_override(prof_dir, {"action": "toggle_break", "break_num": int(args.num)})
        print(f"[BREAK] Breaks taken today: {res.get('breaks_taken')}")
    elif cmd == "lunch":
        val = " ".join(getattr(args, "value", []) or []).strip()
        if not val or val.lower() in ("done", "taken"):
            res = pd.apply_route_override(prof_dir, {"action": "set_lunch", "lunch_taken": True})
        else:
            res = pd.apply_route_override(prof_dir, {"action": "set_lunch", "lunch_start": val})
        print(f"[LUNCH] taken={res.get('lunch_taken')} start={res.get('lunch_start')}")
    elif cmd == "tomorrow":
        act = "set_start" if args.action == "start" else args.action
        sname = " ".join(getattr(args, "site", []) or []).strip()
        res = pd.manage_tomorrow_plan(prof_dir, {"action": act, "site": sname})
        print(f"[TOMORROW] {res.get('tomorrow_plan', {}).get('pinned_sites', [])}" if res.get("ok") else f"[ERR] {res.get('error')}")
    elif cmd == "promise":
        summary_txt = " ".join(getattr(args, "summary", []) or []).strip()
        res = cmt.manage_commitment(
            prof_dir,
            {
                "action": "add",
                "summary": summary_txt,
                "site": getattr(args, "site", ""),
                "room": getattr(args, "room", ""),
                "trigger": getattr(args, "trigger", "next_visit"),
                "source": "cli",
            },
        )
        print(f"[PROMISE SAVED] {res['item']['id']} ({res['item']['site'] or 'general'}): {res['item']['summary']}" if res.get("ok") else f"[ERR] {res.get('error')}")
    elif cmd == "token":
        tok = srv.get_or_create_token(prof_dir)
        print(f"[OK] Local extension token ready (length={len(tok)}) at {eng.dispatch_dir(prof_dir) / '.dispatch_token'}")
    elif cmd == "morning-brief":
        brief = eng.build_morning_brief(prof_dir)
        txt = eng.format_morning_brief_text(brief)
        print(txt)
        if getattr(args, "export_drive", False):
            paths = eng.export_scrubbed_gameplan_md(prof_dir)
            print("[OK] Exported Drive gameplan: " + ", ".join(paths))
        if getattr(args, "send_signal", False):
            _send_signal_brief(txt)
    elif cmd == "mode":
        if getattr(args, "summer", None) in ("on", "off"):
            res = eng.set_summer_project_mode(prof_dir, args.summer == "on")
            print(f"[OK] Summer Project Mode -> {'ON' if res['summer_project_mode'] else 'OFF'}")
        else:
            plan = eng.build_daily_plan(prof_dir, safe_screen=True)
            print(f"[INFO] Summer Project Mode is currently {'ON' if plan.get('summer_project_mode') else 'OFF'}")
    elif cmd == "setup-local":
        _run_local_override_gui(prof_dir)
    elif cmd == "geo-token":
        tok = pc.get_or_create_geo_token(prof_dir)
        if getattr(args, "show", False):
            print(tok)
        else:
            print(f"[OK] Geofence webhook token ready (length={len(tok)}) at {pc.geo_token_path(prof_dir)}")
            print("     Run with --show locally when configuring Tasker or OwnTracks.")
    elif cmd == "metrics":
        m = pc.build_metrics_summary(prof_dir, safe_screen=True)
        print(f"[METRICS | {m['zone_team_label']} vs {m['peer_group_label']} | 30d]")
        print(f"  You: ImpactPts={m['me'].get('impact_score',0)} Open={m['me']['open']} Resolved={m['me']['resolved']} HighImpact={m['me']['high_impact']} CB%={m['me'].get('cb_pct',0)}%")
        print(f"  Zone Peer Avg ({m['zone_peer_count']}): Open={m['zone_avg']['open']} Resolved={m['zone_avg']['resolved']}")
        print(f"  {m['peer_group_label']} Avg ({m['all_peer_count']}): Open={m['peer_tier_avg']['open']} Resolved={m['peer_tier_avg']['resolved']}")


def register_subparser(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="wd_cmd", required=True)
    sub.add_parser("selftest", help="Run non-destructive unit tests for Work Dispatch & KB Mirror")
    p_rd = sub.add_parser("room-done", help="Mark room done & queue shorthand notes for Desk drafting")
    p_rd.add_argument("ticket_id")
    p_rd.add_argument("notes", nargs="*")
    p_brk = sub.add_parser("break", help="Toggle break 1 or 2 taken")
    p_brk.add_argument("num", nargs="?", default="1")
    p_lun = sub.add_parser("lunch", help="Mark lunch done/auto or set time (e.g. 12:00 PM)")
    p_lun.add_argument("value", nargs="*")
    p_tom = sub.add_parser("tomorrow", help="Pin a site for tomorrow (add|start|remove|clear)")
    p_tom.add_argument("action", choices=["add", "start", "remove", "clear"])
    p_tom.add_argument("site", nargs="*")
    p_prm = sub.add_parser("promise", help="Capture a persistent hallway/chat commitment into commitments_ledger.json")
    p_prm.add_argument("summary", nargs="+")
    p_prm.add_argument("--site", default="")
    p_prm.add_argument("--room", default="")
    p_prm.add_argument("--trigger", choices=["next_visit", "today", "desk_followup"], default="next_visit")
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

    p_mb = sub.add_parser("morning-brief", help="Generate PII-scrubbed 6:00 AM start-of-day route & departure brief")
    p_mb.add_argument("--send-signal", action="store_true", help="Deliver brief via local Signal bridge")
    p_mb.add_argument("--export-drive", action="store_true", help="Also refresh scrubbed Drive gameplan Markdown")
    p_mode = sub.add_parser("mode", help="View or toggle Summer Project Mode")
    p_mode.add_argument("--summer", choices=["on", "off"], default=None, help="Set Summer Project Mode on or off")
    sub.add_parser("setup-local", help="Configure gitignored local_override.json (planning space, start time, commute)")

    p_geo = sub.add_parser("geo-token", help="Show or initialize local Android geofence webhook token")
    p_geo.add_argument("--show", action="store_true", help="Print raw token locally for Tasker/OwnTracks setup")
    sub.add_parser("metrics", help="Print PII-safe 30-day ticket metrics comparison")
