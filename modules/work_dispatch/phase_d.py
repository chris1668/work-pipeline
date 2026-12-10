"""Phase D Routing Engine:
1. Chat & Calendar Anchor Extraction (start-of-day site + timed meetups)
2. Offline Haversine Drive & Ticket-Tier Stay ETA Timeline with Schedule Risk Alerts
3. Geofence-Driven Dynamic Rerouting & Arrival Tracking (school name + time only, zero raw GPS)
4. 1-Click Route Overrides (Start, Pin Time, Reorder, Add Site, Skip, Mark Site Done & Advance)
5. Missed / Emerging Sites Radar (newly arrived P0/P1, nearby corridor, unassigned primary-zone)
6. Comms De-Noising (suppresses automated/closed-ticket inbox clutter from Route view)
"""
from __future__ import annotations

import datetime
import math
import pathlib
import re
from typing import Any

from modules.work_dispatch import engine as eng

# Generic anchor & noise patterns (zero org/school strings)
START_ANCHOR_RE = re.compile(
    r"\b(?:"
    r"start(?:ing)?(?:\s+(?:the\s+day|off|out|tomorrow|today|morning|first))?\s+(?:at|@|in)\s+"
    r"|first\s+stop(?:\s+(?:is|will\s+be|tomorrow|today|in\s+the\s+morning))?\s*(?:is|at|:|-)?\s*"
    r"|1st\s+stop\s*(?:is|at|:|-)?\s*"
    r"|due\s+to\s+start\s+(?:at|in)\s+"
    r"|begin(?:ning)?\s+(?:the\s+day\s+)?(?:at|in)\s+"
    r"|kick(?:ing)?\s+off\s+(?:at|in)\s+"
    r"|head(?:ing)?\s+to\s+(?P<head_clause>[^.;,\n]{2,55}?)\s+first\b"
    r"|meet(?:ing)?\s+(?:at|@)\s+(?P<meet_clause>[^.;,\n]{2,55}?)\s+(?:first|in\s+the\s+morning|at\s+[678]:\d{2})\b"
    r")",
    re.I,
)

MEETUP_HINT_RE = re.compile(
    r"\b(meet(?:ing|up)?|prep(?:\s+period)?|check-?in|walkthrough|appointment|scheduled|sync\s+at|"
    r"drop\s+by|stop\s+by|arrive\s+by|be\s+at|available\s+(?:at|from)|window|demo|install|training|event)\b",
    re.I,
)

TIME_MENTION_RE = re.compile(
    r"(?:(?<!\d)([01]?\d):([0-5]\d)\s*(am|pm)?\b|\b([1-9]|1[0-2])\s*(am|pm)\b)",
    re.I,
)

OUTLOOK_NOISE_RE = re.compile(
    r"\b(newsletter|weekly\s+bulletin|daily\s+digest|weekly\s+digest|viva\s+insights|myanalytics|"
    r"automatic\s+reply|out\s+of\s+office|unsubscribe|do-not-reply|noreply|no-reply|"
    r"sharepoint\s+news|yammer|viva\s+engage|all[\s-]+staff\s+(?:bulletin|update|newsletter)|"
    r"^(?:accepted|declined|tentative|canceled)\s*:)\b",
    re.I,
)

FS_AUTO_NOTIFY_RE = re.compile(
    r"\b(freshservice|has\s+been\s+(?:assigned|closed|resolved|updated)|new\s+ticket\s+(?:created|assigned)|"
    r"ticket\s+(?:closed|resolved|assigned|updated)|service\s+request\s+#?\d+|incident\s+#?\d+)\b",
    re.I,
)

DIRECT_ACTION_RE = re.compile(
    r"(?:\?|\b(?:can\s+you|could\s+you|please|need\s+help|meet|check-?in|schedule|prep|start(?:ing)?\s+at|"
    r"first\s+stop|coverage|ooo|swap|review|urgent|broken|down|offline|help|follow\s+up|asap)\b)",
    re.I,
)

DEFAULT_ROUTING_CFG: dict[str, Any] = {
    "road_factor": 1.28,
    "avg_speed_mph": 26.0,
    "parking_buffer_mins": 4,
    "corridor_radius_miles": 3.0,
    "default_stay_mins": 15,
    "max_stay_mins": 95,
    "meetup_default_mins": 30,
    "tight_buffer_mins": 10,
    "tier_minutes": {
        "P0": 30,
        "P1": 20,
        "P2": 14,
        "P3": 8,
        "deprioritized": 6,
    },
}


def get_routing_cfg(zone_cfg: dict[str, Any]) -> dict[str, Any]:
    raw = zone_cfg.get("routing") if isinstance(zone_cfg.get("routing"), dict) else {}
    merged = {**DEFAULT_ROUTING_CFG, **raw}
    tiers = {**DEFAULT_ROUTING_CFG["tier_minutes"], **(raw.get("tier_minutes") or {})}
    merged["tier_minutes"] = tiers
    return merged


def default_route_overrides() -> dict[str, Any]:
    return {
        "start_site": "",
        "pinned_times": {},
        "custom_order": [],
        "completed_sites": {},
        "skipped_sites": [],
        "added_sites": [],
        "site_notes": {},
        "arrivals": {},
        "departures": {},
        "morning_baseline_ticket_ids": [],
        "morning_baseline_sites": [],
    }


def ensure_route_overrides(state: dict[str, Any]) -> dict[str, Any]:
    ov = state.get("route_overrides")
    if not isinstance(ov, dict):
        ov = default_route_overrides()
        state["route_overrides"] = ov
    for k, v in default_route_overrides().items():
        if k not in ov or type(ov[k]) is not type(v):
            ov[k] = dict(v) if isinstance(v, dict) else (list(v) if isinstance(v, list) else v)
    return ov


def parse_time_to_minutes(text: str) -> int | None:
    if not text:
        return None
    m = TIME_MENTION_RE.search(str(text))
    if not m:
        return None
    if m.group(1) is not None:
        hh = int(m.group(1))
        mm = int(m.group(2))
        ampm = (m.group(3) or "").lower()
    else:
        hh = int(m.group(4))
        mm = 0
        ampm = (m.group(5) or "").lower()
    if hh > 23 or mm > 59:
        return None
    if ampm == "pm" and hh != 12:
        hh += 12
    elif ampm == "am" and hh == 12:
        hh = 0
    elif not ampm:
        # Field workday heuristic: 1..5 without AM/PM means afternoon (13:00..17:00)
        if 1 <= hh <= 5:
            hh += 12
    return hh * 60 + mm


def fmt_minutes_12h(total_mins: int) -> str:
    total_mins = max(0, min(23 * 60 + 59, int(total_mins)))
    hh, mm = divmod(total_mins, 60)
    ampm = "AM" if hh < 12 else "PM"
    h12 = hh % 12 or 12
    return f"{h12}:{mm:02d} {ampm}"


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_mi = 3958.7613
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_mi * math.asin(min(1.0, math.sqrt(a)))


def site_coords(site_name: str, zone_cfg: dict[str, Any]) -> tuple[float, float] | None:
    meta = (zone_cfg.get("sites") or {}).get(site_name)
    if not isinstance(meta, dict):
        return None
    lat = meta.get("lat")
    lon = meta.get("lon")
    if lat is None or lon is None:
        return None
    try:
        return float(lat), float(lon)
    except (TypeError, ValueError):
        return None


def estimate_drive(
    site_a: str,
    site_b: str,
    zone_cfg: dict[str, Any],
    routing_cfg: dict[str, Any] | None = None,
) -> tuple[int, float | None]:
    if not site_a or not site_b or site_a.lower() == site_b.lower():
        return 0, 0.0
    rc = routing_cfg or get_routing_cfg(zone_cfg)
    ca = site_coords(site_a, zone_cfg)
    cb = site_coords(site_b, zone_cfg)
    if not ca or not cb:
        return 10, None
    straight_mi = _haversine_miles(ca[0], ca[1], cb[0], cb[1])
    road_mi = straight_mi * float(rc.get("road_factor", 1.28))
    speed = max(10.0, float(rc.get("avg_speed_mph", 26.0)))
    buf = int(rc.get("parking_buffer_mins", 4))
    mins = max(5, int(round((road_mi / speed) * 60.0 + buf)))
    return mins, round(straight_mi, 1)


def find_site_in_text_ordered(text: str, zone_cfg: dict[str, Any]) -> str:
    """Return the earliest-mentioned matching site (breaking ties by longest match)."""
    if not text:
        return ""
    low = text.lower()
    best: tuple[int, int, str] | None = None
    for sname, info in (zone_cfg.get("sites") or {}).items():
        if not isinstance(info, dict):
            continue
        terms = [sname] + [str(a) for a in (info.get("aliases") or []) if str(a).strip()]
        for term in terms:
            t_low = term.lower().strip()
            if len(t_low) < 3:
                continue
            m = re.search(rf"\b{re.escape(t_low)}\b", low)
            if m:
                cand = (m.start(), -len(t_low), sname)
                if best is None or cand < best:
                    best = cand
    return best[2] if best else ""


def extract_start_site_from_text(text: str, zone_cfg: dict[str, Any]) -> str:
    if not text:
        return ""
    for m in START_ANCHOR_RE.finditer(text):
        gd = m.groupdict()
        window = gd.get("head_clause") or gd.get("meet_clause") or text[m.end() : m.end() + 65]
        # Stop at natural clause boundary so "starting at Oak Middle then Pine" picks Oak Middle
        clause = re.split(r"\b(?:then|after|before|and\s+then|followed\s+by)\b|[.;\n]", window, maxsplit=1, flags=re.I)[0]
        site = find_site_in_text_ordered(clause, zone_cfg)
        if site:
            return site
    return ""


def is_outlook_noise(title: str, snippet: str, site: str, is_ticket_email: bool, ticket_ref: str) -> tuple[bool, str]:
    """Identify automated ticket duplicates or low-signal inbox clutter for IDEA-030."""
    blob = f"{title or ''} {snippet or ''}".strip()
    has_site = bool(site and site != "Unmapped / District")
    if is_ticket_email or ticket_ref or FS_AUTO_NOTIFY_RE.search(blob):
        # Ticket-related emails belong on Freshservice cards, not duplicated as separate tasks
        return True, "freshservice_ticket_mail"
    if OUTLOOK_NOISE_RE.search(blob):
        if not (has_site and DIRECT_ACTION_RE.search(blob)):
            return True, "outlook_automated_noise"
    return False, ""


def capture_teams_thread_signals(
    state: dict[str, Any],
    thread: dict[str, Any],
    zone_cfg: dict[str, Any],
    now_iso: str,
) -> list[dict[str, Any]]:
    """Deterministically extract start-of-day site & timed meetup anchors from a Teams thread."""
    chat_title = str(thread.get("chat_title") or "Teams Chat")
    msgs = thread.get("messages") or []
    fb = str(thread.get("fallback_text") or "").strip()

    chunks: list[str] = []
    for m in msgs[-25:]:
        txt = str(m.get("text") or "").strip()
        if txt:
            chunks.append(txt)
    if not chunks and fb:
        chunks = [ln.strip() for ln in fb.splitlines() if len(ln.strip()) >= 6][-30:]

    found: list[dict[str, Any]] = []
    latest_start: dict[str, Any] | None = None

    for txt in chunks:
        s_site = extract_start_site_from_text(txt, zone_cfg)
        if s_site:
            tm = parse_time_to_minutes(txt)
            latest_start = {
                "kind": "start_site",
                "site": s_site,
                "time_mins": tm,
                "time_label": fmt_minutes_12h(tm) if tm is not None else "",
                "source": "teams",
                "channel": chat_title[:40],
                "title": txt[:120],
                "captured_at": now_iso,
            }

        tm_meet = parse_time_to_minutes(txt)
        if tm_meet is not None and MEETUP_HINT_RE.search(txt):
            m_site = find_site_in_text_ordered(txt, zone_cfg)
            if m_site:
                found.append({
                    "kind": "meetup",
                    "site": m_site,
                    "time_mins": tm_meet,
                    "time_label": fmt_minutes_12h(tm_meet),
                    "source": "teams",
                    "channel": chat_title[:40],
                    "title": txt[:120],
                    "captured_at": now_iso,
                })

    if latest_start:
        found.insert(0, latest_start)

    if found:
        existing = [
            s for s in (state.get("route_signals") or [])
            if not (s.get("source") == "teams" and s.get("channel") == chat_title[:40])
        ]
        # Dedupe meetup signals by (kind, site, time_mins)
        seen_keys: set[tuple[Any, ...]] = set()
        merged: list[dict[str, Any]] = []
        for sig in existing + found:
            key = (sig.get("kind"), sig.get("site"), sig.get("time_mins"), sig.get("source"))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            merged.append(sig)
        state["route_signals"] = merged[-25:]
    return found


def extract_route_anchors(
    state: dict[str, Any],
    comms: list[dict[str, Any]],
    zone_cfg: dict[str, Any],
    clean_fn,
) -> dict[str, Any]:
    ov = ensure_route_overrides(state)
    start_candidates: list[dict[str, Any]] = []
    meetups: list[dict[str, Any]] = []
    seen_meetups: set[tuple[str, int, str]] = set()

    def _add_meetup(site: str, time_mins: int, title: str, source: str, duration_mins: int = 30) -> None:
        key = (site.lower(), int(time_mins), source)
        if key in seen_meetups:
            return
        seen_meetups.add(key)
        meetups.append({
            "site": site,
            "time_mins": int(time_mins),
            "time_label": fmt_minutes_12h(time_mins),
            "title": clean_fn(title)[:110],
            "source": source,
            "duration_mins": int(duration_mins),
        })

    # 1. Manual overrides (highest priority)
    if ov.get("start_site"):
        start_candidates.append({
            "site": str(ov["start_site"]),
            "source": "manual",
            "reason": f"Manual start-of-day override ({ov['start_site']})",
            "time_mins": None,
            "priority": 100,
        })

    for sname, tval in (ov.get("pinned_times") or {}).items():
        tm = parse_time_to_minutes(str(tval))
        if tm is not None and sname:
            _add_meetup(str(sname), tm, f"Pinned arrival / meetup ({fmt_minutes_12h(tm)})", "manual", 30)

    # 2. Outlook Calendar meetings
    for mtg in state.get("meetings") or []:
        if not isinstance(mtg, dict):
            continue
        t_raw = str(mtg.get("time") or "")
        title_raw = str(mtg.get("title") or "Meeting")
        loc_raw = str(mtg.get("location") or "")
        tm = parse_time_to_minutes(t_raw)
        msite = find_site_in_text_ordered(f"{loc_raw} {title_raw}", zone_cfg)
        if tm is not None and msite:
            dur = int(mtg.get("duration_mins") or 30)
            _add_meetup(msite, tm, title_raw, "calendar", dur)

    # 3. Captured Teams thread signals
    for sig in state.get("route_signals") or []:
        if not isinstance(sig, dict):
            continue
        site = str(sig.get("site") or "")
        if not site:
            continue
        if sig.get("kind") == "start_site":
            start_candidates.append({
                "site": site,
                "source": str(sig.get("source") or "teams"),
                "reason": clean_fn(f"Teams start anchor ({sig.get('channel') or 'chat'}): {sig.get('title') or site}")[:115],
                "time_mins": sig.get("time_mins"),
                "priority": 80,
            })
        elif sig.get("kind") == "meetup" and sig.get("time_mins") is not None:
            _add_meetup(site, int(sig["time_mins"]), str(sig.get("title") or "Teams meetup"), "teams", 30)

    # 4. Filtered comms tasks (Teams & Outlook)
    for c in comms:
        if c.get("checked"):
            continue
        blob = f"{c.get('title') or ''} {c.get('snippet') or ''}"
        src_raw = str(c.get("source") or "teams").lower()
        src_tag = "teams" if src_raw.startswith("teams") else "outlook"
        s_site = extract_start_site_from_text(blob, zone_cfg)
        if s_site:
            start_candidates.append({
                "site": s_site,
                "source": src_tag,
                "reason": clean_fn(f"{src_tag.title()} start anchor: {c.get('title') or s_site}")[:115],
                "time_mins": parse_time_to_minutes(blob),
                "priority": 75 if src_tag == "teams" else 60,
            })
        tm = parse_time_to_minutes(blob)
        if tm is not None and MEETUP_HINT_RE.search(blob):
            m_site = str(c.get("site") or "")
            if not m_site or m_site == "Unmapped / District":
                m_site = find_site_in_text_ordered(blob, zone_cfg)
            if m_site and m_site != "Unmapped / District":
                _add_meetup(m_site, tm, str(c.get("title") or "Scheduled meetup"), src_tag, 30)

    start_candidates.sort(key=lambda x: -int(x.get("priority") or 0))
    meetups.sort(key=lambda x: (x["time_mins"], x["site"]))
    meetups_by_site: dict[str, list[dict[str, Any]]] = {}
    for m in meetups:
        meetups_by_site.setdefault(m["site"], []).append(m)

    return {
        "start_anchor": start_candidates[0] if start_candidates else None,
        "start_candidates": start_candidates[:5],
        "meetups": meetups,
        "meetups_by_site": meetups_by_site,
    }


def estimate_stay_minutes(
    card: dict[str, Any],
    site_meetups: list[dict[str, Any]],
    site_comms: list[dict[str, Any]],
    routing_cfg: dict[str, Any],
) -> int:
    tiers = routing_cfg.get("tier_minutes") or DEFAULT_ROUTING_CFG["tier_minutes"]
    open_tix = [t for t in card.get("tickets", []) if not t.get("checked")]
    open_tix.sort(key=lambda x: -int(x.get("impact_score") or 0))

    total = 0.0
    for idx, t in enumerate(open_tix):
        if t.get("deprioritized"):
            base = float(tiers.get("deprioritized", 6))
        else:
            base = float(tiers.get(str(t.get("impact_tier") or "P2"), 14))
        # Diminishing incremental overhead after first 4 tickets at the same building
        weight = 1.0 if idx < 4 else 0.4
        total += base * weight

    open_comms = [c for c in site_comms if not c.get("checked")]
    total += min(20.0, len(open_comms) * 8.0)

    meetup_mins = sum(int(m.get("duration_mins") or routing_cfg.get("meetup_default_mins", 30)) for m in site_meetups)
    total = max(total, float(meetup_mins)) if meetup_mins else total
    if meetup_mins and open_tix:
        total = max(total, float(meetup_mins) + min(30.0, len(open_tix) * 8.0))

    min_stay = int(routing_cfg.get("default_stay_mins", 15))
    max_stay = int(routing_cfg.get("max_stay_mins", 95))
    if total <= 0:
        return min_stay
    return max(min_stay, min(max_stay, int(round(total))))


def _make_empty_card(sname: str, zone_cfg: dict[str, Any], priority_sites: set[str]) -> dict[str, Any]:
    smeta = (zone_cfg.get("sites") or {}).get(sname) or {}
    prep = [smeta["notes"]] if smeta.get("notes") else []
    return {
        "site": sname,
        "address": smeta.get("address", ""),
        "is_priority_site": sname.lower().strip() in priority_sites,
        "cluster_order": int(smeta.get("cluster_order", 99)),
        "open_count": 0,
        "total_count": 0,
        "p0_count": 0,
        "p1_count": 0,
        "deprioritized_count": 0,
        "max_impact_score": 0,
        "gear_list": [],
        "prep_notes": prep,
        "tickets": [],
    }


def _iso_to_minutes(iso_str: str) -> int | None:
    if not iso_str:
        return None
    try:
        dt = datetime.datetime.fromisoformat(iso_str)
        return dt.hour * 60 + dt.minute
    except Exception:
        return parse_time_to_minutes(iso_str)


def _fmt_iso_time(iso_str: str) -> str:
    mins = _iso_to_minutes(iso_str)
    return fmt_minutes_12h(mins) if mins is not None else ""


def build_phase_d_enrichment(
    profile_dir: pathlib.Path,
    state: dict[str, Any],
    zone_cfg: dict[str, Any],
    local_ov: dict[str, Any],
    base_site_cards: list[dict[str, Any]],
    tickets: list[dict[str, Any]],
    comms: list[dict[str, Any]],
    safe_screen: bool,
    clean_fn,
) -> dict[str, Any]:
    routing_cfg = get_routing_cfg(zone_cfg)
    ov = ensure_route_overrides(state)
    sites_cfg = zone_cfg.get("sites") or {}
    priority_sites = {str(s).lower().strip() for s in (zone_cfg.get("priority_sites") or [])}

    # Snapshot morning baseline once per day when first tickets arrive (for Emerging Radar)
    if tickets and not ov.get("morning_baseline_ticket_ids"):
        ov["morning_baseline_ticket_ids"] = [str(t.get("id")) for t in tickets if t.get("id")]
        ov["morning_baseline_sites"] = sorted({str(t.get("site")) for t in tickets if t.get("site")})
        try:
            eng.save_state(profile_dir, state)
        except Exception:
            pass

    anchors = extract_route_anchors(state, comms, zone_cfg, clean_fn)
    start_anchor = anchors.get("start_anchor")
    meetups_by_site = anchors.get("meetups_by_site") or {}

    # Map site-specific comms vs general non-site comms
    comms_by_site: dict[str, list[dict[str, Any]]] = {}
    general_comms: list[dict[str, Any]] = []
    for c in comms:
        csite = str(c.get("site") or "").strip()
        if csite and csite != "Unmapped / District" and csite in sites_cfg:
            comms_by_site.setdefault(csite, []).append(c)
        else:
            general_comms.append(c)

    card_by_site: dict[str, dict[str, Any]] = {c["site"]: dict(c) for c in base_site_cards}
    cur_site = str(state.get("current_site") or "").strip()
    completed_map: dict[str, str] = ov.get("completed_sites") or {}
    skipped_set: set[str] = set(ov.get("skipped_sites") or [])
    added_set: set[str] = set(ov.get("added_sites") or [])
    pinned_times: dict[str, str] = ov.get("pinned_times") or {}
    arrivals_map: dict[str, str] = ov.get("arrivals") or {}
    departures_map: dict[str, str] = ov.get("departures") or {}
    site_notes: dict[str, str] = ov.get("site_notes") or {}

    # Ensure anchored / active / added / meetup / completed / skipped sites have cards even with 0 tickets
    extra_sites: list[str] = []
    if cur_site:
        extra_sites.append(cur_site)
    if start_anchor and start_anchor.get("site"):
        extra_sites.append(str(start_anchor["site"]))
    extra_sites.extend(list(meetups_by_site.keys()))
    extra_sites.extend(list(added_set))
    extra_sites.extend(list(pinned_times.keys()))
    extra_sites.extend(list(completed_map.keys()))
    extra_sites.extend(list(skipped_set))

    for sname in extra_sites:
        if sname and sname not in card_by_site and sname in sites_cfg:
            card_by_site[sname] = _make_empty_card(sname, zone_cfg, priority_sites)

    # Enrich each card with Phase D fields
    for sname, card in card_by_site.items():
        smeta = sites_cfg.get(sname) or {}
        s_meetups = meetups_by_site.get(sname, [])
        s_comms = comms_by_site.get(sname, [])
        s_open_comms = [c for c in s_comms if not c.get("checked")]
        s_ready_close = [t for t in card.get("tickets", []) if t.get("ready_to_close") and not t.get("checked")]
        is_cur = bool(cur_site and sname.lower() == cur_site.lower())
        is_start = bool(start_anchor and sname.lower() == str(start_anchor.get("site") or "").lower())
        is_completed = sname in completed_map
        is_skipped = sname in skipped_set and not is_cur
        is_added = sname in added_set
        has_work = (
            card.get("open_count", 0) > 0
            or bool(s_meetups)
            or bool(s_open_comms)
            or is_cur
            or is_start
            or is_added
            or (sname in pinned_times)
        )
        # All tickets manually checked off -> treat as completed unless actively pinned/on-site
        all_tix_done = card.get("total_count", 0) > 0 and card.get("open_count", 0) == 0 and not (s_meetups or s_open_comms or is_cur or is_added)
        if all_tix_done:
            is_completed = True

        earliest_meetup = s_meetups[0] if s_meetups else None
        card.update({
            "zone": str(smeta.get("zone") or ""),
            "in_primary_zone": bool(smeta.get("in_primary_zone", True)),
            "lat": smeta.get("lat"),
            "lon": smeta.get("lon"),
            "meetups": s_meetups,
            "comms": s_comms,
            "open_comms_count": len(s_open_comms),
            "ready_to_close_tickets": s_ready_close,
            "is_current_site": is_cur,
            "is_start_anchor": is_start,
            "start_anchor_source": start_anchor["source"] if is_start and start_anchor else "",
            "start_anchor_reason": start_anchor["reason"] if is_start and start_anchor else "",
            "pinned_time": pinned_times.get(sname, ""),
            "earliest_meetup_mins": earliest_meetup["time_mins"] if earliest_meetup else None,
            "earliest_meetup_label": earliest_meetup["time_label"] if earliest_meetup else "",
            "arrived_at": arrivals_map.get(sname, ""),
            "arrived_label": _fmt_iso_time(arrivals_map.get(sname, "")),
            "departed_at": departures_map.get(sname, ""),
            "check_in_note": clean_fn(site_notes.get(sname, "")) if site_notes.get(sname) else "",
            "is_completed": is_completed,
            "completed_at": completed_map.get(sname, ""),
            "completed_label": _fmt_iso_time(completed_map.get(sname, "")),
            "is_skipped": is_skipped,
            "is_added": is_added,
            "has_active_work": has_work and not is_completed and not is_skipped,
            "stay_mins": estimate_stay_minutes(card, s_meetups, s_comms, routing_cfg),
        })

    # Partition cards into active, completed, skipped
    active_pool = [c for c in card_by_site.values() if c["has_active_work"]]
    completed_cards = [c for c in card_by_site.values() if c["is_completed"] and not c["is_current_site"]]
    skipped_cards = [c for c in card_by_site.values() if c["is_skipped"] and not c["is_completed"]]

    completed_cards.sort(key=lambda c: c.get("completed_at") or "", reverse=True)
    skipped_cards.sort(key=lambda c: c["site"])

    # Determine optimal active visit order
    custom_order = [str(s) for s in (ov.get("custom_order") or [])]
    custom_idx = {s.lower(): i for i, s in enumerate(custom_order)}

    ordered_active: list[dict[str, Any]] = []
    remaining = list(active_pool)

    # 1) Lead stop: Current geofence/on-site building first, else Start-of-Day anchor
    lead: dict[str, Any] | None = None
    for c in remaining:
        if c["is_current_site"]:
            lead = c
            break
    if lead is None:
        for c in remaining:
            if c["is_start_anchor"]:
                lead = c
                break
    if lead is not None:
        ordered_active.append(lead)
        remaining.remove(lead)

    # 2) If user explicitly set custom order, honor it for sites present in custom_order
    if custom_idx:
        in_custom = [c for c in remaining if c["site"].lower() in custom_idx]
        in_custom.sort(key=lambda c: custom_idx[c["site"].lower()])
        not_custom = [c for c in remaining if c["site"].lower() not in custom_idx]
        ordered_active.extend(in_custom)
        remaining = not_custom

    # 3) Order remaining sites: urgent/timed priority + nearest-neighbor corridor affinity
    def _base_rank(c: dict[str, Any]) -> tuple[Any, ...]:
        has_meetup = 0 if c["earliest_meetup_mins"] is not None else 1
        m_mins = c["earliest_meetup_mins"] if c["earliest_meetup_mins"] is not None else 9999
        return (
            -c["p0_count"],
            0 if c["max_impact_score"] >= 80 else 1,
            has_meetup,
            m_mins,
            -c["max_impact_score"],
            0 if c["is_priority_site"] else 1,
            c["cluster_order"],
            c["site"],
        )

    if remaining:
        if not ordered_active:
            remaining.sort(key=_base_rank)
            ordered_active.append(remaining.pop(0))

        while remaining:
            prev_site = ordered_active[-1]["site"]
            prev_coords = site_coords(prev_site, zone_cfg)

            def _next_key(c: dict[str, Any]) -> tuple[Any, ...]:
                # Keep P0 fires and timed meetups ahead of pure proximity
                if c["p0_count"] > 0:
                    tier_bucket = 0
                elif c["earliest_meetup_mins"] is not None:
                    tier_bucket = 1
                elif c["max_impact_score"] >= 80:
                    tier_bucket = 2
                else:
                    tier_bucket = 3
                dist_rank = 999.0
                if prev_coords:
                    cc = site_coords(c["site"], zone_cfg)
                    if cc:
                        dist_rank = round(_haversine_miles(prev_coords[0], prev_coords[1], cc[0], cc[1]), 2)
                return (
                    tier_bucket,
                    c["earliest_meetup_mins"] if tier_bucket == 1 else 9999,
                    -c["p0_count"],
                    -c["max_impact_score"] if tier_bucket <= 2 else 0,
                    dist_rank if prev_coords else c["cluster_order"],
                    0 if c["is_priority_site"] else 1,
                    c["cluster_order"],
                    c["site"],
                )

            remaining.sort(key=_next_key)
            ordered_active.append(remaining.pop(0))

    # Build Visual Route Timeline with Live Drive & Stay ETAs
    mb_cfg = zone_cfg.get("morning_brief") or {}
    workday_start_str = str(local_ov.get("workday_start_time") or mb_cfg.get("workday_start_time") or "07:00")
    workday_start_mins = parse_time_to_minutes(workday_start_str) or (7 * 60)
    now_dt = datetime.datetime.now()
    now_mins = now_dt.hour * 60 + now_dt.minute
    # During active school workday (6:30 AM - 4:30 PM), anchor clock at live time; otherwise use workday start
    if (6 * 60 + 30) <= now_mins <= (16 * 60 + 30):
        clock_mins = max(workday_start_mins, now_mins)
    else:
        clock_mins = workday_start_mins

    tight_buf = int(routing_cfg.get("tight_buffer_mins", 10))
    timeline: list[dict[str, Any]] = []
    schedule_alerts: list[dict[str, Any]] = []
    overall_status = "on_track"
    prev_site_name = ""

    for idx, card in enumerate(ordered_active):
        if idx == 0:
            drive_mins = 0
            dist_mi = 0.0
            if card["is_current_site"] and card.get("arrived_at"):
                arr_m = _iso_to_minutes(card["arrived_at"])
                arrive_mins = arr_m if arr_m is not None else clock_mins
                # If already on site, remaining departure is at least now + 10m
                depart_mins = max(arrive_mins + card["stay_mins"], clock_mins + 10)
            else:
                arrive_mins = clock_mins
                depart_mins = arrive_mins + card["stay_mins"]
        else:
            drive_mins, dist_mi = estimate_drive(prev_site_name, card["site"], zone_cfg, routing_cfg)
            arrive_mins = clock_mins + drive_mins
            depart_mins = arrive_mins + card["stay_mins"]

        meetup_mins = card.get("earliest_meetup_mins")
        slack_mins: int | None = None
        sched_status = "flexible"
        if meetup_mins is not None:
            slack_mins = meetup_mins - arrive_mins
            if slack_mins < 0:
                sched_status = "at_risk"
                overall_status = "at_risk"
                schedule_alerts.append({
                    "site": card["site"],
                    "status": "at_risk",
                    "meetup_label": fmt_minutes_12h(meetup_mins),
                    "eta_label": fmt_minutes_12h(arrive_mins),
                    "late_mins": abs(slack_mins),
                    "message": f"At Risk: Projected arrival at {card['site']} ({fmt_minutes_12h(arrive_mins)}) is {abs(slack_mins)}m after {fmt_minutes_12h(meetup_mins)} meetup.",
                })
            elif slack_mins < tight_buf:
                sched_status = "tight"
                if overall_status == "on_track":
                    overall_status = "tight"
                schedule_alerts.append({
                    "site": card["site"],
                    "status": "tight",
                    "meetup_label": fmt_minutes_12h(meetup_mins),
                    "eta_label": fmt_minutes_12h(arrive_mins),
                    "slack_mins": slack_mins,
                    "message": f"Tight Window: Only {slack_mins}m buffer before {fmt_minutes_12h(meetup_mins)} meetup at {card['site']}.",
                })
            else:
                sched_status = "on_track"
            # If arriving early for a meetup, depart after the meetup finishes
            if arrive_mins < meetup_mins:
                depart_mins = max(depart_mins, meetup_mins + int(routing_cfg.get("meetup_default_mins", 30)))

        card.update({
            "stop_number": idx + 1,
            "drive_from_prev_mins": drive_mins,
            "distance_from_prev_mi": dist_mi,
            "eta_arrive_mins": arrive_mins,
            "eta_arrive_label": fmt_minutes_12h(arrive_mins),
            "eta_depart_mins": depart_mins,
            "eta_depart_label": fmt_minutes_12h(depart_mins),
            "slack_mins": slack_mins,
            "schedule_status": sched_status,
            "site_maps_url": eng.build_maps_url([card["site"]], zone_cfg),
        })

        timeline.append({
            "stop_number": idx + 1,
            "site": card["site"],
            "is_current_site": card["is_current_site"],
            "is_start_anchor": card["is_start_anchor"],
            "drive_from_prev_mins": drive_mins,
            "distance_from_prev_mi": dist_mi,
            "eta_arrive_label": card["eta_arrive_label"],
            "stay_mins": card["stay_mins"],
            "eta_depart_label": card["eta_depart_label"],
            "open_count": card["open_count"],
            "p0_count": card["p0_count"],
            "p1_count": card["p1_count"],
            "meetup_label": card["earliest_meetup_label"],
            "schedule_status": sched_status,
            "slack_mins": slack_mins,
            "arrived_label": card["arrived_label"],
        })

        clock_mins = depart_mins
        prev_site_name = card["site"]

    # Dynamic Google Maps URL: origin from active geofence/current site if on-site
    active_with_addr = [c["site"] for c in ordered_active if c.get("address")]
    if cur_site and cur_site in active_with_addr and len(active_with_addr) >= 2:
        remaining_dests = [s for s in active_with_addr if s.lower() != cur_site.lower()]
        maps_url = eng.build_maps_url(remaining_dests, zone_cfg, origin_site=cur_site)
    else:
        maps_url = eng.build_maps_url(active_with_addr, zone_cfg)

    # Missed / Emerging Sites Radar
    radar_items: list[dict[str, Any]] = []
    baseline_tids = set(ov.get("morning_baseline_ticket_ids") or [])
    top_two = {c["site"].lower() for c in ordered_active[:2]}
    active_names = {c["site"].lower() for c in ordered_active}
    corridor_mi = float(routing_cfg.get("corridor_radius_miles", 3.0))

    anchor_ref_sites = [c["site"] for c in ordered_active[:2] if site_coords(c["site"], zone_cfg)]
    seen_radar: set[tuple[str, str]] = set()

    for sname, card in card_by_site.items():
        if card["is_completed"] or card["is_current_site"]:
            continue
        open_tix = [t for t in card.get("tickets", []) if not t.get("checked")]
        open_comms = [c for c in card.get("comms", []) if not c.get("checked")]

        # Nearest distance to current or next planned stop
        best_dist: float | None = None
        best_drive: int | None = None
        near_ref = ""
        sc = site_coords(sname, zone_cfg)
        if sc and anchor_ref_sites:
            for ref in anchor_ref_sites:
                if ref.lower() == sname.lower():
                    continue
                rc = site_coords(ref, zone_cfg)
                if rc:
                    d_mi = round(_haversine_miles(sc[0], sc[1], rc[0], rc[1]), 1)
                    if best_dist is None or d_mi < best_dist:
                        best_dist = d_mi
                        best_drive, _ = estimate_drive(ref, sname, zone_cfg, routing_cfg)
                        near_ref = ref

        # 1) Emerging since morning: new P0/P1 tickets or recent Teams mention
        new_hot = [
            t for t in open_tix
            if t.get("impact_tier") in ("P0", "P1")
            and baseline_tids
            and str(t.get("id")) not in baseline_tids
        ]
        if new_hot and (sname.lower(), "emerging") not in seen_radar:
            seen_radar.add((sname.lower(), "emerging"))
            radar_items.append({
                "site": sname,
                "category": "emerging",
                "badge": "NEW HOT",
                "reason": f"{len(new_hot)} new P0/P1 ticket(s) arrived since morning baseline.",
                "distance_mi": best_dist,
                "drive_mins": best_drive,
                "open_count": card["open_count"],
                "p0_count": card["p0_count"],
                "p1_count": card["p1_count"],
                "already_in_route": sname.lower() in active_names,
            })

        # 2) Nearby corridor school (within ~3 mi of current/next stop) not yet in top 2
        has_quick_or_aging = any(
            t.get("ready_to_close") or int(t.get("days_waiting") or 0) >= 2
            for t in open_tix
        )
        if (
            best_dist is not None
            and best_dist <= corridor_mi
            and sname.lower() not in top_two
            and (open_tix or open_comms)
            and (sname.lower(), "corridor") not in seen_radar
        ):
            seen_radar.add((sname.lower(), "corridor"))
            detail = "quick-win / aging items" if has_quick_or_aging else f"{len(open_tix)} open ticket(s)"
            radar_items.append({
                "site": sname,
                "category": "corridor",
                "badge": f"{best_dist} mi NEAR {near_ref.split()[0].upper()}",
                "reason": f"~{best_drive}m from {near_ref} ({detail}).",
                "distance_mi": best_dist,
                "drive_mins": best_drive,
                "open_count": card["open_count"],
                "p0_count": card["p0_count"],
                "p1_count": card["p1_count"],
                "already_in_route": sname.lower() in active_names,
            })

        # 3) Unassigned primary-zone site with 0 assigned-to-me tickets
        unassigned_tix = [t for t in open_tix if not t.get("assigned_to_me")]
        assigned_tix = [t for t in open_tix if t.get("assigned_to_me")]
        if (
            card.get("in_primary_zone")
            and unassigned_tix
            and not assigned_tix
            and sname.lower() not in top_two
            and (sname.lower(), "unassigned_zone") not in seen_radar
        ):
            seen_radar.add((sname.lower(), "unassigned_zone"))
            radar_items.append({
                "site": sname,
                "category": "unassigned_zone",
                "badge": "UNASSIGNED ZONE",
                "reason": f"{len(unassigned_tix)} unassigned primary-zone ticket(s) waiting for pickup.",
                "distance_mi": best_dist,
                "drive_mins": best_drive,
                "open_count": card["open_count"],
                "p0_count": card["p0_count"],
                "p1_count": card["p1_count"],
                "already_in_route": sname.lower() in active_names,
            })

    cat_order = {"emerging": 0, "corridor": 1, "unassigned_zone": 2}
    radar_items.sort(key=lambda r: (cat_order.get(r["category"], 9), -r["p0_count"], -r["p1_count"], r["distance_mi"] if r["distance_mi"] is not None else 999))

    # Build 70-site picker directory (Primary Zone first)
    all_sites_picker = []
    for sname, smeta in sites_cfg.items():
        if not isinstance(smeta, dict):
            continue
        card_ref = card_by_site.get(sname)
        all_sites_picker.append({
            "site": sname,
            "zone": str(smeta.get("zone") or ""),
            "in_primary_zone": bool(smeta.get("in_primary_zone", True)),
            "open_count": card_ref["open_count"] if card_ref else 0,
            "has_coords": smeta.get("lat") is not None and smeta.get("lon") is not None,
        })
    all_sites_picker.sort(key=lambda x: (0 if x["in_primary_zone"] else 1, -x["open_count"], x["site"]))

    # Final site_cards order keeps active stops first, then completed, then skipped (backward compatible)
    final_site_cards = ordered_active + completed_cards + skipped_cards
    active_cockpit_site = ordered_active[0]["site"] if ordered_active else (completed_cards[0]["site"] if completed_cards else "")

    return {
        "site_cards": final_site_cards,
        "route_order": active_with_addr,
        "google_maps_url": maps_url,
        "phase_d": {
            "active_site": active_cockpit_site,
            "on_site_geofence": bool(cur_site),
            "current_site": cur_site,
            "start_anchor": start_anchor,
            "meetups": anchors.get("meetups") or [],
            "timeline": timeline,
            "overall_schedule_status": overall_status,
            "schedule_alerts": schedule_alerts,
            "completed_sites": [
                {
                    "site": c["site"],
                    "completed_label": c["completed_label"] or "Done",
                    "total_count": c["total_count"],
                    "arrived_label": c["arrived_label"],
                }
                for c in completed_cards
            ],
            "skipped_sites": [
                {"site": c["site"], "open_count": c["open_count"], "p0_count": c["p0_count"]}
                for c in skipped_cards
            ],
            "radar": radar_items[:12],
            "general_comms": [c for c in general_comms if not c.get("checked")][:15],
            "all_sites_picker": all_sites_picker,
            "overrides": {
                "start_site": ov.get("start_site", ""),
                "pinned_times": ov.get("pinned_times", {}),
                "custom_order": ov.get("custom_order", []),
                "skipped_count": len(skipped_cards),
                "completed_count": len(completed_cards),
                "added_sites": ov.get("added_sites", []),
            },
        },
    }


def _resolve_known_site(site_query: str, zone_cfg: dict[str, Any]) -> str:
    q = str(site_query or "").strip()
    if not q:
        return ""
    sites = zone_cfg.get("sites") or {}
    if q in sites:
        return q
    for sname in sites:
        if sname.lower() == q.lower():
            return sname
    matched = eng.match_site(q, zone_cfg)
    return matched if matched and matched != "Unmapped / District" else q


def apply_route_override(profile_dir: pathlib.Path, payload: dict[str, Any]) -> dict[str, Any]:
    st = eng.load_state(profile_dir)
    zone_cfg = eng.load_zone_config(profile_dir)
    ov = ensure_route_overrides(st)
    action = str(payload.get("action") or "").strip().lower()
    raw_site = str(payload.get("site") or "").strip()
    site = _resolve_known_site(raw_site, zone_cfg) if raw_site else ""
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    if action == "reset":
        st["route_overrides"] = default_route_overrides()
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "reset"}

    if action == "clear_start":
        ov["start_site"] = ""
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "clear_start"}

    if action == "clear_current":
        st["current_site"] = ""
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "clear_current"}

    if not site:
        return {"ok": False, "error": f"Site is required for action '{action}'."}

    if action == "set_start":
        ov["start_site"] = site
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
        if site not in ov["added_sites"]:
            ov["added_sites"].append(site)
    elif action == "set_current":
        st["current_site"] = site
        ov["arrivals"].setdefault(site, now_iso)
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
    elif action == "pin_time":
        t_str = str(payload.get("time") or "").strip()
        if not t_str or parse_time_to_minutes(t_str) is None:
            return {"ok": False, "error": "Provide a valid time such as 10:30 or 1:15 PM."}
        ov["pinned_times"][site] = fmt_minutes_12h(parse_time_to_minutes(t_str) or 0)
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
    elif action == "unpin_time":
        ov["pinned_times"].pop(site, None)
    elif action == "add_site":
        if site not in ov["added_sites"]:
            ov["added_sites"].append(site)
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
    elif action == "remove_added":
        ov["added_sites"] = [s for s in ov["added_sites"] if s.lower() != site.lower()]
    elif action == "skip":
        if site not in ov["skipped_sites"]:
            ov["skipped_sites"].append(site)
        if st.get("current_site", "").lower() == site.lower():
            st["current_site"] = ""
        if ov.get("start_site", "").lower() == site.lower():
            ov["start_site"] = ""
    elif action == "unskip":
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
    elif action in ("move_up", "move_down", "bump_next"):
        plan = eng.build_daily_plan(profile_dir, safe_screen=True)
        order = [c["site"] for c in plan.get("site_cards", []) if c.get("has_active_work")]
        if site not in order:
            order.append(site)
        idx = order.index(site)
        if action == "move_up" and idx > 0:
            order[idx - 1], order[idx] = order[idx], order[idx - 1]
        elif action == "move_down" and idx < len(order) - 1:
            order[idx + 1], order[idx] = order[idx], order[idx + 1]
        elif action == "bump_next":
            order.remove(site)
            insert_pos = 1 if len(order) >= 1 else 0
            order.insert(insert_pos, site)
        ov["custom_order"] = order
        if site not in ov["added_sites"]:
            ov["added_sites"].append(site)
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
    elif action == "save_note":
        note = str(payload.get("note") or "").strip()[:280]
        if note:
            ov["site_notes"][site] = note
        else:
            ov["site_notes"].pop(site, None)
    elif action == "site_done":
        ov["completed_sites"][site] = now_iso
        ov["departures"][site] = now_iso
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        if st.get("current_site", "").lower() == site.lower():
            st["current_site"] = ""
        if ov.get("start_site", "").lower() == site.lower():
            ov["start_site"] = ""
    elif action == "site_reopen":
        ov["completed_sites"].pop(site, None)
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        if site not in ov["added_sites"]:
            ov["added_sites"].append(site)
    else:
        return {"ok": False, "error": f"Unknown route override action: {action}"}

    eng.save_state(profile_dir, st)
    return {"ok": True, "action": action, "site": site}
