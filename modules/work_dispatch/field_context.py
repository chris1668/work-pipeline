"""Field Context Intelligence Engine for Work Dispatch (`HOT-20261215-009`):
1. Team Phone Support Weekly Zone Rotation & Daily Coverage Tracker (survives 7 PM wipe)
2. Historical Start-Location Pattern Learning (`start_history.json`)
3. Time-of-Day Traffic + Observed Drive-Time Calibration (`travel_calibration.json`, `route_cache.json`)
4. Dynamic 4-Season Overlay & Open-Meteo Rain-Jacket / Layer Weather Advisor (`weather_cache.json`)
5. Mandatory / Seasonal Meeting Enrichment (All-Hands, Winter Potluck, Travel-from-Start Buffer)

100% generic public engine module — zero org, campus, staff, domain, or personal strings.
All runtime ledgers live inside the profile's gitignored `work_dispatch/` directory.
"""
from __future__ import annotations

import datetime
import json
import math
import pathlib
import re
import urllib.parse
import urllib.request
from typing import Any

from modules.work_dispatch import engine as eng

WEEKDAYS: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri")
_WEEKDAY_FULL_TO_SHORT: dict[str, str] = {
    "monday": "Mon", "mon": "Mon",
    "tuesday": "Tue", "tue": "Tue", "tues": "Tue",
    "wednesday": "Wed", "wed": "Wed", "weds": "Wed",
    "thursday": "Thu", "thu": "Thu", "thur": "Thu", "thurs": "Thu",
    "friday": "Fri", "fri": "Fri",
}

PHONE_DUTY_KEYWORD_RE = re.compile(
    r"\b(?:phone\s*(?:support|duty|coverage|line|queue|shift|rotation|week)|on\s+phones?|cover(?:ing)?\s+phones?|take\s+(?:the\s+)?phones?|phones?\s+(?:this\s+week|today|tomorrow|monday|tuesday|wednesday|thursday|friday))\b",
    re.I,
)
PHONE_OUR_WEEK_RE = re.compile(
    r"\b(?:our\s+(?:team|zone|week)\s+(?:has|is\s+on|takes?|got)\s+phones?|we\s+(?:have|got|'re\s+on|are\s+on)\s+phones?(?:\s+this\s+week)?)\b",
    re.I,
)
PHONE_UP_IN_AIR_RE = re.compile(
    r"\b(?:up\s+in\s+the\s+air|unassigned|open|tbd|nobody|no\s+one|still\s+need(?:s)?\s+(?:someone|coverage)|who\s+(?:wants|is\s+taking|has)\s+phones?|not\s+decided)\b",
    re.I,
)
PHONE_VOLUNTEERED_RE = re.compile(
    r"\b(?:volunteered|voluntold|assigned\s+to|drafted|covering\s+for|stepping\s+in)\b",
    re.I,
)
PHONE_SELF_TAKE_RE = re.compile(
    r"\b(?:i(?:'ll|\s+will|\s+can|'m|\s+am)?\s*(?:take|cover|grab|handle|sign(?:ed)?\s+up\s+for|do|on)\s+(?:the\s+)?phones?|put\s+me\s+down\s+for\s+phones?|i\s+signed\s+up\s+(?:for\s+)?(?:monday|tuesday|wednesday|thursday|friday|today|tomorrow)?\s*phones?)\b",
    re.I,
)
PHONE_NAMED_ASSIGN_RE = re.compile(
    r"\b(?P<who>[A-Z][a-z]{2,18})\s+(?:is\s+(?:on|taking|covering)|took|got\s+volunteered\s+for|volunteered\s+for|signed\s+up\s+for|has|will\s+(?:take|cover))\s+(?:the\s+)?phones?\b"
    r"|\b(?P<who2>[A-Z][a-z]{2,18})\s+for\s+phones?\b",
)

MANDATORY_MEETING_RE = re.compile(
    r"\b(?:wow|all[\s\-]*hands|mandatory|dept\.?\s*meeting|department\s+meeting|staff\s+meeting|"
    r"district\s+meeting|town\s+hall|in[\s\-]*service|summit|quarterly\s+sync|team\s+retreat)\b",
    re.I,
)
POTLUCK_MEETING_RE = re.compile(
    r"\b(?:potluck|pot[\s\-]*luck|luncheon|holiday\s+(?:party|breakfast|lunch|gathering)|"
    r"winter\s+(?:party|celebration|breakfast|lunch|social)|chili\s+cook|cookie\s+exchange|bbq|picnic)\b",
    re.I,
)


def _atomic_write_json(path: pathlib.Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _load_json(path: pathlib.Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        return raw if type(raw) is type(default) else default
    except Exception:
        return default


def _monday_iso(ref_date: datetime.date) -> str:
    return (ref_date - datetime.timedelta(days=ref_date.weekday())).isoformat()


def _day_key_from_date(d: datetime.date) -> str:
    idx = d.weekday()
    return WEEKDAYS[idx] if 0 <= idx < 5 else "Mon"


# ---------------------------------------------------------------------------
# 1. Phone Support Weekly Zone Rotation & Daily Coverage Tracker
# ---------------------------------------------------------------------------

def phone_schedule_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "phone_support_schedule.json"


def _default_phone_schedule(zone_cfg: dict[str, Any], ref_date: datetime.date) -> dict[str, Any]:
    ps_cfg = zone_cfg.get("phone_support") or {}
    my_team = str(ps_cfg.get("my_team") or zone_cfg.get("zone_name") or "Primary Zone").strip()
    zones = [str(z).strip() for z in (ps_cfg.get("team_zones") or []) if str(z).strip()]
    if my_team and my_team not in zones:
        zones.insert(0, my_team)
    active_zone = my_team
    anchor = str(ps_cfg.get("rotation_anchor_monday") or "").strip()
    if anchor and zones:
        try:
            a_date = datetime.date.fromisoformat(anchor)
            cur_mon = ref_date - datetime.timedelta(days=ref_date.weekday())
            weeks_diff = (cur_mon - a_date).days // 7
            active_zone = zones[weeks_diff % len(zones)]
        except ValueError:
            pass
    days = {
        d: {"assignee": "", "status": "up_in_air", "source": "default", "note": "", "updated_at": ""}
        for d in WEEKDAYS
    }
    return {
        "schema_version": 1,
        "week_start": _monday_iso(ref_date),
        "active_zone": active_zone,
        "my_team": my_team,
        "days": days,
        "history": [],
    }


def load_phone_support(
    profile_dir: pathlib.Path,
    zone_cfg: dict[str, Any],
    now_dt: datetime.datetime | None = None,
) -> dict[str, Any]:
    ref_dt = now_dt or datetime.datetime.now()
    cur_mon = _monday_iso(ref_dt.date())
    raw = _load_json(phone_schedule_path(profile_dir), {})
    if not raw or str(raw.get("week_start") or "") != cur_mon:
        fresh = _default_phone_schedule(zone_cfg, ref_dt.date())
        if isinstance(raw, dict) and raw.get("history"):
            fresh["history"] = list(raw["history"])[-20:]
        if raw and str(raw.get("week_start") or "") != cur_mon and raw.get("active_zone"):
            fresh["history"].append({
                "week_start": raw.get("week_start"),
                "active_zone": raw.get("active_zone"),
                "days_summary": {
                    k: (v.get("assignee") or v.get("status") or "up_in_air")
                    for k, v in (raw.get("days") or {}).items()
                    if isinstance(v, dict)
                },
            })
            fresh["history"] = fresh["history"][-20:]
        return fresh
    days = raw.setdefault("days", {})
    for d in WEEKDAYS:
        if d not in days or not isinstance(days[d], dict):
            days[d] = {"assignee": "", "status": "up_in_air", "source": "default", "note": "", "updated_at": ""}
    return raw


def save_phone_support(profile_dir: pathlib.Path, data: dict[str, Any]) -> pathlib.Path:
    p = phone_schedule_path(profile_dir)
    _atomic_write_json(p, data)
    eng.notify_state_changed()
    return p


def _match_team_zone(text: str, zones: list[str]) -> str:
    low = text.lower()
    for z in zones:
        zl = z.lower().strip()
        if not zl:
            continue
        if re.search(rf"\b{re.escape(zl)}\b", low):
            return z
        parts = [p.strip() for p in re.split(r"[/,&]+", zl) if len(p.strip()) >= 3]
        for p in parts:
            if re.search(rf"\b{re.escape(p)}\b", low):
                return z
    return ""


def _resolve_phone_target_days(text: str, ref_dt: datetime.datetime) -> list[str]:
    low = text.lower()
    found: list[str] = []
    for full, short in _WEEKDAY_FULL_TO_SHORT.items():
        if re.search(rf"\b{full}\b", low) and short not in found:
            found.append(short)
    if found:
        return found
    if re.search(r"\btomorrow\b", low):
        nxt = ref_dt.date() + datetime.timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt += datetime.timedelta(days=1)
        return [_day_key_from_date(nxt)]
    if re.search(r"\btoday\b", low) and ref_dt.weekday() < 5:
        return [_day_key_from_date(ref_dt.date())]
    return []


def extract_phone_support_signals(
    profile_dir: pathlib.Path,
    msg_entries: list[dict[str, str]],
    zone_cfg: dict[str, Any],
    is_self_fn,
    now_dt: datetime.datetime | None = None,
) -> dict[str, Any] | None:
    """Inspect Teams messages for weekly phone-support zone ownership and daily volunteer/assignment updates."""
    ps_cfg = zone_cfg.get("phone_support") or {}
    if ps_cfg.get("enabled") is False:
        return None
    ref_dt = now_dt or datetime.datetime.now()
    sched = load_phone_support(profile_dir, zone_cfg, now_dt=ref_dt)
    my_team = str(ps_cfg.get("my_team") or zone_cfg.get("zone_name") or sched.get("my_team") or "Primary Zone").strip()
    zones = [str(z).strip() for z in (ps_cfg.get("team_zones") or []) if str(z).strip()]
    if my_team and my_team not in zones:
        zones.insert(0, my_team)

    changed = False
    now_iso = ref_dt.isoformat(timespec="seconds")

    for entry in msg_entries:
        txt = str(entry.get("text") or "").strip()
        author = str(entry.get("author") or "").strip()
        if not txt or not PHONE_DUTY_KEYWORD_RE.search(txt):
            continue

        # 1. Weekly team ownership detection
        if PHONE_OUR_WEEK_RE.search(txt):
            if sched.get("active_zone") != my_team and sched.get("week_source") != "manual":
                sched["active_zone"] = my_team
                sched["week_source"] = "teams"
                changed = True
        else:
            z_hit = _match_team_zone(txt, zones)
            if z_hit and re.search(r"\b(?:this\s+week|week|rotation|has\s+phones|on\s+phones|takes?\s+phones)\b", txt, re.I):
                if sched.get("active_zone") != z_hit and sched.get("week_source") != "manual":
                    sched["active_zone"] = z_hit
                    sched["week_source"] = "teams"
                    changed = True

        # 2. Daily coverage assignment / signup / up-in-the-air detection (clause-by-clause!)
        self_post = bool(is_self_fn(author, zone_cfg)) if author else False
        clauses = [c.strip() for c in re.split(r"[.;,\n]|\b(?:and|but|then|while)\b", txt, flags=re.I) if c.strip()]
        if not clauses:
            clauses = [txt]
        for clause in clauses:
            target_days = _resolve_phone_target_days(clause, ref_dt)
            if not target_days:
                continue
            new_status = ""
            new_assignee = ""
            if PHONE_UP_IN_AIR_RE.search(clause):
                new_status = "up_in_air"
                new_assignee = ""
            elif self_post and PHONE_SELF_TAKE_RE.search(clause):
                new_status = "me"
                new_assignee = "Me"
            else:
                m_named = PHONE_NAMED_ASSIGN_RE.search(clause)
                who = ""
                if m_named:
                    who = (m_named.group("who") or m_named.group("who2") or "").strip()
                if who and who.lower() not in {"team", "zone", "today", "tomorrow", "monday", "tuesday", "wednesday", "thursday", "friday", "anyone", "someone", "everyone"}:
                    if is_self_fn(who, zone_cfg):
                        new_status = "me"
                        new_assignee = "Me"
                    else:
                        new_status = "volunteered" if PHONE_VOLUNTEERED_RE.search(clause) else "teammate"
                        new_assignee = who
                elif author and not self_post and PHONE_SELF_TAKE_RE.search(clause):
                    new_status = "volunteered" if PHONE_VOLUNTEERED_RE.search(clause) else "teammate"
                    new_assignee = author.split()[0]

            if new_status:
                for dk in target_days:
                    cur_slot = sched["days"].get(dk) or {}
                    if cur_slot.get("source") == "manual":
                        continue  # Respect explicit manual UI selection over chat scrape
                    if cur_slot.get("status") != new_status or cur_slot.get("assignee") != new_assignee:
                        sched["days"][dk] = {
                            "assignee": new_assignee,
                            "status": new_status,
                            "source": "teams",
                            "note": clause[:140],
                            "updated_at": now_iso,
                        }
                        changed = True

    if changed:
        save_phone_support(profile_dir, sched)
    return sched if changed else None


def manage_phone_support(
    profile_dir: pathlib.Path,
    payload: dict[str, Any],
    now_dt: datetime.datetime | None = None,
) -> dict[str, Any]:
    ref_dt = now_dt or datetime.datetime.now()
    zone_cfg = eng.load_zone_config(profile_dir)
    sched = load_phone_support(profile_dir, zone_cfg, now_dt=ref_dt)
    action = str(payload.get("action") or "").strip().lower()
    now_iso = ref_dt.isoformat(timespec="seconds")

    if action == "set_week":
        zone = str(payload.get("active_zone") or payload.get("zone") or "").strip()
        if not zone:
            return {"ok": False, "error": "active_zone is required."}
        sched["active_zone"] = zone[:60]
        sched["week_source"] = "manual"
        save_phone_support(profile_dir, sched)
        return {"ok": True, "action": action, "active_zone": sched["active_zone"]}

    if action in ("set_day", "clear_day"):
        raw_day = str(payload.get("day") or _day_key_from_date(ref_dt.date())).strip()
        day_key = _WEEKDAY_FULL_TO_SHORT.get(raw_day.lower(), raw_day[:3].title())
        if day_key not in WEEKDAYS:
            return {"ok": False, "error": f"Invalid weekday: {raw_day}"}
        if action == "clear_day":
            sched["days"][day_key] = {"assignee": "", "status": "up_in_air", "source": "manual", "note": "", "updated_at": now_iso}
        else:
            status = str(payload.get("status") or "me").strip().lower()
            assignee = str(payload.get("assignee") or "").strip()[:40]
            if status not in ("me", "teammate", "volunteered", "up_in_air"):
                status = "teammate" if assignee else "me"
            if status == "me" and not assignee:
                assignee = "Me"
            elif status == "up_in_air":
                assignee = ""
            sched["days"][day_key] = {
                "assignee": assignee,
                "status": status,
                "source": "manual",
                "note": str(payload.get("note") or "").strip()[:140],
                "updated_at": now_iso,
            }
        save_phone_support(profile_dir, sched)
        return {"ok": True, "action": action, "day": day_key, "slot": sched["days"][day_key]}

    if action == "reset_week":
        fresh = _default_phone_schedule(zone_cfg, ref_dt.date())
        save_phone_support(profile_dir, fresh)
        return {"ok": True, "action": action}

    return {"ok": False, "error": f"Unknown phone support action: {action}"}


def build_phone_support_view(
    profile_dir: pathlib.Path,
    zone_cfg: dict[str, Any],
    now_dt: datetime.datetime | None = None,
) -> dict[str, Any]:
    ps_cfg = zone_cfg.get("phone_support") or {}
    ref_dt = now_dt or datetime.datetime.now()
    if ps_cfg.get("enabled") is False:
        return {"enabled": False}
    sched = load_phone_support(profile_dir, zone_cfg, now_dt=ref_dt)
    my_team = str(ps_cfg.get("my_team") or zone_cfg.get("zone_name") or sched.get("my_team") or "Primary Zone").strip()
    zones = [str(z).strip() for z in (ps_cfg.get("team_zones") or []) if str(z).strip()]
    if my_team and my_team not in zones:
        zones.insert(0, my_team)
    active_zone = str(sched.get("active_zone") or my_team).strip()
    is_our_week = active_zone.lower() == my_team.lower() or my_team.lower() in active_zone.lower()
    today_key = _day_key_from_date(ref_dt.date()) if ref_dt.weekday() < 5 else "Mon"

    days_list: list[dict[str, Any]] = []
    unresolved_days: list[str] = []
    for dk in WEEKDAYS:
        slot = (sched.get("days") or {}).get(dk) or {}
        st_val = str(slot.get("status") or "up_in_air")
        who = str(slot.get("assignee") or "")
        if st_val == "up_in_air":
            unresolved_days.append(dk)
        days_list.append({
            "day": dk,
            "is_today": dk == today_key and ref_dt.weekday() < 5,
            "status": st_val,
            "assignee": who,
            "source": str(slot.get("source") or "default"),
            "note": str(slot.get("note") or ""),
        })

    today_slot = next((d for d in days_list if d["day"] == today_key), days_list[0])
    return {
        "enabled": True,
        "week_start": sched.get("week_start") or _monday_iso(ref_dt.date()),
        "active_zone": active_zone,
        "my_team": my_team,
        "is_our_week": is_our_week,
        "team_zones": zones,
        "today_key": today_key,
        "today_status": today_slot["status"],
        "today_assignee": today_slot["assignee"],
        "unresolved_days": unresolved_days,
        "days": days_list,
    }


# ---------------------------------------------------------------------------
# 2. Historical Start-Location Pattern Learning (`start_history.json`)
# ---------------------------------------------------------------------------

def start_history_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "start_history.json"


def record_start_arrival(
    profile_dir: pathlib.Path,
    site: str,
    arrived_iso: str,
    *,
    planned_site: str = "",
    meeting_sites: list[str] | None = None,
    now_dt: datetime.datetime | None = None,
) -> None:
    if not site:
        return
    ref_dt = now_dt or datetime.datetime.now()
    date_iso = str(arrived_iso or "")[:10] or ref_dt.date().isoformat()
    try:
        wd = datetime.date.fromisoformat(date_iso).weekday()
    except ValueError:
        wd = ref_dt.weekday()

    hist = _load_json(start_history_path(profile_dir), {"schema_version": 1, "days": []})
    rows = [r for r in (hist.get("days") or []) if isinstance(r, dict)]
    if any(str(r.get("date") or "") == date_iso for r in rows):
        return  # Keep the actual first start of each workday
    rows.append({
        "date": date_iso,
        "weekday": wd,
        "first_site": site,
        "arrived_at": arrived_iso,
        "planned_site": planned_site,
        "matched_plan": bool(planned_site and planned_site.lower() == site.lower()),
        "meeting_sites": [str(m) for m in (meeting_sites or []) if m][:4],
    })
    hist["days"] = rows[-90:]
    _atomic_write_json(start_history_path(profile_dir), hist)


def compute_start_pattern_profile(
    profile_dir: pathlib.Path | None,
    zone_cfg: dict[str, Any],
    now_dt: datetime.datetime,
    active_meeting_sites: list[str] | None = None,
) -> dict[str, Any]:
    if profile_dir is None:
        return {"total_days": 0, "site_scores": {}, "plan_accuracy_pct": None}
    hist = _load_json(start_history_path(profile_dir), {"schema_version": 1, "days": []})
    rows = [r for r in (hist.get("days") or []) if isinstance(r, dict) and r.get("first_site")]
    if not rows:
        return {"total_days": 0, "site_scores": {}, "plan_accuracy_pct": None}

    today_wd = now_dt.weekday()
    mtg_lows = {str(m).strip().lower() for m in (active_meeting_sites or []) if str(m).strip()}
    valid_sites = {s.lower(): s for s in (zone_cfg.get("sites") or {})}

    site_stats: dict[str, dict[str, Any]] = {}
    matched_cnt = 0
    planned_cnt = 0
    for r in rows[-45:]:
        fs = str(r.get("first_site") or "").strip()
        f_low = fs.lower()
        if f_low not in valid_sites:
            continue
        if r.get("planned_site"):
            planned_cnt += 1
            if r.get("matched_plan"):
                matched_cnt += 1
        ent = site_stats.setdefault(f_low, {
            "site": valid_sites[f_low],
            "total_hits": 0,
            "weekday_hits": 0,
            "pre_meeting_hits": 0,
        })
        ent["total_hits"] += 1
        if r.get("weekday") == today_wd:
            ent["weekday_hits"] += 1
        prev_mtgs = {str(m).strip().lower() for m in (r.get("meeting_sites") or [])}
        if mtg_lows and (mtg_lows & prev_mtgs):
            ent["pre_meeting_hits"] += 1

    total_days = len(rows[-45:])
    site_scores: dict[str, dict[str, Any]] = {}
    for f_low, st_row in site_stats.items():
        wd_hits = int(st_row["weekday_hits"])
        tot_hits = int(st_row["total_hits"])
        mtg_hits = int(st_row["pre_meeting_hits"])
        bonus = min(22, tot_hits * 3 + wd_hits * 6 + mtg_hits * 5)
        reason_parts: list[str] = []
        if wd_hits >= 2:
            wd_name = now_dt.strftime("%A")
            reason_parts.append(f"started here {wd_hits} {wd_name}s")
        elif tot_hits >= 2:
            reason_parts.append(f"started here {tot_hits}/{total_days} mornings")
        if mtg_hits >= 1:
            reason_parts.append("your usual pre-meeting start")
        site_scores[f_low] = {
            **st_row,
            "bonus": bonus,
            "reason": ", ".join(reason_parts) if reason_parts else f"recent start ({tot_hits}x)",
        }

    acc_pct = int(round((matched_cnt / planned_cnt) * 100)) if planned_cnt > 0 else None
    top_row = max(site_scores.values(), key=lambda x: (x["bonus"], x["total_hits"])) if site_scores else None
    return {
        "total_days": total_days,
        "plan_accuracy_pct": acc_pct,
        "top_pattern_site": top_row["site"] if top_row else "",
        "top_pattern_reason": top_row["reason"] if top_row else "",
        "site_scores": site_scores,
    }


# ---------------------------------------------------------------------------
# 3. Traffic Analysis & Observed Travel-Time Calibration
# ---------------------------------------------------------------------------

def travel_calibration_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "travel_calibration.json"


def route_cache_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "route_cache.json"


def _leg_key(site_a: str, site_b: str) -> str:
    return f"{site_a.strip().lower()}->{site_b.strip().lower()}"


def record_travel_leg(
    profile_dir: pathlib.Path,
    from_site: str,
    to_site: str,
    depart_iso: str,
    arrive_iso: str,
) -> None:
    if not from_site or not to_site or from_site.lower() == to_site.lower():
        return
    try:
        dt_dep = datetime.datetime.fromisoformat(depart_iso)
        dt_arr = datetime.datetime.fromisoformat(arrive_iso)
    except Exception:
        return
    mins = (dt_arr - dt_dep).total_seconds() / 60.0
    if mins < 2.0 or mins > 65.0:
        return
    cal = _load_json(travel_calibration_path(profile_dir), {"schema_version": 1, "legs": {}})
    legs = cal.setdefault("legs", {})
    key = _leg_key(from_site, to_site)
    prev = legs.get(key) or {}
    cnt = int(prev.get("samples") or 0)
    prev_avg = float(prev.get("avg_mins") or mins)
    new_avg = round((prev_avg * 0.65) + (mins * 0.35), 1) if cnt > 0 else round(mins, 1)
    legs[key] = {
        "from": from_site,
        "to": to_site,
        "avg_mins": new_avg,
        "last_mins": round(mins, 1),
        "samples": cnt + 1,
        "updated_at": arrive_iso,
    }
    _atomic_write_json(travel_calibration_path(profile_dir), cal)


def get_traffic_multiplier(depart_mins: int | None, zone_cfg: dict[str, Any]) -> tuple[float, str, str]:
    if depart_mins is None:
        return 1.0, "light", "Clear road estimate"
    rc = zone_cfg.get("routing") or {}
    windows = rc.get("traffic_windows") or [
        {"start": "07:15", "end": "08:35", "factor": 1.24, "level": "moderate", "label": "Morning school & commuter peak"},
        {"start": "14:35", "end": "16:15", "factor": 1.28, "level": "moderate", "label": "School dismissal & afternoon traffic"},
    ]
    for w in windows:
        s_txt = str(w.get("start") or "")
        e_txt = str(w.get("end") or "")
        sm = _hm_to_mins(s_txt)
        em = _hm_to_mins(e_txt)
        if sm is not None and em is not None and sm <= depart_mins <= em:
            fac = max(1.0, float(w.get("factor") or 1.2))
            lvl = str(w.get("level") or ("heavy" if fac >= 1.35 else "moderate"))
            lbl = str(w.get("label") or "Peak traffic window")
            return fac, lvl, lbl
    return 1.0, "light", "Clear off-peak roads"


def _hm_to_mins(hm: str) -> int | None:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", hm or "")
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_mi = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_mi * math.asin(min(1.0, math.sqrt(a)))


def _fetch_osrm_leg(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    timeout_sec: float = 2.5,
) -> tuple[float, float] | None:
    url = (
        f"https://router.project-osrm.org/route/v1/driving/"
        f"{lon1:.6f},{lat1:.6f};{lon2:.6f},{lat2:.6f}?overview=false"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "WorkPipeline-Dispatch/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        routes = data.get("routes") or []
        if routes:
            dur_mins = max(2.0, float(routes[0]["duration"]) / 60.0)
            dist_mi = round(float(routes[0]["distance"]) / 1609.344, 1)
            return round(dur_mins, 1), dist_mi
    except Exception:
        return None
    return None


def estimate_leg_travel(
    profile_dir: pathlib.Path | None,
    origin_site: str,
    dest_site: str,
    depart_mins: int | None,
    zone_cfg: dict[str, Any],
    *,
    routing_cfg: dict[str, Any] | None = None,
    origin_coords: tuple[float, float] | None = None,
    allow_network: bool = False,
) -> dict[str, Any]:
    if not dest_site or (origin_site and origin_site.lower() == dest_site.lower()):
        return {
            "mins": 0,
            "base_mins": 0,
            "traffic_delay_mins": 0,
            "traffic_level": "light",
            "traffic_note": "On site",
            "distance_mi": 0.0,
            "source": "on_site",
        }

    rc = routing_cfg or (zone_cfg.get("routing") or {})
    sites = zone_cfg.get("sites") or {}
    d_meta = sites.get(dest_site) or {}
    d_coords = (float(d_meta["lat"]), float(d_meta["lon"])) if d_meta.get("lat") is not None and d_meta.get("lon") is not None else None

    o_coords = origin_coords
    if o_coords is None and origin_site:
        o_meta = sites.get(origin_site) or {}
        if o_meta.get("lat") is not None and o_meta.get("lon") is not None:
            o_coords = (float(o_meta["lat"]), float(o_meta["lon"]))

    fac, t_level, t_note = get_traffic_multiplier(depart_mins, zone_cfg)
    buf = int(rc.get("parking_buffer_mins", 4))

    # 1. Check observed geofence calibration first when site-to-site
    if profile_dir is not None and origin_site:
        cal = _load_json(travel_calibration_path(profile_dir), {"legs": {}})
        cal_entry = (cal.get("legs") or {}).get(_leg_key(origin_site, dest_site))
        if isinstance(cal_entry, dict) and cal_entry.get("avg_mins"):
            base_obs = float(cal_entry["avg_mins"])
            adj = int(round(base_obs * (1.0 + max(0.0, (fac - 1.0) * 0.5))))
            dist_mi = round(_haversine_miles(o_coords[0], o_coords[1], d_coords[0], d_coords[1]), 1) if (o_coords and d_coords) else None
            return {
                "mins": max(3, adj),
                "base_mins": int(round(base_obs)),
                "traffic_delay_mins": max(0, adj - int(round(base_obs))),
                "traffic_level": t_level,
                "traffic_note": f"{t_note} (calibrated from {cal_entry.get('samples', 1)} drive(s))",
                "distance_mi": dist_mi,
                "source": "calibrated",
            }

    # 2. Check cached OSRM road duration/distance
    if o_coords and d_coords:
        cache_key = f"{o_coords[0]:.4f},{o_coords[1]:.4f}->{d_coords[0]:.4f},{d_coords[1]:.4f}"
        rcache = _load_json(route_cache_path(profile_dir), {"legs": {}}) if profile_dir is not None else {"legs": {}}
        cached = (rcache.get("legs") or {}).get(cache_key)
        if not cached and allow_network:
            osrm = _fetch_osrm_leg(o_coords[0], o_coords[1], d_coords[0], d_coords[1])
            if osrm and profile_dir is not None:
                cached = {"base_mins": osrm[0], "distance_mi": osrm[1]}
                rcache.setdefault("legs", {})[cache_key] = cached
                _atomic_write_json(route_cache_path(profile_dir), rcache)
        if isinstance(cached, dict) and cached.get("base_mins"):
            base_m = float(cached["base_mins"]) + max(0, buf - 1)
            total_m = max(4, int(round(base_m * fac)))
            base_int = max(4, int(round(base_m)))
            return {
                "mins": total_m,
                "base_mins": base_int,
                "traffic_delay_mins": max(0, total_m - base_int),
                "traffic_level": t_level,
                "traffic_note": t_note,
                "distance_mi": cached.get("distance_mi"),
                "source": "osrm_traffic",
            }

        # 3. Haversine road-factor model + traffic multiplier
        straight_mi = _haversine_miles(o_coords[0], o_coords[1], d_coords[0], d_coords[1])
        road_mi = straight_mi * float(rc.get("road_factor", 1.28))
        speed = max(10.0, float(rc.get("avg_speed_mph", 26.0)))
        drive_only = (road_mi / speed) * 60.0
        base_int = max(5, int(round(drive_only + buf)))
        total_m = max(5, int(round(drive_only * fac + buf)))
        return {
            "mins": total_m,
            "base_mins": base_int,
            "traffic_delay_mins": max(0, total_m - base_int),
            "traffic_level": t_level,
            "traffic_note": t_note,
            "distance_mi": round(straight_mi, 1),
            "source": "road_model",
        }

    base_def = 10
    total_def = int(round(base_def * fac))
    return {
        "mins": total_def,
        "base_mins": base_def,
        "traffic_delay_mins": max(0, total_def - base_def),
        "traffic_level": t_level,
        "traffic_note": t_note,
        "distance_mi": None,
        "source": "default_estimate",
    }


def compute_start_travel_brief(
    profile_dir: pathlib.Path | None,
    start_site: str,
    target_arrival_mins: int,
    zone_cfg: dict[str, Any],
    local_ov: dict[str, Any],
    *,
    allow_network: bool = False,
) -> dict[str, Any]:
    if not start_site:
        return {}
    home_c = local_ov.get("home_coords")
    origin_coords: tuple[float, float] | None = None
    if isinstance(home_c, dict) and home_c.get("lat") is not None and home_c.get("lon") is not None:
        try:
            origin_coords = (float(home_c["lat"]), float(home_c["lon"]))
        except (TypeError, ValueError):
            origin_coords = None

    est_depart = max(5 * 60, int(target_arrival_mins) - 20)
    if origin_coords is not None:
        leg = estimate_leg_travel(
            profile_dir,
            "",
            start_site,
            est_depart,
            zone_cfg,
            origin_coords=origin_coords,
            allow_network=allow_network,
        )
    else:
        mb_cfg = zone_cfg.get("morning_brief") or {}
        site_comm_map = local_ov.get("site_commute_minutes") or {}
        base_commute = int(site_comm_map.get(start_site) or local_ov.get("commute_minutes") or mb_cfg.get("default_commute_minutes") or 15)
        fac, t_level, t_note = get_traffic_multiplier(est_depart, zone_cfg)
        total_m = max(5, int(round(base_commute * fac)))
        leg = {
            "mins": total_m,
            "base_mins": base_commute,
            "traffic_delay_mins": max(0, total_m - base_commute),
            "traffic_level": t_level,
            "traffic_note": t_note,
            "distance_mi": None,
            "source": "commute_baseline",
        }

    leave_mins = max(5 * 60, int(target_arrival_mins) - int(leg["mins"]))
    leave_lbl = _fmt_12h(leave_mins)
    arr_lbl = _fmt_12h(target_arrival_mins)
    delay_part = f" (+{leg['traffic_delay_mins']}m traffic)" if leg["traffic_delay_mins"] > 0 else ""
    dist_part = f" ({leg['distance_mi']} mi)" if leg.get("distance_mi") is not None else ""
    return {
        "site": start_site,
        **leg,
        "target_arrival_mins": int(target_arrival_mins),
        "target_arrival_label": arr_lbl,
        "leave_by_mins": leave_mins,
        "leave_by_label": leave_lbl,
        "summary_text": f"~{leg['mins']}m drive to {start_site}{dist_part}{delay_part} • Leave by {leave_lbl} for {arr_lbl} start",
    }


def _fmt_12h(total_mins: int) -> str:
    m = max(0, int(total_mins)) % (24 * 60)
    hh24 = m // 60
    mm = m % 60
    ampm = "AM" if hh24 < 12 else "PM"
    hh12 = hh24 % 12 or 12
    return f"{hh12}:{mm:02d} {ampm}"


# ---------------------------------------------------------------------------
# 4. Dynamic 4-Season Overlay & Informative Rain-Jacket Weather Advisor
# ---------------------------------------------------------------------------

def resolve_season_info(now_dt: datetime.datetime | None = None) -> dict[str, Any]:
    ref = now_dt or datetime.datetime.now()
    m = ref.month
    if m in (12, 1, 2):
        return {
            "season": "winter",
            "label": "Winter Frost",
            "icon": "❄️",
            "greeting": "Crisp winter field mode",
        }
    if m in (3, 4, 5):
        return {
            "season": "spring",
            "label": "Spring Bloom",
            "icon": "🌸",
            "greeting": "Spring campus rhythm",
        }
    if m in (6, 7, 8):
        return {
            "season": "summer",
            "label": "Summer Solar",
            "icon": "☀️",
            "greeting": "Summer project sunshine",
        }
    return {
        "season": "autumn",
        "label": "Autumn Harvest",
        "icon": "🍂",
        "greeting": "Crisp autumn corridor",
    }


def _wmo_desc_icon(code: int) -> tuple[str, str]:
    if code in (0, 1):
        return "Clear", "☀️"
    if code == 2:
        return "Partly Cloudy", "⛅"
    if code == 3:
        return "Overcast", "☁️"
    if code in (45, 48):
        return "Foggy", "🌫️"
    if code in (51, 53, 55, 56, 57):
        return "Drizzle", "🌦️"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "Rain", "🌧️"
    if code in (71, 73, 75, 77, 85, 86):
        return "Snow / Frost", "🌨️"
    if code in (95, 96, 99):
        return "Thunderstorm", "⛈️"
    return "Cloudy", "🌤️"


def classify_weather_advisory(
    hourly_points: list[dict[str, Any]],
    now_dt: datetime.datetime | None = None,
) -> dict[str, Any]:
    ref = now_dt or datetime.datetime.now()
    season = resolve_season_info(ref)
    if not hourly_points:
        return {
            "available": False,
            "season": season,
            "rain_jacket_timing": "unknown",
            "jacket_summary": "Weather forecast unavailable offline",
            "layer_advisory": "",
            "windows": [],
            "by_hour": {},
        }

    by_hour: dict[int, dict[str, Any]] = {}
    for pt in hourly_points:
        try:
            hr = int(pt["hour"])
        except Exception:
            continue
        temp_f = float(pt.get("temp_f", 50.0))
        prob = int(pt.get("precip_prob", 0))
        precip_in = float(pt.get("precip_in", 0.0))
        wind_mph = float(pt.get("wind_mph", 0.0))
        code = int(pt.get("weather_code", 2))
        cond, icon = _wmo_desc_icon(code)
        rain_likely = prob >= 35 or precip_in >= 0.01 or code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99)
        by_hour[hr] = {
            "hour": hr,
            "temp_f": int(round(temp_f)),
            "precip_prob": prob,
            "precip_in": round(precip_in, 2),
            "wind_mph": int(round(wind_mph)),
            "weather_code": code,
            "condition": cond,
            "icon": icon,
            "rain_likely": rain_likely,
        }

    def _window_summary(label: str, h_start: int, h_end: int) -> dict[str, Any]:
        pts = [by_hour[h] for h in range(h_start, h_end + 1) if h in by_hour]
        if not pts:
            return {"label": label, "temp_range": "—", "max_prob": 0, "rain_likely": False, "icon": "🌤️", "first_rain_hour": None}
        temps = [p["temp_f"] for p in pts]
        max_p = max(p["precip_prob"] for p in pts)
        rain_hrs = [p["hour"] for p in pts if p["rain_likely"]]
        rep = next((p for p in pts if p["rain_likely"]), pts[len(pts) // 2])
        return {
            "label": label,
            "temp_range": f"{min(temps)}–{max(temps)}°F" if min(temps) != max(temps) else f"{temps[0]}°F",
            "max_prob": max_p,
            "rain_likely": bool(rain_hrs),
            "first_rain_hour": rain_hrs[0] if rain_hrs else None,
            "icon": rep["icon"],
            "condition": rep["condition"],
        }

    morn = _window_summary("Morning (7–11 AM)", 7, 10)
    mid = _window_summary("Midday (11–2 PM)", 11, 13)
    aft = _window_summary("Afternoon (2–5 PM)", 14, 17)
    windows = [morn, mid, aft]

    morn_rain = morn["rain_likely"]
    later_rain = mid["rain_likely"] or aft["rain_likely"]
    first_later_hr = mid["first_rain_hour"] or aft["first_rain_hour"]

    if morn_rain and later_rain:
        timing = "all_day"
        jacket_summary = f"🧥 Wear a rain jacket all day (morning {morn['max_prob']}% + afternoon {max(mid['max_prob'], aft['max_prob'])}% precip)"
    elif morn_rain:
        timing = "start_of_day"
        jacket_summary = f"🧥 Grab rain jacket at start of day — morning rain ({morn['max_prob']}% precip 7–11 AM), clearing later"
    elif later_rain:
        timing = "later_on"
        at_lbl = _fmt_12h(int(first_later_hr) * 60) if first_later_hr is not None else "afternoon"
        jacket_summary = f"🧥 Pack rain jacket — dry start, rain moves in around {at_lbl} ({max(mid['max_prob'], aft['max_prob'])}%)"
    else:
        timing = "none"
        jacket_summary = "☀️ No rain jacket needed today — dry field window"

    workday_pts = [by_hour[h] for h in range(7, 18) if h in by_hour]
    min_temp = min((p["temp_f"] for p in workday_pts), default=55)
    max_temp = max((p["temp_f"] for p in workday_pts), default=65)
    max_wind = max((p["wind_mph"] for p in workday_pts), default=5)
    layer_parts: list[str] = []
    if min_temp <= 38:
        layer_parts.append(f"🧤 Frost/cold morning ({min_temp}°F)")
    elif min_temp <= 48:
        layer_parts.append(f"🧥 Light warm layer morning ({min_temp}°F)")
    if max_wind >= 22:
        layer_parts.append(f"💨 Breezy ({max_wind} mph)")
    if max_temp >= 85:
        layer_parts.append(f"💧 Warm afternoon ({max_temp}°F)")

    cur_pt = by_hour.get(ref.hour) or (workday_pts[0] if workday_pts else next(iter(by_hour.values())))
    return {
        "available": True,
        "season": season,
        "current_temp_f": cur_pt["temp_f"],
        "current_icon": cur_pt["icon"],
        "current_condition": cur_pt["condition"],
        "high_f": max_temp,
        "low_f": min_temp,
        "rain_jacket_timing": timing,
        "jacket_summary": jacket_summary,
        "layer_advisory": " • ".join(layer_parts),
        "windows": windows,
        "by_hour": by_hour,
    }


def _zone_centroid(zone_cfg: dict[str, Any]) -> tuple[float, float] | None:
    lats: list[float] = []
    lons: list[float] = []
    for meta in (zone_cfg.get("sites") or {}).values():
        if not isinstance(meta, dict):
            continue
        if meta.get("lat") is not None and meta.get("lon") is not None:
            try:
                lats.append(float(meta["lat"]))
                lons.append(float(meta["lon"]))
            except (TypeError, ValueError):
                pass
    if not lats:
        return None
    return round(sum(lats) / len(lats), 4), round(sum(lons) / len(lons), 4)


def weather_cache_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "weather_cache.json"


def get_weather_overlay(
    profile_dir: pathlib.Path | None,
    zone_cfg: dict[str, Any],
    local_ov: dict[str, Any] | None = None,
    *,
    now_dt: datetime.datetime | None = None,
    allow_network: bool = False,
) -> dict[str, Any]:
    ref = now_dt or datetime.datetime.now()
    ov = local_ov or {}
    if isinstance(ov.get("mock_weather"), list):
        return classify_weather_advisory(ov["mock_weather"], now_dt=ref)

    if profile_dir is not None:
        cached = _load_json(weather_cache_path(profile_dir), {})
        if isinstance(cached, dict) and cached.get("date") == ref.date().isoformat() and cached.get("hourly"):
            try:
                fetched = datetime.datetime.fromisoformat(str(cached.get("fetched_at") or ""))
                if (ref - fetched).total_seconds() < 1500:
                    return classify_weather_advisory(cached["hourly"], now_dt=ref)
            except Exception:
                pass

    coords: tuple[float, float] | None = None
    for k in ("weather_coords", "home_coords"):
        cobj = ov.get(k)
        if isinstance(cobj, dict) and cobj.get("lat") is not None and cobj.get("lon") is not None:
            try:
                coords = (float(cobj["lat"]), float(cobj["lon"]))
                break
            except (TypeError, ValueError):
                pass
    if coords is None:
        coords = _zone_centroid(zone_cfg)

    if coords is not None and allow_network:
        url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={coords[0]}&longitude={coords[1]}"
            f"&hourly=temperature_2m,precipitation_probability,precipitation,weather_code,wind_speed_10m"
            f"&temperature_unit=fahrenheit&precipitation_unit=inch&wind_speed_unit=mph&timezone=auto&forecast_days=2"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "WorkPipeline-Weather/1.0"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            h = raw.get("hourly") or {}
            times = h.get("time") or []
            temps = h.get("temperature_2m") or []
            probs = h.get("precipitation_probability") or []
            precs = h.get("precipitation") or []
            codes = h.get("weather_code") or []
            winds = h.get("wind_speed_10m") or []
            today_str = ref.date().isoformat()
            points: list[dict[str, Any]] = []
            for idx, ts in enumerate(times):
                if not str(ts).startswith(today_str):
                    continue
                try:
                    hr = int(str(ts)[11:13])
                except Exception:
                    continue
                points.append({
                    "hour": hr,
                    "temp_f": temps[idx] if idx < len(temps) else 50,
                    "precip_prob": probs[idx] if idx < len(probs) else 0,
                    "precip_in": precs[idx] if idx < len(precs) else 0.0,
                    "weather_code": codes[idx] if idx < len(codes) else 2,
                    "wind_mph": winds[idx] if idx < len(winds) else 0,
                })
            if points and profile_dir is not None:
                _atomic_write_json(weather_cache_path(profile_dir), {
                    "date": today_str,
                    "fetched_at": ref.isoformat(timespec="seconds"),
                    "hourly": points,
                })
            if points:
                return classify_weather_advisory(points, now_dt=ref)
        except Exception:
            pass

    return classify_weather_advisory([], now_dt=ref)


# ---------------------------------------------------------------------------
# 5. Mandatory & Featured Seasonal Meeting Enrichment
# ---------------------------------------------------------------------------

def enrich_meetings(
    meetings: list[dict[str, Any]],
    *,
    start_site: str,
    zone_cfg: dict[str, Any],
    profile_dir: pathlib.Path | None,
    now_dt: datetime.datetime,
    find_site_fn,
    parse_time_fn,
) -> list[dict[str, Any]]:
    season_now = resolve_season_info(now_dt)["season"]
    now_mins = now_dt.hour * 60 + now_dt.minute
    today_iso = now_dt.date().isoformat()
    out: list[dict[str, Any]] = []

    for idx, mtg in enumerate(meetings or []):
        if not isinstance(mtg, dict):
            continue
        title = str(mtg.get("title") or "Meeting").strip()
        time_str = str(mtg.get("time") or "").strip()
        loc = str(mtg.get("location") or "").strip()
        notes = str(mtg.get("notes") or mtg.get("potluck_item") or "").strip()
        target_date = str(mtg.get("date") or "").strip()
        blob = f"{title} {loc} {notes}"
        site = find_site_fn(f"{loc} {title}", zone_cfg)
        tm = parse_time_fn(time_str)

        is_potluck = bool(POTLUCK_MEETING_RE.search(blob))
        is_mandatory = bool(MANDATORY_MEETING_RE.search(blob) or mtg.get("mandatory"))
        if is_potluck:
            if re.search(r"\b(winter|holiday|snow|frost|december|january|february)\b", blob, re.I) or season_now == "winter":
                theme_kind = "winter_potluck"
                theme_badge = "❄️ WINTER POTLUCK"
            elif season_now == "autumn":
                theme_kind = "autumn_harvest"
                theme_badge = "🍂 HARVEST POTLUCK"
            elif season_now == "spring":
                theme_kind = "spring_gathering"
                theme_badge = "🌸 SPRING GATHERING"
            else:
                theme_kind = "summer_social"
                theme_badge = "☀️ SUMMER SOCIAL"
            tier = "featured"
        elif is_mandatory:
            theme_kind = "mandatory_all_hands"
            theme_badge = "🏛️ MANDATORY MEETING"
            tier = "mandatory"
        else:
            theme_kind = "standard"
            theme_badge = "📅 MEETUP"
            tier = "standard"

        is_tomorrow = bool(target_date and target_date > today_iso)
        countdown = ""
        if is_tomorrow:
            countdown = f"Tomorrow @ {time_str or _fmt_12h(tm or 9 * 60)}"
        elif tm is not None:
            diff = tm - now_mins
            if diff > 60:
                countdown = f"In {diff // 60}h {diff % 60}m"
            elif diff > 0:
                countdown = f"In {diff}m"
            elif diff >= -int(mtg.get("duration_mins") or 60):
                countdown = "Happening now"
            else:
                countdown = "Earlier today"

        travel_info: dict[str, Any] = {}
        leave_start_label = ""
        if site and start_site:
            if site.lower() == start_site.lower():
                travel_info = {"mins": 0, "distance_mi": 0.0, "traffic_note": "Same campus as your start"}
            elif tm is not None:
                dep_est = max(6 * 60, tm - 20)
                travel_info = estimate_leg_travel(
                    profile_dir,
                    start_site,
                    site,
                    dep_est,
                    zone_cfg,
                    allow_network=False,
                )
                leave_start_label = _fmt_12h(max(6 * 60, tm - int(travel_info["mins"]) - 5))

        out.append({
            "id": str(mtg.get("id") or f"mtg-{idx}"),
            "title": title,
            "time": time_str or (_fmt_12h(tm) if tm is not None else ""),
            "time_mins": tm,
            "date": target_date or today_iso,
            "is_tomorrow": is_tomorrow,
            "location": loc or site,
            "site": site,
            "duration_mins": int(mtg.get("duration_mins") or (60 if is_potluck or is_mandatory else 30)),
            "tier": tier,
            "is_mandatory": is_mandatory or is_potluck,
            "is_potluck": is_potluck,
            "theme_kind": theme_kind,
            "theme_badge": theme_badge,
            "countdown": countdown,
            "notes": notes,
            "start_site": start_site,
            "drive_from_start_mins": travel_info.get("mins"),
            "leave_start_by_label": leave_start_label,
            "travel_note": travel_info.get("traffic_note", ""),
        })

    out.sort(key=lambda x: (0 if x["is_mandatory"] else 1, 1 if x["is_tomorrow"] else 0, x["time_mins"] if x["time_mins"] is not None else 9999))
    return out


def upcoming_meetings_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "upcoming_meetings.json"


def load_upcoming_meetings(
    profile_dir: pathlib.Path,
    now_dt: datetime.datetime | None = None,
) -> list[dict[str, Any]]:
    ref_iso = (now_dt or datetime.datetime.now()).date().isoformat()
    raw = _load_json(upcoming_meetings_path(profile_dir), {"items": []})
    items = [m for m in (raw.get("items") or []) if isinstance(m, dict)]
    kept = [m for m in items if not str(m.get("date") or "") or str(m.get("date")) >= ref_iso]
    if len(kept) != len(items):
        _atomic_write_json(upcoming_meetings_path(profile_dir), {"items": kept})
    return kept


def manage_upcoming_meeting(
    profile_dir: pathlib.Path,
    payload: dict[str, Any],
    now_dt: datetime.datetime | None = None,
) -> dict[str, Any]:
    ref_dt = now_dt or datetime.datetime.now()
    action = str(payload.get("action") or "add").strip().lower()
    items = load_upcoming_meetings(profile_dir, now_dt=ref_dt)

    if action == "delete":
        mid = str(payload.get("id") or "").strip()
        kept = [m for m in items if str(m.get("id") or "") != mid]
        _atomic_write_json(upcoming_meetings_path(profile_dir), {"items": kept})
        eng.notify_state_changed()
        return {"ok": True, "action": "delete", "deleted": len(items) - len(kept)}

    if action == "add":
        title = str(payload.get("title") or "").strip()[:120]
        if not title:
            return {"ok": False, "error": "Meeting title is required."}
        time_str = str(payload.get("time") or "9:00 AM").strip()[:24]
        date_str = str(payload.get("date") or ref_dt.date().isoformat()).strip()[:10]
        loc_str = str(payload.get("location") or "").strip()[:100]
        notes_str = str(payload.get("notes") or "").strip()[:200]
        mid = str(payload.get("id") or f"upm-{len(items)+1}-{re.sub(r'[^a-z0-9]+', '', title.lower())[:12]}")
        entry = {
            "id": mid,
            "title": title,
            "time": time_str,
            "date": date_str,
            "location": loc_str,
            "notes": notes_str,
            "duration_mins": int(payload.get("duration_mins") or 60),
            "mandatory": bool(payload.get("mandatory", True)),
        }
        items = [m for m in items if str(m.get("id") or "") != mid]
        items.append(entry)
        _atomic_write_json(upcoming_meetings_path(profile_dir), {"items": items[:30]})
        eng.notify_state_changed()
        return {"ok": True, "action": "add", "meeting": entry}

    return {"ok": False, "error": f"Unknown meeting action: {action}"}
