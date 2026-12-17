"""Phase E (Carbon Temporal Field Copilot): Persistent Commitments Ledger, Quantitative Move-vs-Stay
Transition Planner, and Adaptive Temporal Phase Resolver.

100% generic public module — zero organization, campus, staff, domain, or personal strings.
`commitments_ledger.json` lives inside the profile's gitignored `work_dispatch/` runtime directory
and intentionally survives the 7:00 PM `daily_state.json` snapshot wipe.
"""
from __future__ import annotations

import datetime
import json
import pathlib
import uuid
from typing import Any

from modules.work_dispatch import engine as eng

VALID_TRIGGERS = ("next_visit", "today", "desk_followup")


def ledger_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "commitments_ledger.json"


def load_ledger(profile_dir: pathlib.Path, prune_completed_days: int = 30) -> dict[str, Any]:
    p = ledger_path(profile_dir)
    default = {"schema_version": 1, "items": []}
    if not p.exists():
        return default
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
            return default
    except Exception:
        return default

    cutoff = (datetime.date.today() - datetime.timedelta(days=prune_completed_days)).isoformat()
    kept: list[dict[str, Any]] = []
    dirty = False
    for it in raw["items"]:
        if not isinstance(it, dict):
            dirty = True
            continue
        if it.get("status") == "done":
            comp_date = str(it.get("completed_at") or "")[:10]
            if comp_date and comp_date < cutoff:
                dirty = True
                continue
        kept.append(it)
    raw["items"] = kept
    if dirty:
        save_ledger(profile_dir, raw)
    return raw


def save_ledger(profile_dir: pathlib.Path, data: dict[str, Any]) -> pathlib.Path:
    p = ledger_path(profile_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)
    eng.notify_state_changed()
    return p


def manage_commitment(profile_dir: pathlib.Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Add, complete, reopen, or delete a persistent verbal/chat commitment."""
    action = str(payload.get("action") or "add").strip().lower()
    zone_cfg = eng.load_zone_config(profile_dir)
    ledger = load_ledger(profile_dir)
    items: list[dict[str, Any]] = ledger.get("items") or []
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    if action == "add":
        summary = str(payload.get("summary") or payload.get("text") or "").strip()[:280]
        if not summary:
            return {"ok": False, "error": "Commitment summary text is required."}
        raw_site = str(payload.get("site") or "").strip()
        resolved_site = raw_site
        if raw_site:
            matched = eng.match_site(raw_site, zone_cfg)
            if matched and matched != "Unmapped / District":
                resolved_site = matched
        else:
            inferred = eng.match_site(summary, zone_cfg)
            if inferred and inferred != "Unmapped / District":
                resolved_site = inferred
        room = str(payload.get("room") or "").strip()[:32]
        trigger = str(payload.get("trigger") or "next_visit").strip().lower()
        if trigger not in VALID_TRIGGERS:
            trigger = "next_visit"
        entry = {
            "id": f"cmt-{uuid.uuid4().hex[:8]}",
            "site": resolved_site,
            "room": room,
            "summary": summary,
            "trigger": trigger,
            "source": str(payload.get("source") or "dashboard")[:24],
            "ticket_id": str(payload.get("ticket_id") or "").strip().lstrip("#")[:20],
            "status": "open",
            "created_at": now_iso,
            "completed_at": "",
        }
        items.insert(0, entry)
        ledger["items"] = items[:200]
        save_ledger(profile_dir, ledger)
        return {"ok": True, "action": "add", "item": entry}

    cid = str(payload.get("id") or "").strip()
    if not cid:
        return {"ok": False, "error": "Commitment 'id' is required."}

    if action == "delete":
        before = len(items)
        items = [x for x in items if str(x.get("id")) != cid]
        ledger["items"] = items
        save_ledger(profile_dir, ledger)
        return {"ok": True, "action": "delete", "deleted": before - len(items)}

    target = next((x for x in items if str(x.get("id")) == cid), None)
    if not target:
        return {"ok": False, "error": f"Commitment '{cid}' not found."}

    if action in ("done", "complete"):
        target["status"] = "done"
        target["completed_at"] = now_iso
    elif action == "reopen":
        target["status"] = "open"
        target["completed_at"] = ""
    elif action == "set_trigger":
        trig = str(payload.get("trigger") or "next_visit").strip().lower()
        if trig in VALID_TRIGGERS:
            target["trigger"] = trig
    else:
        return {"ok": False, "error": f"Unknown commitment action: {action}"}

    save_ledger(profile_dir, ledger)
    return {"ok": True, "action": action, "item": target}


def build_commitments_view(
    profile_dir: pathlib.Path,
    tickets: list[dict[str, Any]],
    pending_room_notes: list[dict[str, Any]],
    staged_deliveries: list[dict[str, Any]],
    focus_site: str,
    clean_fn,
) -> dict[str, Any]:
    """Assemble First-Class Commitments & Follow-Ups Ledger view:
    1. Open verbal/chat promises (with automatic per-site recall for `focus_site`)
    2. Easy-Close Detector (`IDEA-007`: confirmed fixed, logged room-done, or delivered items)
    3. Waiting-on-User Cadence Nudges (Day 2+ gentle ping vs Day 5+ final close draft)
    """
    ledger = load_ledger(profile_dir)
    open_promises: list[dict[str, Any]] = []
    recent_done: list[dict[str, Any]] = []
    by_site: dict[str, list[dict[str, Any]]] = {}

    for raw in ledger.get("items") or []:
        view_item = {
            "id": str(raw.get("id") or ""),
            "site": str(raw.get("site") or ""),
            "room": str(raw.get("room") or ""),
            "summary_display": clean_fn(str(raw.get("summary") or "")),
            "trigger": str(raw.get("trigger") or "next_visit"),
            "source": str(raw.get("source") or "dashboard"),
            "ticket_id": str(raw.get("ticket_id") or ""),
            "status": str(raw.get("status") or "open"),
            "created_at": str(raw.get("created_at") or ""),
        }
        if view_item["status"] == "open":
            open_promises.append(view_item)
            if view_item["site"]:
                by_site.setdefault(view_item["site"].lower(), []).append(view_item)
        else:
            recent_done.append(view_item)

    easy_close: list[dict[str, Any]] = []
    waiting_nudges: list[dict[str, Any]] = []
    drafted_tids = {
        str(n.get("ticket_id"))
        for n in pending_room_notes
        if n.get("internal_draft") or n.get("staff_draft")
    }
    grab_today_tids = {
        str(d.get("ticket_id"))
        for d in staged_deliveries
        if d.get("status_pill") == "grab_today" and d.get("ticket_id")
    }

    for t in tickets:
        if t.get("checked"):
            continue
        tid = str(t.get("id") or "")
        days_w = int(t.get("days_waiting") or 0)
        st_low = str(t.get("status") or "").lower()
        is_waiting_status = "waiting" in st_low or "pending" in st_low

        if t.get("ready_to_close") or tid in drafted_tids or t.get("room_done_logged"):
            why = (
                "Notes drafted — ready to paste & close"
                if tid in drafted_tids
                else ("Requester confirmed / stale ready-to-close" if t.get("ready_to_close") else "Room marked logged")
            )
            easy_close.append({
                "ticket_id": tid,
                "site": str(t.get("site") or ""),
                "room_display": str(t.get("room_display") or ""),
                "subject_display": str(t.get("subject_display") or ""),
                "url": str(t.get("url") or ""),
                "reason": why,
                " grab_delivery": tid in grab_today_tids,
            })
        elif is_waiting_status and days_w >= 2:
            stage = "day5_final_close" if days_w >= 5 else "day2_gentle_checkin"
            stage_label = f"Day {days_w} • Draft Final Close" if days_w >= 5 else f"Day {days_w} • Gentle Check-In"
            waiting_nudges.append({
                "ticket_id": tid,
                "site": str(t.get("site") or ""),
                "room_display": str(t.get("room_display") or ""),
                "subject_display": str(t.get("subject_display") or ""),
                "url": str(t.get("url") or ""),
                "days_waiting": days_w,
                "nudge_stage": stage,
                "nudge_label": stage_label,
            })

    waiting_nudges.sort(key=lambda x: -x["days_waiting"])
    focus_promises = by_site.get(focus_site.strip().lower(), []) if focus_site else []

    return {
        "open_promises": open_promises,
        "open_count": len(open_promises),
        "focus_site": focus_site,
        "focus_site_promises": focus_promises,
        "promises_by_site": by_site,
        "recent_done": recent_done[:10],
        "easy_close": easy_close[:15],
        "waiting_nudges": waiting_nudges[:15],
    }


def compute_move_vs_stay(
    active_card: dict[str, Any] | None,
    today_cards: list[dict[str, Any]],
    now_mins: int,
    routing_cfg: dict[str, Any],
) -> dict[str, Any]:
    """Quantitative Move-vs-Stay Site Transition Planner.
    Weighs remaining local non-batch rooms against drive time, external P0/Security urgency,
    and buffer before the next timed calendar/Teams meetup anchor.
    """
    if not active_card:
        return {
            "decision": "idle",
            "badge": "NO ACTIVE SITE",
            "headline": "No active building selected.",
            "remaining_prime": 0,
            "remaining_secondary": 0,
            "est_clear_mins": 0,
            "anchor_slack_mins": None,
            "next_site": "",
        }

    cur_name = str(active_card.get("site") or "")
    open_tix = [
        t for t in (active_card.get("tickets") or [])
        if not t.get("checked") and not t.get("room_done")
    ]
    rem_prime = [t for t in open_tix if t.get("prime_driver")]
    rem_non_batch_sec = [t for t in open_tix if not t.get("prime_driver") and not t.get("deprioritized")]
    est_clear = len(rem_prime) * 18 + min(3, len(rem_non_batch_sec)) * 10

    other_cards = [c for c in today_cards if str(c.get("site") or "").lower() != cur_name.lower()]
    next_card = other_cards[0] if other_cards else None
    next_site = str(next_card.get("site") or "") if next_card else ""
    next_drive = int(next_card.get("drive_from_prev_mins") or 12) if next_card else 0

    ext_emergency = next(
        (c for c in other_cards if int(c.get("security_count") or 0) > 0 or int(c.get("p0_count") or 0) > 0),
        None,
    )

    # Check earliest upcoming timed meetup at another stop
    upcoming_anchor_card = None
    for c in other_cards:
        em = c.get("earliest_meetup_mins")
        if em is not None and int(em) >= now_mins - 15:
            if upcoming_anchor_card is None or int(em) < int(upcoming_anchor_card["earliest_meetup_mins"]):
                upcoming_anchor_card = c

    anchor_slack: int | None = None
    anchor_desc = ""
    if upcoming_anchor_card is not None:
        anchor_m = int(upcoming_anchor_card["earliest_meetup_mins"])
        drive_est = int(upcoming_anchor_card.get("drive_from_prev_mins") or next_drive or 14)
        anchor_slack = anchor_m - (now_mins + est_clear + drive_est)
        anchor_desc = f"{upcoming_anchor_card['earliest_meetup_label']} meetup @ {upcoming_anchor_card['site']}"

    if rem_prime:
        return {
            "decision": "clear_prime_first",
            "badge": f"🎯 CLEAR {len(rem_prime)} PRIME ROOM(S)",
            "headline": f"{len(rem_prime)} Prime Driver room(s) still active at {cur_name} (~{len(rem_prime)*18}m).",
            "remaining_prime": len(rem_prime),
            "remaining_secondary": len(rem_non_batch_sec),
            "est_clear_mins": est_clear,
            "anchor_slack_mins": anchor_slack,
            "next_site": next_site,
        }

    if ext_emergency is not None:
        return {
            "decision": "roll_now",
            "badge": "🔴 ROLL NOW (P0 / SECURITY)",
            "headline": f"Prime work here is done and {ext_emergency['site']} has an active P0/Security driver (~{next_drive}m drive).",
            "remaining_prime": 0,
            "remaining_secondary": len(rem_non_batch_sec),
            "est_clear_mins": est_clear,
            "anchor_slack_mins": anchor_slack,
            "next_site": ext_emergency["site"],
        }

    if anchor_slack is not None and anchor_slack < 10:
        return {
            "decision": "roll_now",
            "badge": "🔴 ROLL NOW (MEETUP WINDOW)",
            "headline": f"Roll out now toward {upcoming_anchor_card['site']} to protect {anchor_desc} (buffer if staying: {anchor_slack}m).",
            "remaining_prime": 0,
            "remaining_secondary": len(rem_non_batch_sec),
            "est_clear_mins": est_clear,
            "anchor_slack_mins": anchor_slack,
            "next_site": upcoming_anchor_card["site"],
        }

    if not rem_non_batch_sec:
        nxt_msg = f"Head next to {next_site} (~{next_drive}m drive)." if next_site else "No further stops queued — ready for Desk Notes Sweep."
        return {
            "decision": "roll_now",
            "badge": "🟢 BUILDING CLEAR — ROLL NEXT",
            "headline": f"All active non-batch rooms at {cur_name} are cleared! {nxt_msg}",
            "remaining_prime": 0,
            "remaining_secondary": 0,
            "est_clear_mins": 0,
            "anchor_slack_mins": anchor_slack,
            "next_site": next_site,
        }

    if anchor_slack is not None and 10 <= anchor_slack < 22 and len(rem_non_batch_sec) >= 2:
        top_rm = rem_non_batch_sec[0]
        rm_tag = f"Rm {top_rm['room_display']}" if top_rm.get("room_display") else f"#{top_rm['id']}"
        return {
            "decision": "finish_one_then_roll",
            "badge": "🟡 FINISH 1 QUICK ROOM, THEN ROLL",
            "headline": f"Grab {rm_tag} (~10m), then depart to keep safe buffer for {anchor_desc}.",
            "remaining_prime": 0,
            "remaining_secondary": len(rem_non_batch_sec),
            "est_clear_mins": est_clear,
            "anchor_slack_mins": anchor_slack,
            "next_site": next_site,
        }

    slack_note = f" ({anchor_slack}m buffer before {anchor_desc})" if anchor_slack is not None else ""
    return {
        "decision": "stay_and_clear",
        "badge": f"🟢 STAY & CLEAR (~{est_clear}m)",
        "headline": f"Stay ~{est_clear}m to knock out {len(rem_non_batch_sec)} remaining room(s) at {cur_name} and save a return drive{slack_note}.",
        "remaining_prime": 0,
        "remaining_secondary": len(rem_non_batch_sec),
        "est_clear_mins": est_clear,
        "anchor_slack_mins": anchor_slack,
        "next_site": next_site,
    }


def resolve_temporal_phase(
    *,
    now_mins: int,
    workday_start_mins: int,
    workday_end_mins: int,
    on_site_geofence: bool,
    current_site: str,
    today_stop_count: int,
    pending_notes_count: int,
    easy_close_count: int,
    live_teams_location: dict[str, Any] | None = None,
    move_vs_stay: dict[str, Any] | None = None,
    completed_or_departed_count: int = 0,
    next_site: str = "",
    heading_site: str = "",
) -> dict[str, str]:
    """Resolve the zero-click Mobility & Temporal Copilot phase across:
    Morning Pre-Launch -> In-Transit Corridor -> On-Site Building Cockpit -> Between-Stops Move-vs-Stay -> Desk / EOD.
    """
    mvs_decision = str((move_vs_stay or {}).get("decision") or "")
    mvs_badge = str((move_vs_stay or {}).get("badge") or "")
    mvs_next = str((move_vs_stay or {}).get("next_site") or next_site or "")

    if on_site_geofence and current_site:
        if mvs_decision in ("roll_now", "finish_one_then_roll") and mvs_next:
            return {
                "phase": "between_stops_move_vs_stay",
                "label": f"🧭 MOVE-VS-STAY • {current_site} → {mvs_next}",
                "recommended_mode": "onsite",
                "summary": str((move_vs_stay or {}).get("headline") or f"{mvs_badge} — ready to transition toward {mvs_next}."),
            }
        return {
            "phase": "onsite_execution",
            "label": f"🏫 ON-SITE COCKPIT • {current_site}",
            "recommended_mode": "onsite",
            "summary": "Geofence active — room execution, site promise recall & Move-vs-Stay advisor engaged.",
        }
    if heading_site:
        return {
            "phase": "in_transit_corridor",
            "label": f"🚗 EN ROUTE • {heading_site}",
            "recommended_mode": "vehicle",
            "summary": f"Rolling to {heading_site} — tap 'I\\'m Here' on arrival, or check trunk gear & corridor drops along the way.",
        }
    if live_teams_location and live_teams_location.get("site"):
        lt_site = str(live_teams_location["site"])
        lt_kind = str(live_teams_location.get("mobility_kind") or "")
        if lt_kind == "arrived":
            if mvs_decision in ("roll_now", "finish_one_then_roll") and mvs_next:
                return {
                    "phase": "between_stops_move_vs_stay",
                    "label": f"🧭 MOVE-VS-STAY • {lt_site} → {mvs_next}",
                    "recommended_mode": "onsite",
                    "summary": str((move_vs_stay or {}).get("headline") or f"Transition check from {lt_site} toward {mvs_next}."),
                }
            return {
                "phase": "onsite_execution",
                "label": f"🏫 ON-SITE COCKPIT (TEAMS) • {lt_site}",
                "recommended_mode": "onsite",
                "summary": f"Auto-followed your Teams arrival @ {lt_site} — room execution & Move-vs-Stay engaged.",
            }
        if lt_kind == "en_route":
            return {
                "phase": "in_transit_corridor",
                "label": f"🚗 IN-TRANSIT CORRIDOR • {lt_site}",
                "recommended_mode": "vehicle",
                "summary": f"Auto-followed your Teams transit update toward {lt_site} — next stop & corridor radar ready.",
            }
    if now_mins >= workday_end_mins - 45:
        return {
            "phase": "eod_tomorrow_lock",
            "label": "🌅 END-OF-DAY & TOMORROW LOCK",
            "recommended_mode": "eod",
            "summary": "Wrap up unlogged room notes, sweep easy-closes, and lock tomorrow's Stop #1.",
        }
    if completed_or_departed_count > 0 and today_stop_count > 0:
        tgt = f" → {next_site}" if next_site else ""
        return {
            "phase": "between_stops_move_vs_stay",
            "label": f"🧭 BETWEEN-STOPS MOVE-VS-STAY{tgt}",
            "recommended_mode": "vehicle",
            "summary": str((move_vs_stay or {}).get("headline") or "Between stops — weighing drive time, corridor urgency & next meetup buffer."),
        }
    if now_mins < workday_start_mins - 15 and today_stop_count > 0:
        return {
            "phase": "morning_pre_launch",
            "label": "🚀 MORNING PRE-LAUNCH",
            "recommended_mode": "vehicle",
            "summary": "Verify start anchor, outward corridor stops & staged hub/SDS pickups before rolling out.",
        }
    if now_mins <= workday_start_mins + 75 and today_stop_count > 0:
        if now_mins >= workday_start_mins - 5:
            tgt = f" • {next_site}" if next_site else ""
            return {
                "phase": "in_transit_corridor",
                "label": f"🚗 IN-TRANSIT CORRIDOR{tgt}",
                "recommended_mode": "vehicle",
                "summary": "Morning rollout window — outward corridor radar, Stop #1 ETA & staged pickups ready.",
            }
        return {
            "phase": "morning_pre_launch",
            "label": "🚀 MORNING PRE-LAUNCH",
            "recommended_mode": "vehicle",
            "summary": "Verify start anchor, outward corridor stops & staged hub/SDS pickups before rolling out.",
        }
    if today_stop_count == 0 or (pending_notes_count >= 3 and not current_site):
        return {
            "phase": "desk_sweep",
            "label": "💻 DESK NOTES & COMMITMENTS SWEEP",
            "recommended_mode": "desk",
            "summary": f"{pending_notes_count} room note(s) & {easy_close_count} easy-close item(s) ready for fast desk sweep.",
        }
    return {
        "phase": "between_stops_move_vs_stay",
        "label": "🧭 BETWEEN-STOPS MOVE-VS-STAY",
        "recommended_mode": "vehicle",
        "summary": "Between stops — next target, timeline slack & staged deliveries active.",
    }


def build_moment_cockpit(
    *,
    temporal_copilot: dict[str, Any],
    active_card: dict[str, Any] | None,
    next_card: dict[str, Any] | None,
    today_cards: list[dict[str, Any]],
    on_site_geofence: bool,
    current_site: str,
    heading_site: str,
    move_vs_stay: dict[str, Any],
    commitments_view: dict[str, Any],
    staged_deliveries: list[dict[str, Any]],
    pending_notes_count: int,
    maps_url: str,
    phone_support: dict[str, Any] | None = None,
    weather_overlay: dict[str, Any] | None = None,
    enriched_meetings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build actionable, in-the-moment headline, 1-tap CTAs, and Right-Now checklist for the current movement state."""
    phase = str(temporal_copilot.get("phase") or "between_stops_move_vs_stay")
    target_card = active_card or next_card or (today_cards[0] if today_cards else None)
    target_site = str((target_card or {}).get("site") or current_site or heading_site or "")
    next_site = str((next_card or {}).get("site") or move_vs_stay.get("next_site") or "")
    if not next_site and len(today_cards) > 1 and target_site:
        other = next((c for c in today_cards if str(c.get("site") or "").lower() != target_site.lower()), None)
        next_site = str((other or {}).get("site") or "")

    right_now: list[dict[str, str]] = []
    if phase == "onsite_execution" and active_card:
        rem_prime = [t for t in (active_card.get("tickets") or []) if not t.get("checked") and not t.get("room_done") and t.get("prime_driver")]
        if rem_prime:
            top_t = rem_prime[0]
            rm = f"Rm {top_t['room_display']} • " if top_t.get("room_display") else ""
            right_now.append({"kind": "prime", "text": f"Top room: {rm}#{top_t['id']} {str(top_t.get('subject_display') or '')[:42]}"})
        site_proms = commitments_view.get("focus_site_promises") or []
        if site_proms:
            right_now.append({"kind": "promise", "text": f"Promise here: {str(site_proms[0].get('summary_display') or '')[:50]}"})
        gear = active_card.get("gear_list") or []
        if gear:
            right_now.append({"kind": "gear", "text": f"Grab from trunk: {', '.join(gear[:3])}"})
    else:
        grab_dels = [d for d in staged_deliveries if d.get("recommendation_code") == "pick_up_today" or d.get("status_pill") == "grab_today"]
        if grab_dels:
            right_now.append({"kind": "delivery", "text": f"Grab SDS drop -> {grab_dels[0].get('destination_site')}: {str(grab_dels[0].get('item_summary') or '')[:40]}"})
        if target_card and (target_card.get("gear_list") or []):
            right_now.append({"kind": "gear", "text": f"Pack for {target_site}: {', '.join((target_card.get('gear_list') or [])[:3])}"})
        if pending_notes_count:
            right_now.append({"kind": "notes", "text": f"{pending_notes_count} finished room(s) ready to draft in Desk"})

    easy_cnt = len(commitments_view.get("easy_close") or [])
    if easy_cnt and len(right_now) < 3:
        right_now.append({"kind": "easy_close", "text": f"{easy_cnt} easy-close ticket(s) waiting"})

    ps = phone_support or {}
    if ps.get("enabled") and ps.get("is_our_week"):
        if ps.get("today_status") == "me":
            right_now.append({"kind": "phone", "text": "📞 You have Phone Support today"})
        elif ps.get("today_status") == "up_in_air":
            right_now.append({"kind": "phone", "text": f"❓ Phone Support ({ps.get('today_key', 'Today')}) still up in the air"})

    wo = weather_overlay or {}
    r_timing = str(wo.get("rain_jacket_timing") or "")
    if r_timing in ("start_of_day", "later_on", "all_day"):
        short_w = "🧥 Rain jacket at start" if r_timing == "start_of_day" else ("🧥 Pack rain jacket (rain later)" if r_timing == "later_on" else "🧥 Rain jacket all day")
        right_now.append({"kind": "weather", "text": short_w})

    feat_mtg = next((m for m in (enriched_meetings or []) if m.get("is_mandatory")), None)
    if feat_mtg:
        right_now.append({"kind": "meeting", "text": f"{feat_mtg.get('theme_badge', '📅 MEETING')}: {feat_mtg.get('title', '')[:32]} ({feat_mtg.get('countdown') or feat_mtg.get('time')})"})

    ctas: list[dict[str, str]] = []
    if phase == "onsite_execution" and target_site:
        movement_pill = f"🏫 ON SITE • {target_site}"
        if next_site:
            ctas.append({"label": f"✓ Done Here -> {next_site}", "action": "site_done", "site": target_site, "style": "ok"})
            ctas.append({"label": f"🚗 Rolling to {next_site}", "action": "heading_to", "site": next_site, "style": "primary"})
        else:
            ctas.append({"label": f"✓ Finish {target_site}", "action": "site_done", "site": target_site, "style": "ok"})
        if pending_notes_count:
            ctas.append({"label": f"💻 Draft Notes ({pending_notes_count})", "action": "mode_desk", "site": "", "style": ""})
        else:
            ctas.append({"label": "Leave Site", "action": "clear_current", "site": "", "style": ""})
    elif phase == "in_transit_corridor":
        transit_tgt = heading_site or target_site
        movement_pill = f"🚗 EN ROUTE • {transit_tgt or 'Corridor'}"
        if transit_tgt:
            ctas.append({"label": f"📍 I'm at {transit_tgt}", "action": "set_current", "site": transit_tgt, "style": "ok"})
        site_map = str((target_card or {}).get("site_maps_url") or maps_url or "")
        if site_map:
            ctas.append({"label": "🗺️ Open Maps", "action": "open_url", "url": site_map, "style": "primary"})
        if transit_tgt:
            ctas.append({"label": "Open Rooms", "action": "open_onsite", "site": transit_tgt, "style": ""})
    elif phase == "between_stops_move_vs_stay":
        mvs_dec = str(move_vs_stay.get("decision") or "")
        movement_pill = f"🧭 MOVE OR STAY • {current_site or 'Corridor'}"
        if on_site_geofence and current_site:
            if mvs_dec == "roll_now" and next_site:
                ctas.append({"label": f"🚗 Roll Now -> {next_site}", "action": "heading_to", "site": next_site, "style": "ok"})
            elif next_site:
                ctas.append({"label": f"✓ Done -> {next_site}", "action": "site_done", "site": current_site, "style": "ok"})
            ctas.append({"label": "Stay & Open Rooms", "action": "open_onsite", "site": current_site, "style": ""})
        elif next_site or target_site:
            go_site = target_site or next_site
            ctas.append({"label": f"🚗 Heading to {go_site}", "action": "heading_to", "site": go_site, "style": "primary"})
            ctas.append({"label": f"📍 Arrived @ {go_site}", "action": "set_current", "site": go_site, "style": "ok"})
        if pending_notes_count:
            ctas.append({"label": f"💻 Desk Notes ({pending_notes_count})", "action": "mode_desk", "site": "", "style": ""})
    elif phase == "desk_sweep":
        movement_pill = f"💻 AT DESK • {pending_notes_count} Notes"
        ctas.append({"label": "✨ Draft All Pending Notes", "action": "draft_all_pending", "site": "", "style": "ok"})
        if target_site:
            ctas.append({"label": f"🚗 Roll to {target_site}", "action": "heading_to", "site": target_site, "style": "primary"})
    elif phase == "eod_tomorrow_lock":
        movement_pill = "🌅 WRAP UP & TOMORROW"
        if pending_notes_count:
            ctas.append({"label": f"📝 Finish {pending_notes_count} Notes First", "action": "mode_desk", "site": "", "style": "warn"})
        ctas.append({"label": "🌅 Lock Tomorrow Plan", "action": "mode_eod", "site": "", "style": "primary"})
    else:
        movement_pill = f"🚀 PRE-LAUNCH • {target_site or 'Planning Space'}"
        if target_site:
            ctas.append({"label": f"🚗 Roll Out -> {target_site}", "action": "heading_to", "site": target_site, "style": "primary"})
            ctas.append({"label": f"📍 Already @ {target_site}", "action": "set_current", "site": target_site, "style": "ok"})
        if maps_url:
            ctas.append({"label": "🗺️ Full Route Maps", "action": "open_url", "url": maps_url, "style": ""})

    return {
        "phase": phase,
        "movement_pill": movement_pill,
        "target_site": target_site,
        "next_site": next_site,
        "headline": str(temporal_copilot.get("label") or "Field Copilot Active"),
        "subtext": str(temporal_copilot.get("summary") or ""),
        "ctas": ctas[:4],
        "right_now": right_now[:5],
    }
