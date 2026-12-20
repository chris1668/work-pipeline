"""Work Dispatch Engine: Field-zone triage, classroom-impact scoring, site route planning,
local Ollama reply/renewal drafting, and Safe-Screen PII guardrails."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import re
import threading
import urllib.parse
from typing import Any

from core import knowledge_mirror as km
from core import privacy_gate as pg
from core import provider_router as pr

_STATE_COND = threading.Condition()
_STATE_CHANGE_SEQ = 0


def notify_state_changed() -> int:
    """Wake any connected SSE listeners when dispatch state, geofence, or commitments mutate."""
    global _STATE_CHANGE_SEQ
    with _STATE_COND:
        _STATE_CHANGE_SEQ += 1
        _STATE_COND.notify_all()
        return _STATE_CHANGE_SEQ


def get_state_change_seq() -> int:
    with _STATE_COND:
        return _STATE_CHANGE_SEQ


def wait_for_state_change(last_seq: int, timeout_sec: float = 15.0) -> int:
    with _STATE_COND:
        if _STATE_CHANGE_SEQ == last_seq:
            _STATE_COND.wait(timeout=max(0.2, float(timeout_sec)))
        return _STATE_CHANGE_SEQ

P0_RULES = [
    ("Classroom display/projector down", r"\b(projector|display|miracast|screenbeam|smartboard|apple\s*tv).*(down|not\s*working|no\s*signal|broken|blank|won'?t\s*connect)"),
    ("Teacher/staff PC unusable", r"\b(won'?t\s*(turn\s*on|boot|power|login|sign\s*in)|dead\s*(laptop|pc|mac)|black\s*screen|bitlocker\s*recovery|locked\s*out|bsod|blue\s*screen)"),
    ("Classroom audio unusable", r"\b(audio|microphone|speaker|sound\s*system).*(down|dead|no\s*sound|not\s*working)"),
    ("Testing / Front office / Nurse blocked", r"\b(state\s*test|osaa|sbac|front\s*office|attendance|nurse|health\s*room).*(down|blocked|can'?t|urgent)"),
]

P1_RULES = [
    ("Prep period / today window", r"\b(prep\s*period|today\s*at|available\s*(at|between)|before\s*lunch|after\s*school)\b"),
    ("Active user reply / follow-up", r"\b(replied|waiting\s*on\s*tech|customer\s*responded|follow\s*up)\b"),
    ("Shared printer / copier down", r"\b(main\s*office|workroom|staff\s*room|wing).*(printer|copier).*(down|offline|jam|error)"),
    ("Teammate escalation", r"\b(ooo|out\s*of\s*office|can\s*you\s*cover|handoff|escalation)\b"),
]

P3_RULES = [
    ("Ready to close / confirmed fixed", r"\b(thank\s*you|thanks.*works|working\s*now|all\s*set|resolved|please\s*close)\b"),
    ("Waiting on user", r"\b(pending|waiting\s*on\s*(user|customer|requester))\b"),
]


# Phase A patterns (generic, zero org-specific strings)
TICKET_ID_RE = re.compile(
    r"(?:/tickets/(\d{3,8})\b|\b(?:INC|SR|REQ|TCK|CHG|PRB)[-\s]?(\d{3,8})\b|\bticket\s*#?\s*(\d{3,8})\b|#(\d{4,8})\b)",
    re.I,
)
FRESHSERVICE_MAIL_RE = re.compile(
    r"\b(freshservice|ticket\s*#|service\s+request|new\s+ticket|ticket\s+assigned|ticket\s+updated|requester\s+replied|agent\s+replied|helpdesk|support\s+portal)\b",
    re.I,
)
REQUESTER_REPLY_RE = re.compile(
    r"\b(replied|responded|commented|new\s+reply|customer\s+replied|requester\s+replied|prep\s+period|available\s+at)\b",
    re.I,
)
CHROMEBOOK_RE = re.compile(r"\b(chromebook|chrome\s*book|student\s+cb|cb\s+repair|loaner\s+cb)\b", re.I)
CHROMEBOOK_SYMPTOM_RE = re.compile(
    r"\b(repair|screen|cracked|broken|shattered|key(?:board)?|hinge|touchpad|trackpad|charge|charging|charger|battery|powerwash|usb-?c|headphone\s+jack|camera|mic|won'?t\s+turn\s+on|won'?t\s+boot|dead|damage|damaged|swap|loaner)\b",
    re.I,
)
CHROMEBOOK_ESCALATE_RE = re.compile(
    r"\b(out\s+of\s+(?:devices?|chromebooks?|loaners?|spares?)|no\s+(?:more\s+)?(?:devices?|chromebooks?|loaners?|spares?)|zero\s+(?:loaners?|spares?)|cart\s+(?:down|empty|broken|not\s+charging|power)|whole\s+class|entire\s+class|multiple\s+students|testing\s+(?:blocked|today|now)|state\s+test|sbac|elpa|teacher|staff|front\s+office|nurse|principal|projector|miracast|display)\b",
    re.I,
)
SUMMER_PROJECT_RE = re.compile(
    r"\b(summer|refresh|deployment|reimage|re-image|lab\s+setup|cart\s+prep|inventory|lifecycle|new\s+staff\s+setup|projector\s+install|classroom\s+move|imaging)\b",
    re.I,
)
TERMINAL_TICKET_STATUS_RE = re.compile(
    r"^\s*(?:resolved|closed|cancelled|canceled|completed|archived|deleted)\b|\bstatus\s*[:=]\s*(?:resolved|closed|cancelled|canceled|completed)\b",
    re.I,
)
SUPPLY_DELIVERY_RE = re.compile(
    r"(?:#delivery\b|\b(?:placed\s+on\s+the\s+sds|on\s+the\s+sds|sds\s+(?:shelf|staging|rack)|"
    r"ready\s+for\s+delivery|staged\s+for\s+delivery|waiting\s+for\s+delivery|"
    r"supply\s+request|equipment\s+(?:delivery|drop-?off|request)|"
    r"deliver(?:y\s+of)?\s+(?:new\s+|replacement\s+|spare\s+)?(?:adapter|cable|charger|dock|monitor|keyboard|mouse|headset|stylus|stand|power\s+cord))\b)",
    re.I,
)
ACTIVE_OUTAGE_EMERGENCY_RE = re.compile(
    r"\b(malware|virus|ransomware|phish|quarantine|bitlocker\s+recovery|wi-?fi\s+down|ap\s+down|switch\s+down|network\s+down|no\s+internet|cannot\s+teach|whole\s+class\s+blocked)\b",
    re.I,
)


def is_terminal_ticket_status(status: Any) -> bool:
    return bool(TERMINAL_TICKET_STATUS_RE.search(str(status or "").strip()))


def dispatch_dir(profile_dir: pathlib.Path) -> pathlib.Path:
    d = profile_dir / "work_dispatch"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_zone_config(profile_dir: pathlib.Path) -> dict[str, Any]:
    p = dispatch_dir(profile_dir) / "zone_config.json"
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}


def local_override_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return dispatch_dir(profile_dir) / "local_override.json"


def load_local_override(profile_dir: pathlib.Path) -> dict[str, Any]:
    p = local_override_path(profile_dir)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def save_local_override(profile_dir: pathlib.Path, data: dict[str, Any]) -> pathlib.Path:
    p = local_override_path(profile_dir)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return p


def is_summer_project_mode(state: dict[str, Any], zone_cfg: dict[str, Any], local_ov: dict[str, Any] | None = None) -> bool:
    if state.get("summer_project_mode") is not None:
        return bool(state.get("summer_project_mode"))
    if local_ov and local_ov.get("summer_project_mode") is not None:
        return bool(local_ov.get("summer_project_mode"))
    return bool(zone_cfg.get("summer_project_mode", False))


def set_summer_project_mode(profile_dir: pathlib.Path, enabled: bool) -> dict[str, Any]:
    st = load_state(profile_dir)
    st["summer_project_mode"] = bool(enabled)
    save_state(profile_dir, st)
    return {"ok": True, "summer_project_mode": bool(enabled)}


def load_org_config(profile_dir: pathlib.Path) -> dict[str, Any]:
    p = profile_dir / "org_context.json"
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}


def state_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return dispatch_dir(profile_dir) / "daily_state.json"


def _default_state() -> dict[str, Any]:
    return {
        "date": datetime.date.today().isoformat(),
        "updated_at": "",
        "current_site": "",
        "safe_screen": True,
        "summer_project_mode": None,
        "tickets": [],
        "closed_ticket_ids": [],
        "comms_tasks": [],
        "meetings": [],
        "outage_alerts": [],
        "checked_ids": [],
        "second_brain_notes": [],
        "tabs_health": {},
        "teams_thread_hashes": {},
        "route_signals": [],
        "route_overrides": {},
    }


def load_state(profile_dir: pathlib.Path) -> dict[str, Any]:
    p = state_path(profile_dir)
    if not p.exists():
        return _default_state()
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        base = _default_state()
        base.update(data)
        return base
    except Exception:
        return _default_state()


def save_state(profile_dir: pathlib.Path, state: dict[str, Any]) -> None:
    state["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    p = state_path(profile_dir)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(p)
    notify_state_changed()


def clear_daily_session(profile_dir: pathlib.Path) -> dict[str, Any]:
    st = _default_state()
    save_state(profile_dir, st)
    return st


def safe_scrub(text: str, profile_dir: pathlib.Path) -> str:
    if not text:
        return ""
    rep = pg.scan_and_sanitize(text, profile_dir, audience="external")
    out = rep.sanitized_text
    out = re.sub(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[EMAIL]", out)
    out = re.sub(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b", "[PHONE]", out)
    out = re.sub(r"(?i)\b(?:student\s*id|ssid)\s*[:#-]?\s*\d{5,10}\b", "[STUDENT_ID]", out)
    return out.strip()


def match_site(text: str, zone_cfg: dict[str, Any]) -> str:
    low = (text or "").lower()
    for site_name, info in zone_cfg.get("sites", {}).items():
        if site_name.lower() in low:
            return site_name
        for alias in info.get("aliases", []):
            if alias and re.search(rf"\b{re.escape(alias.lower())}\b", low):
                return site_name
    return "Unmapped / District"


def is_in_zone(ticket: dict[str, Any], zone_cfg: dict[str, Any]) -> bool:
    grp = str(ticket.get("group") or "").lower()
    assignee = str(ticket.get("assignee") or "").lower()
    for me in zone_cfg.get("assigned_tech_names", []):
        if me.lower() in assignee:
            return True
    for g in zone_cfg.get("freshservice_group_matches", []):
        if g.lower() in grp:
            return True
    matched = match_site(f"{ticket.get('site', '')} {ticket.get('subject', '')}", zone_cfg)
    if matched != "Unmapped / District":
        site_meta = (zone_cfg.get("sites") or {}).get(matched) or {}
        if site_meta.get("in_primary_zone", True):
            return True
    return False


def is_assigned_to_me(ticket: dict[str, Any], zone_cfg: dict[str, Any]) -> bool:
    assignee = str(ticket.get("assignee") or "").lower()
    return any(me.lower() in assignee for me in zone_cfg.get("assigned_tech_names", []))


def _norm_ticket_id(val: Any) -> str:
    """Normalize ticket IDs ('#001234', 'INC-1234', 'SR-001234', '1234') to canonical digits."""
    s = str(val or "").strip()
    if not s:
        return ""
    s = re.sub(r"^(?:#|(?:INC|SR|REQ|TCK|CHG|PRB)[-\s]?)+", "", s, flags=re.I).strip()
    return s.lstrip("0") or s


def extract_ticket_ref(text: str) -> str:
    if not text:
        return ""
    m = TICKET_ID_RE.search(text)
    if not m:
        return ""
    for grp in m.groups():
        if grp:
            return grp.lstrip("0") or grp
    return ""


def _norm_subject_key(text: str) -> str:
    s = re.sub(r"\b(re|fwd|fw)\s*:", " ", str(text or ""), flags=re.I)
    s = re.sub(r"\[[^\]]*ticket[^\]]*\]", " ", s, flags=re.I)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return s[:64]


_TOPIC_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "have", "has", "was", "are", "not",
    "can", "you", "could", "please", "need", "help", "check", "look", "into", "ticket", "tickets",
    "issue", "issues", "problem", "follow", "followup", "update", "replied", "reply", "new",
    "assigned", "open", "pending", "waiting", "user", "staff", "teacher", "school", "elementary",
    "middle", "high", "campus", "building", "room", "office", "desk", "coordinator", "support",
    "team", "zone", "morning", "today", "tomorrow", "freshservice", "outlook", "teams", "still",
    "needs", "remaining", "left", "also", "just", "here", "there", "about", "into", "over",
}

_DISTINCT_NON_TICKET_COMMS_RE = re.compile(
    r"\b(kb|knowledge\s+base|solutions?\s+(?:article|review)|review\s+due|"
    r"ooo|out\s+of\s+office|coverage\s+swap|phone\s+duty|phones?\s+(?:this|next)\s+week|"
    r"check-?in\s+(?:schedule|meeting)|walkthrough|prep\s+check-?in)\b",
    re.I,
)


def _topic_tokens(text: str, site_name: str = "") -> set[str]:
    """Extract normalized meaningful topic tokens (excluding generic stopwords and site-name words)."""
    site_words = {
        w for w in re.split(r"[^a-z0-9]+", (site_name or "").lower()) if len(w) >= 2
    }
    toks = set()
    for w in re.split(r"[^a-z0-9]+", (text or "").lower()):
        if len(w) < 3 or w in _TOPIC_STOPWORDS or w in site_words:
            continue
        toks.add(w)
    return toks


def is_teams_item_allowed(
    title: str,
    url: str,
    is_pinned: bool,
    is_dm: bool,
    zone_cfg: dict[str, Any],
    summer_mode: bool = False,
) -> tuple[bool, str]:
    tf = zone_cfg.get("teams_filter") or {}
    if not tf.get("enabled", True):
        return True, "filter_disabled"

    low = f"{title or ''} {url or ''}".lower()
    muted = [str(m).lower().strip() for m in (tf.get("muted_channels") or []) if str(m).strip()]
    if muted and not is_pinned and any(m in low for m in muted):
        return False, "muted_channel"

    if tf.get("allow_pinned", True) and is_pinned:
        return True, "pinned"
    if tf.get("allow_dms", True) and is_dm:
        return True, "dm"

    allowed = [str(a).lower().strip() for a in (tf.get("allowed_channels") or ["support", "general"]) if str(a).strip()]
    if any(a in low for a in allowed):
        return True, "allowed_channel"

    if summer_mode:
        summer_ch = [
            str(s).lower().strip()
            for s in (tf.get("summer_project_channels") or ["summer", "project", "refresh", "deployment", "reimage", "inventory", "cart"])
            if str(s).strip()
        ]
        if any(s in low for s in summer_ch):
            return True, "summer_project_channel"

    return False, "filtered_channel"


def score_ticket_impact(
    ticket: dict[str, Any],
    zone_cfg: dict[str, Any],
    summer_mode: bool = False,
) -> dict[str, Any]:
    blob = f"{ticket.get('subject', '')} {ticket.get('snippet', '')} {ticket.get('internal_notes', '')} {ticket.get('status', '')}"
    reasons: list[str] = []
    tier = "P2"
    score = 50
    deprioritized = False

    stale_days = int(ticket.get("days_waiting") or 0)
    stale_thresh = int(zone_cfg.get("stale_waiting_days") or 3)
    cb_stale_days = int(zone_cfg.get("chromebook_stale_days") or 5)
    cb_deprio_on = bool(zone_cfg.get("chromebook_deprioritize_enabled", True))

    is_cb_repair = bool(CHROMEBOOK_RE.search(blob) and CHROMEBOOK_SYMPTOM_RE.search(blob))
    is_cb_escalate = bool(CHROMEBOOK_ESCALATE_RE.search(blob))
    is_summer_proj = bool(summer_mode and SUMMER_PROJECT_RE.search(blob))
    is_supply_delivery = bool(SUPPLY_DELIVERY_RE.search(blob) and not ACTIVE_OUTAGE_EMERGENCY_RE.search(blob))

    if is_supply_delivery:
        tier = "P2"
        score = 48
        reasons.append("Staged supply / equipment delivery (logistics)")
    elif is_summer_proj:
        tier = "P1"
        score = max(score, 80)
        reasons.append("Summer Project Mode priority")
    elif cb_deprio_on and is_cb_repair and not is_cb_escalate:
        if stale_days >= cb_stale_days:
            tier = "P2"
            score = max(score, 55)
            reasons.append(f"Stale Chromebook repair ({stale_days}d >= {cb_stale_days}d)")
        else:
            tier = "P3"
            score = 30
            deprioritized = True
            reasons.append("Chromebook repair (deprioritized batch)")
    else:
        for label, pat in P0_RULES:
            if re.search(pat, blob, re.I):
                tier = "P0"
                score = max(score, 100)
                reasons.append(label)

        if is_cb_repair and is_cb_escalate and tier != "P0":
            tier = "P1"
            score = max(score, 85)
            reasons.append("Chromebook pool depleted / urgent escalation")

        if tier != "P0":
            for label, pat in P1_RULES:
                if re.search(pat, blob, re.I):
                    tier = "P1"
                    score = max(score, 80)
                    reasons.append(label)

    ready_to_close = False
    for label, pat in P3_RULES:
        if re.search(pat, blob, re.I):
            ready_to_close = True
            if tier == "P2":
                tier = "P3"
                score = 25
            reasons.append(label)
    if stale_days >= stale_thresh and "waiting" in str(ticket.get("status") or "").lower():
        ready_to_close = True
        reasons.append(f"Waiting on user ({stale_days}d)")
        if tier == "P2":
            tier = "P3"
            score = 20

    if not deprioritized and not is_supply_delivery and str(ticket.get("priority") or "").lower() in {"urgent", "high"} and tier == "P2":
        tier = "P1"
        score = max(score, 75)
        reasons.append(f"Stated priority: {ticket.get('priority')}")

    gear: list[str] = []
    prep: list[str] = []
    for rule in zone_cfg.get("gear_rules", []):
        if re.search(rule["pattern"], blob, re.I):
            gear.append(rule["gear"])
            if rule.get("prep"):
                prep.append(rule["prep"])

    return {
        "impact_tier": tier,
        "impact_score": score,
        "impact_reasons": list(dict.fromkeys(reasons)) or ["Standard field support"],
        "deprioritized": deprioritized,
        "ready_to_close": ready_to_close,
        "gear": list(dict.fromkeys(gear)),
        "prep": list(dict.fromkeys(prep)),
    }


def _extract_json_array(raw: str) -> list[dict[str, Any]]:
    if not raw:
        return []
    m = re.search(r"\[.*\]", raw, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _fallback_teams_tasks(thread: dict[str, Any], zone_cfg: dict[str, Any], existing_ticket_ids: set[str] | None = None) -> list[dict[str, Any]]:
    from modules.work_dispatch import phase_d as _pd

    chat_title = str(thread.get("chat_title") or "Teams Chat")
    msgs = thread.get("messages") or []
    t_id_set = existing_ticket_ids or set()
    action_re = re.compile(
        r"\b(review|kb|article|due|renew|ooo|out of office|ticket|inc-\d+|sr-\d+|req-\d+|remaining|still need|left to|can someone|could you|please check|follow up|cover|task|assign)\b",
        re.I,
    )
    closed_chatter_re = re.compile(
        r"\b(ticket\s*#?\s*\d+.*(?:closed|resolved|completed|done)|(?:closed|resolved)\s+(?:ticket\s*#?\s*)?\d+)\b",
        re.I,
    )
    out: list[dict[str, Any]] = []
    for _idx, m in enumerate(msgs[-15:]):
        txt = str(m.get("text") or "").strip()
        reacts = m.get("reactions") or []
        links = m.get("links") or []
        if not txt or closed_chatter_re.search(txt):
            continue
        # Skip pure morning start-site / mobility status chatter when there's no KB/OOO/follow-up ask
        is_start_or_mob = bool(
            _pd.extract_start_site_from_text(txt, zone_cfg)
            or _pd.extract_live_mobility_from_text(txt, zone_cfg)[1]
            or _pd.SHORT_THREAD_REPLY_START_RE.search(txt)
        )
        if is_start_or_mob and not _DISTINCT_NON_TICKET_COMMS_RE.search(txt):
            continue
        tref = _norm_ticket_id(extract_ticket_ref(txt))
        if tref and tref in t_id_set and not _DISTINCT_NON_TICKET_COMMS_RE.search(txt):
            continue
        if action_re.search(txt) or reacts or any("freshservice" in str(l.get("href", "")).lower() for l in links):
            slug = hashlib.sha1(f"{chat_title}|{txt[:80]}".encode("utf-8", "ignore")).hexdigest()[:10]
            note = f"Reactions: {', '.join(reacts)}" if reacts else ""
            out.append({
                "id": f"teams-adhoc-{slug}",
                "source": f"teams:{chat_title[:24]}",
                "author": str(m.get("author") or "").strip(),
                "title": txt[:110],
                "snippet": f"{note} | {txt[:220]}".strip(" |"),
                "url": links[0]["href"] if links else str(thread.get("url") or ""),
                "links": links[:6],
                "site": match_site(txt, zone_cfg),
                "ticket_ref": tref,
                "urgency": "P1",
            })
    return out[-6:]


def extract_teams_tasks_local(
    profile_dir: pathlib.Path,
    thread: dict[str, Any],
    zone_cfg: dict[str, Any],
    existing_ticket_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    org_cfg = load_org_config(profile_dir)
    chat_title = str(thread.get("chat_title") or "Teams Chat")
    msgs = thread.get("messages") or []
    fb = str(thread.get("fallback_text") or "").strip()
    if not msgs and not fb:
        return []

    my_names = ", ".join(zone_cfg.get("assigned_tech_names", ["Alex Tech"]))
    lines = []
    all_links: list[dict[str, str]] = []
    for m in msgs[-25:]:
        author = m.get("author") or "Participant"
        tm = m.get("time") or ""
        txt = str(m.get("text") or "").strip()
        reacts = m.get("reactions") or []
        links = m.get("links") or []
        all_links.extend(links)
        l_str = " | Links: " + ", ".join(f"{l.get('text','link')} ({l.get('href','')})" for l in links[:4]) if links else ""
        r_str = " | Reactions: " + ", ".join(reacts) if reacts else ""
        lines.append(f"[{tm}] {author}: {txt}{r_str}{l_str}")

    raw_transcript = "\n".join(lines) if lines else fb[:4500]
    # Strictly privacy-wall local Ollama extraction via reversible PII tokenization
    scrubbed_transcript, pii_vault = pg.reversible_scrub(raw_transcript, profile_dir)
    scrubbed_names, names_vault = pg.reversible_scrub(my_names, profile_dir)
    merged_vault = {**names_vault, **pii_vault}

    sys_prompt = (
        "You extract ONLY open, actionable ad-hoc tasks for an IT field technician from a Microsoft Teams chat. "
        "Track teammate or coordinator requests (KB reviews, OOO handoffs, phone coverage, scheduled meetings), "
        "pay close attention to partial progress (example: 4 KB articles requested, tech did 1 so 3 remain), "
        "and treat the tech's reply or emoji reaction (thumbs up, checkmark, eyes) as an acknowledged task to track. "
        "Do NOT create tasks for individual Freshservice tickets already tracked by ticket ID unless there is a separate non-ticket request, "
        "and do NOT extract morning start-location announcements ('starting at...', 'heading to...', 'on my way'), casual chat, or closed/completed items. "
        "Preserve any <SITE_GATE_NN>, <PERSON_NN>, or <ROOM_NN> placeholders verbatim. "
        "Return ONLY a valid JSON array (no markdown fences) of objects with keys: "
        "id (short lowercase slug), title (concise actionable task including remaining count if partial), "
        "snippet (brief context/progress), urgency (P0, P1, or P2), site (site placeholder or empty), "
        "urls (array of relevant URLs from the chat)."
    )
    user_prompt = f"Technician names: {scrubbed_names}\nTeams Chat: {chat_title}\n\nMessages:\n{scrubbed_transcript}"

    extracted: list[dict[str, Any]] = []
    try:
        raw = pr.generate_local_ollama(org_cfg, sys_prompt, user_prompt)
        parsed = _extract_json_array(raw)
        for item in parsed[:8]:
            raw_title = str(item.get("title") or "").strip()
            if not raw_title:
                continue
            title = pg.reversible_rehydrate(raw_title, merged_vault, fail_closed=False)
            snippet_val = pg.reversible_rehydrate(str(item.get("snippet") or ""), merged_vault, fail_closed=False)
            site_val = pg.reversible_rehydrate(str(item.get("site") or ""), merged_vault, fail_closed=False)
            slug_base = re.sub(r"[^a-z0-9]+", "-", str(item.get("id") or title).lower()).strip("-")[:32]
            urls = [str(u) for u in (item.get("urls") or []) if isinstance(u, str) and u.startswith("http")]
            link_objs = [{"text": u.split("/")[-1][:40] or "Open link", "href": u} for u in urls[:6]]
            if not link_objs and all_links:
                for l in all_links:
                    if "freshservice" in l.get("href", "").lower() and l not in link_objs:
                        link_objs.append(l)
                        if len(link_objs) >= 6:
                            break
            tref = _norm_ticket_id(extract_ticket_ref(f"{title} {snippet_val} {' '.join(urls)}"))
            extracted.append({
                "id": f"teams-adhoc-{slug_base or 'task'}",
                "source": f"teams:{chat_title[:24]}",
                "title": title[:130],
                "snippet": snippet_val[:300],
                "url": link_objs[0]["href"] if link_objs else str(thread.get("url") or ""),
                "links": link_objs,
                "site": site_val or match_site(f"{title} {snippet_val}", zone_cfg),
                "ticket_ref": tref,
                "urgency": str(item.get("urgency") or "P1").upper(),
            })
    except Exception:
        extracted = []

    if not extracted:
        extracted = _fallback_teams_tasks(thread, zone_cfg, existing_ticket_ids=existing_ticket_ids)
    return extracted


def ingest_payload(profile_dir: pathlib.Path, payload: dict[str, Any]) -> dict[str, Any]:
    st = load_state(profile_dir)
    zone_cfg = load_zone_config(profile_dir)
    local_ov = load_local_override(profile_dir)
    summer_mode = is_summer_project_mode(st, zone_cfg, local_ov)
    tab_id = str(payload.get("tab_id") or "manual")
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    st.setdefault("tabs_health", {})[tab_id] = {
        "last_sync": now_iso,
        "status": "needs_login" if payload.get("needs_login") else "ok",
        "needs_login": bool(payload.get("needs_login")),
        "url": str(payload.get("url") or ""),
        "item_count": 0,
    }

    if payload.get("needs_login"):
        save_state(profile_dir, st)
        return {"ok": True, "needs_login": True, "tab_id": tab_id}

    counts = {"tickets": 0, "comms": 0, "meetings": 0, "alerts": 0, "kb_docs": 0, "teams_skipped": 0, "route_signals": 0}

    if "tickets" in payload and isinstance(payload["tickets"], list):
        try:
            from modules.work_dispatch import phase_c as _pc
            _pc.record_metrics_tickets(profile_dir, payload["tickets"], zone_cfg=zone_cfg, source_tag=tab_id)
        except Exception:
            pass
        by_id = {
            str(t.get("id")): t
            for t in st.get("tickets", [])
            if t.get("id") and not is_terminal_ticket_status(t.get("status"))
        }
        src_view_url = str(payload.get("source_view_url") or "").strip()
        is_full_snap = bool(payload.get("full_list_snapshot", False))
        seen_in_snapshot: set[str] = set()
        closed_ids = [_norm_ticket_id(x) for x in (st.get("closed_ticket_ids") or []) if _norm_ticket_id(x)]
        closed_set = set(closed_ids)
        pruned_cnt = 0

        for raw in payload["tickets"]:
            tid = str(raw.get("id") or "").strip()
            if not tid:
                continue
            tid_norm = _norm_ticket_id(tid)
            raw_status = str(raw.get("status") or "Open")
            if is_terminal_ticket_status(raw_status):
                if tid_norm and tid_norm not in closed_set:
                    closed_set.add(tid_norm)
                    closed_ids.append(tid_norm)
                if tid in by_id:
                    by_id.pop(tid, None)
                    pruned_cnt += 1
                continue
            if tid_norm in closed_set:
                closed_set.discard(tid_norm)
                closed_ids = [x for x in closed_ids if x != tid_norm]
            seen_in_snapshot.add(tid)
            if not is_in_zone(raw, zone_cfg) and tid not in by_id:
                continue
            prev_t = by_id.get(tid) or {}
            merged_notes = str(raw.get("internal_notes") or prev_t.get("internal_notes") or "")[:1200]
            merged_snip = str(raw.get("snippet") or prev_t.get("snippet") or "")[:500]
            raw_for_score = {**prev_t, **raw, "snippet": merged_snip, "internal_notes": merged_notes}
            site = raw.get("site") or prev_t.get("site") or match_site(
                f"{raw_for_score.get('subject', '')} {merged_snip} {merged_notes}",
                zone_cfg,
            )
            scored = score_ticket_impact(raw_for_score, zone_cfg, summer_mode=summer_mode)
            by_id[tid] = {
                "id": tid,
                "url": str(raw.get("url") or prev_t.get("url") or ""),
                "subject": str(raw.get("subject") or prev_t.get("subject") or f"Ticket #{tid}"),
                "snippet": merged_snip,
                "internal_notes": merged_notes,
                "site": site,
                "room": str(raw.get("room") or prev_t.get("room") or ""),
                "group": str(raw.get("group") or prev_t.get("group") or zone_cfg.get("zone_name", "Field Zone")),
                "assignee": str(raw.get("assignee") or prev_t.get("assignee") or "Unassigned"),
                "assigned_to_me": is_assigned_to_me(raw_for_score, zone_cfg),
                "status": raw_status,
                "priority": str(raw.get("priority") or prev_t.get("priority") or "Medium"),
                "days_waiting": int(raw.get("days_waiting") if raw.get("days_waiting") is not None else (prev_t.get("days_waiting") or 0)),
                "source_view_url": src_view_url or str(prev_t.get("source_view_url") or ""),
                "created_at": str(raw.get("created_at") or prev_t.get("created_at") or ""),
                "updated_at": str(raw.get("updated_at") or prev_t.get("updated_at") or ""),
                "last_activity_at": str(raw.get("last_activity_at") or prev_t.get("last_activity_at") or ""),
                "last_touched_by_me": bool(raw.get("last_touched_by_me", prev_t.get("last_touched_by_me", False))),
                "self_commented": bool(raw.get("self_commented", prev_t.get("self_commented", False))),
                **scored,
                "first_seen_at": prev_t.get("first_seen_at") or now_iso,
                "seen_at": now_iso,
            }
            counts["tickets"] += 1

        if is_full_snap and src_view_url:
            for existing_id in list(by_id.keys()):
                if existing_id not in seen_in_snapshot and by_id[existing_id].get("source_view_url") == src_view_url:
                    by_id.pop(existing_id, None)
                    pruned_cnt += 1
        counts["tickets_pruned"] = pruned_cnt
        st["tickets"] = list(by_id.values())
        st["closed_ticket_ids"] = closed_ids[-250:]

    if "comms_tasks" in payload and isinstance(payload["comms_tasks"], list):
        checked_set = set(st.get("checked_ids", []))
        incoming_ids = {str(raw.get("id") or "").strip() for raw in payload["comms_tasks"] if str(raw.get("id") or "").strip()}
        by_id = {}
        for c in st.get("comms_tasks", []):
            cid = str(c.get("id") or "")
            if not cid:
                continue
            # Retire stale unchecked browser-snapshot rows when a fresh Outlook/Teams snapshot replaces them
            if f"comms:{cid}" not in checked_set and cid not in incoming_ids and not payload.get("append_comms"):
                if tab_id == "outlook_web" and cid.startswith("mail-"):
                    continue
                if tab_id == "teams_web" and cid.startswith("teams-unread-"):
                    continue
            by_id[cid] = c
        for raw in payload["comms_tasks"]:
            cid = str(raw.get("id") or "").strip()
            if not cid:
                continue
            src_kind = str(raw.get("source") or "teams")
            title_txt = str(raw.get("title") or "Follow-up task")
            snip_txt = str(raw.get("snippet") or "")[:360]
            url_txt = str(raw.get("url") or "")
            tref = _norm_ticket_id(str(raw.get("ticket_ref") or "").strip() or extract_ticket_ref(f"{title_txt} {snip_txt} {url_txt}"))
            by_id[cid] = {
                "id": cid,
                "source": src_kind,
                "author": str(raw.get("author") or "").strip(),
                "title": title_txt,
                "snippet": snip_txt,
                "url": url_txt,
                "site": raw.get("site") or match_site(f"{title_txt} {snip_txt}", zone_cfg),
                "urgency": str(raw.get("urgency") or "P1"),
                "channel_name": str(raw.get("channel_name") or ""),
                "is_pinned": bool(raw.get("is_pinned", False)),
                "is_dm": bool(raw.get("is_dm", False)),
                "chat_kind": str(raw.get("chat_kind") or ""),
                "ticket_ref": tref,
                "is_ticket_email": bool(
                    raw.get("is_ticket_email")
                    or (src_kind == "outlook" and (bool(tref) or bool(FRESHSERVICE_MAIL_RE.search(f"{title_txt} {snip_txt}"))))
                ),
                "seen_at": now_iso,
            }
            counts["comms"] += 1
        st["comms_tasks"] = list(by_id.values())

    if "teams_thread" in payload and isinstance(payload["teams_thread"], dict):
        th = payload["teams_thread"]
        th_title = str(th.get("chat_title") or "default")
        th_url = str(th.get("url") or "")
        th_pinned = bool(th.get("is_pinned", False))
        th_dm = bool(th.get("is_dm", False))
        allowed, _reason = is_teams_item_allowed(th_title, th_url, th_pinned, th_dm, zone_cfg, summer_mode=summer_mode)
        if not allowed:
            counts["teams_skipped"] += 1
        else:
            # Phase D: deterministically capture start-of-day & timed meetup anchors from thread messages
            try:
                from modules.work_dispatch import phase_d as _pd
                sigs = _pd.capture_teams_thread_signals(st, th, zone_cfg, now_iso, profile_dir=profile_dir)
                counts["route_signals"] = len(sigs)
            except Exception:
                pass

            chat_key = re.sub(r"[^a-z0-9]+", "-", th_title.lower()).strip("-") or "default"
            sig_blob = json.dumps(
                {"m": th.get("messages") or [], "f": (th.get("fallback_text") or "")[-1200:]},
                sort_keys=True,
            )
            h_now = hashlib.sha256(sig_blob.encode("utf-8", "ignore")).hexdigest()[:16]
            hashes = st.setdefault("teams_thread_hashes", {})
            if hashes.get(chat_key) != h_now:
                existing_tids = {
                    _norm_ticket_id(t.get("id"))
                    for t in (st.get("tickets") or [])
                    if t.get("id") and not is_terminal_ticket_status(t.get("status"))
                } | {
                    _norm_ticket_id(x) for x in (st.get("closed_ticket_ids") or []) if _norm_ticket_id(x)
                }
                adhoc = extract_teams_tasks_local(profile_dir, th, zone_cfg, existing_ticket_ids=existing_tids)
                checked_set = set(st.get("checked_ids", []))
                # Retire stale unchecked ad-hoc & unread-snippet items from this same Teams thread so duplicates don't pile up
                by_id = {}
                for c in st.get("comms_tasks", []):
                    cid = str(c.get("id") or "")
                    if not cid:
                        continue
                    same_thread = (
                        (cid.startswith("teams-adhoc-") or cid.startswith("teams-unread-"))
                        and str(c.get("channel_name") or "").lower() == th_title.lower()
                        and f"comms:{cid}" not in checked_set
                    )
                    if not same_thread:
                        by_id[cid] = c
                for item in adhoc:
                    item["seen_at"] = now_iso
                    item["channel_name"] = th_title
                    item["is_pinned"] = th_pinned
                    item["is_dm"] = th_dm
                    item["chat_kind"] = str(th.get("chat_kind") or ("dm" if th_dm else "channel"))
                    by_id[item["id"]] = item
                    counts["comms"] += 1
                st["comms_tasks"] = list(by_id.values())
                hashes[chat_key] = h_now

    if "meetings" in payload and isinstance(payload["meetings"], list):
        st["meetings"] = payload["meetings"]
        counts["meetings"] = len(payload["meetings"])

    if "outage_alerts" in payload and isinstance(payload["outage_alerts"], list):
        st["outage_alerts"] = payload["outage_alerts"]
        counts["alerts"] = len(payload["outage_alerts"])

    if "kb_docs" in payload and isinstance(payload["kb_docs"], list):
        for doc in payload["kb_docs"]:
            km.upsert_doc(
                profile_dir,
                source_type=str(doc.get("source_type") or "freshservice_external"),
                doc_id=str(doc.get("doc_id") or ""),
                title=str(doc.get("title") or "Untitled"),
                content=str(doc.get("content") or ""),
                url=str(doc.get("url") or ""),
                folder=str(doc.get("folder") or ""),
                audience=str(doc.get("audience") or ""),
                review_due=str(doc.get("review_due") or ""),
                last_updated=str(doc.get("last_updated") or ""),
                tags=doc.get("tags") or [],
            )
            counts["kb_docs"] += 1

    if "pd_sync" in payload and isinstance(payload["pd_sync"], dict):
        try:
            from modules.work_dispatch import phase_c as _pc
            _pc.ingest_pd_tab(profile_dir, payload["pd_sync"])
            counts["pd_docs"] = 1
        except Exception:
            pass

    st["tabs_health"][tab_id]["item_count"] = sum(v for k, v in counts.items() if k != "teams_skipped")
    save_state(profile_dir, st)
    return {"ok": True, "ingested": counts, "tab_id": tab_id}


def toggle_checked(profile_dir: pathlib.Path, item_id: str, done: bool | None = None) -> dict[str, Any]:
    st = load_state(profile_dir)
    checked = set(st.get("checked_ids", []))
    if done is None:
        if item_id in checked:
            checked.remove(item_id)
            state_now = False
        else:
            checked.add(item_id)
            state_now = True
    elif done:
        checked.add(item_id)
        state_now = True
    else:
        checked.discard(item_id)
        state_now = False
    st["checked_ids"] = sorted(checked)
    save_state(profile_dir, st)
    return {"ok": True, "item_id": item_id, "checked": state_now}


def set_current_site(profile_dir: pathlib.Path, site_query: str) -> str:
    zone_cfg = load_zone_config(profile_dir)
    matched = match_site(site_query, zone_cfg)
    st = load_state(profile_dir)
    st["current_site"] = matched if matched != "Unmapped / District" else site_query.strip()
    save_state(profile_dir, st)
    return st["current_site"]


def build_maps_url(site_names: list[str], zone_cfg: dict[str, Any], origin_site: str = "") -> str:
    addrs = []
    sites_cfg = zone_cfg.get("sites", {})
    for name in site_names:
        addr = sites_cfg.get(name, {}).get("address", "")
        if addr and addr not in addrs:
            addrs.append(addr)
    origin_addr = sites_cfg.get(origin_site, {}).get("address", "") if origin_site else ""
    if not addrs:
        return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(origin_addr) if origin_addr else ""
    if origin_addr:
        dest = urllib.parse.quote(addrs[-1])
        orig = urllib.parse.quote(origin_addr)
        if len(addrs) == 1:
            return f"https://www.google.com/maps/dir/?api=1&origin={orig}&destination={dest}&travelmode=driving"
        wps = "|".join(urllib.parse.quote(a) for a in addrs[:-1])
        return f"https://www.google.com/maps/dir/?api=1&origin={orig}&destination={dest}&waypoints={wps}&travelmode=driving"
    if len(addrs) == 1:
        return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(addrs[0])
    dest = urllib.parse.quote(addrs[-1])
    wps = "|".join(urllib.parse.quote(a) for a in addrs[:-1])
    return f"https://www.google.com/maps/dir/?api=1&destination={dest}&waypoints={wps}&travelmode=driving"


def _parse_meeting_minutes(time_str: str) -> int | None:
    m = re.search(r"(\d{1,2}):(\d{2})\s*(AM|PM)?", str(time_str or ""), re.I)
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2))
    ampm = (m.group(3) or "").upper()
    if ampm == "PM" and hh != 12:
        hh += 12
    elif ampm == "AM" and hh == 12:
        hh = 0
    return hh * 60 + mm


def _fmt_minutes_12h(total_mins: int) -> str:
    total_mins = max(0, min(23 * 60 + 59, int(total_mins)))
    hh, mm = divmod(total_mins, 60)
    ampm = "AM" if hh < 12 else "PM"
    h12 = hh % 12 or 12
    return f"{h12}:{mm:02d} {ampm}"


def build_morning_brief(
    profile_dir: pathlib.Path,
    plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    zone_cfg = load_zone_config(profile_dir)
    local_ov = load_local_override(profile_dir)
    if plan is None:
        plan = build_daily_plan(profile_dir, safe_screen=True)

    mb_cfg = zone_cfg.get("morning_brief") or {}
    workday_start = str(local_ov.get("workday_start_time") or mb_cfg.get("workday_start_time") or "07:00")
    commute_mins = int(local_ov.get("commute_minutes") or mb_cfg.get("default_commute_minutes") or 15)
    planning_space = str(local_ov.get("planning_space_label") or mb_cfg.get("planning_space_label") or "Planning Space / Tech Office")

    start_mins = _parse_meeting_minutes(workday_start)
    if start_mins is None:
        start_mins = 7 * 60

    open_sites = [c for c in plan.get("site_cards", []) if c.get("open_count", 0) > 0 or c.get("is_start_anchor") or c.get("is_current_site")]
    morning_meetings = []
    for mtg in plan.get("meetings", []):
        mm = _parse_meeting_minutes(str(mtg.get("time") or ""))
        if mm is not None and mm <= 10 * 60:
            morning_meetings.append((mm, mtg))
    morning_meetings.sort(key=lambda x: x[0])

    pd_info = plan.get("phase_d") or {}
    start_anchor = pd_info.get("start_anchor")
    live_mob = pd_info.get("live_teams_location") or {}
    cur_site = str(pd_info.get("current_site") or plan.get("current_site") or "").strip()
    start_conflict = pd_info.get("start_location_conflict") or {}
    likely_fc = pd_info.get("likely_start_forecast") or {}

    first_stop = planning_space
    decision_reason = "Quiet morning (no P0/P1 site drop-in needed) — start at planning space for remote wins & triage."
    target_mins = start_mins

    if cur_site:
        first_stop = cur_site
        if start_conflict and start_conflict.get("active"):
            decision_reason = (
                f"Live arrival @ {cur_site} — {start_conflict.get('badge') or 'Conflict alert'}: "
                f"{start_conflict.get('message') or ''}"
            ).strip()
        else:
            decision_reason = f"Auto-updated from your live arrival @ {cur_site} (no conflicting meetings or directives elsewhere)."
    elif live_mob and live_mob.get("site"):
        first_stop = str(live_mob["site"])
        if live_mob.get("time_mins") is not None and int(live_mob["time_mins"]) <= start_mins + 90:
            target_mins = max(6 * 60 + 15, int(live_mob["time_mins"]))
        decision_reason = f"Auto-followed your Teams update: {live_mob.get('title') or first_stop}."
    elif start_anchor and start_anchor.get("site"):
        first_stop = str(start_anchor["site"])
        if start_anchor.get("time_mins") is not None and int(start_anchor["time_mins"]) <= start_mins + 90:
            target_mins = max(6 * 60 + 15, int(start_anchor["time_mins"]) - 10)
        decision_reason = str(start_anchor.get("reason") or f"Start-of-day anchor at {first_stop}.")
    elif morning_meetings and morning_meetings[0][0] <= start_mins + 45:
        m_mins, m_obj = morning_meetings[0]
        m_site = match_site(str(m_obj.get("title") or ""), zone_cfg)
        first_stop = m_site or planning_space
        target_mins = max(6 * 60 + 15, m_mins - 10)
        decision_reason = f"Early meeting anchor ({m_obj.get('time', '?')}: {m_obj.get('title', '')[:60]})."
    elif open_sites and (open_sites[0].get("p0_count", 0) > 0 or open_sites[0].get("max_impact_score", 0) >= 80):
        top = open_sites[0]
        first_stop = top["site"]
        if top.get("p0_count", 0) > 0:
            decision_reason = f"{top['p0_count']} P0 classroom-blocking ticket(s) at {first_stop}."
        else:
            decision_reason = f"High-priority P1 work ({top['open_count']} open) at {first_stop}."
    elif plan.get("outage_alerts"):
        first_stop = planning_space
        decision_reason = "Active service outage alert — triage from planning space / monitor status first."
    elif likely_fc.get("enabled") and likely_fc.get("site") and int(likely_fc.get("score") or 0) >= 25:
        first_stop = str(likely_fc["site"])
        decision_reason = str(likely_fc.get("provenance_label") or f"Likely Start: {first_stop} based on ticket & corridor signals.")
    elif open_sites:
        corridor_chk = ((plan.get("phase_d") or {}).get("corridor_morning_check") or {})
        corridor_lead = str(corridor_chk.get("recommended_corridor_start") or "").strip()
        corridor_tier_lbl = str(corridor_chk.get("recommended_tier_label") or "").strip()
        non_dep = [t for c in open_sites for t in c.get("tickets", []) if not t.get("checked") and not t.get("deprioritized")]
        if corridor_lead and non_dep:
            first_stop = corridor_lead
            lead_card = next((c for c in open_sites if c["site"] == corridor_lead), open_sites[0])
            decision_reason = f"Outward Commute Corridor ({corridor_tier_lbl}): grab {corridor_lead} ({lead_card['open_count']} open) on your morning route outward."
        elif non_dep:
            decision_reason = f"No urgent P0/P1 alarms — start at {planning_space}, then head to {open_sites[0]['site']} ({open_sites[0]['open_count']} open)."
        else:
            decision_reason = f"Only batch/deprioritized Chromebook repairs open — start at {planning_space}."

    site_commute_map = local_ov.get("site_commute_minutes") or {}
    travel_brief = pd_info.get("start_travel_brief") or {}
    if travel_brief and travel_brief.get("site") == first_stop and travel_brief.get("source") in ("calibrated", "osrm_traffic", "road_model") and travel_brief.get("mins"):
        eff_commute = int(travel_brief["mins"])
    else:
        eff_commute = int(site_commute_map.get(first_stop, commute_mins))
    leave_mins = max(5 * 60 + 30, target_mins - eff_commute)

    today_iso = datetime.date.today().isoformat()
    updated_at = str(plan.get("updated_at") or "")
    stale_sync = not updated_at.startswith(today_iso)

    return {
        "date": plan.get("date") or today_iso,
        "zone_name": plan.get("zone_name", "Field Zone"),
        "summer_project_mode": bool(plan.get("summer_project_mode", False)),
        "first_stop": first_stop,
        "planning_space_label": planning_space,
        "target_arrival_time": _fmt_minutes_12h(target_mins),
        "suggested_leave_time": _fmt_minutes_12h(leave_mins),
        "commute_minutes": eff_commute,
        "travel_traffic_level": str(travel_brief.get("traffic_level") or "light"),
        "travel_traffic_delay_mins": int(travel_brief.get("traffic_delay_mins") or 0),
        "weather_jacket_summary": str(((pd_info.get("weather_overlay") or {}).get("jacket_summary")) or ""),
        "phone_duty_summary": (
            f"Our week ({((pd_info.get('phone_support') or {}).get('today_key') or 'Today')}: "
            f"{((pd_info.get('phone_support') or {}).get('today_assignee') or (pd_info.get('phone_support') or {}).get('today_status') or 'up_in_air')})"
            if ((pd_info.get("phone_support") or {}).get("enabled") and (pd_info.get("phone_support") or {}).get("is_our_week"))
            else ""
        ),
        "decision_reason": decision_reason,
        "stale_sync_warning": stale_sync,
        "last_sync": updated_at or "Never",
        "open_site_count": len(open_sites),
        "ready_to_close_count": len(plan.get("ready_to_close", [])),
        "comms_count": len([c for c in plan.get("comms_tasks", []) if not c.get("checked")]),
        "deprioritized_count": int((plan.get("phase_a_stats") or {}).get("chromebook_deprioritized", 0)),
        "deduped_outlook_count": int((plan.get("phase_a_stats") or {}).get("outlook_deduped", 0)),
        "filtered_teams_count": int((plan.get("phase_a_stats") or {}).get("teams_filtered", 0)),
        "route_stops": [
            {
                "site": c["site"],
                "open_count": c["open_count"],
                "p0_count": c["p0_count"],
                "p1_count": c["p1_count"],
                "deprioritized_count": c.get("deprioritized_count", 0),
                "gear_list": c.get("gear_list", [])[:4],
                "eta_arrive_label": c.get("eta_arrive_label", ""),
            }
            for c in open_sites[:6]
        ],
        "dashboard_url": plan.get("dashboard_url", ""),
        "google_maps_url": plan.get("google_maps_url", ""),
    }


def format_morning_brief_text(brief: dict[str, Any]) -> str:
    mode_tag = " [SUMMER PROJECT MODE]" if brief.get("summer_project_mode") else ""
    lines = [
        f"[6:00 AM START-OF-DAY BRIEF | {brief['zone_name']} | {brief['date']}]{mode_tag}",
        f"Leave by: {brief['suggested_leave_time']} (target {brief['target_arrival_time']}, ~{brief['commute_minutes']}m commute)",
        f"First Stop: {brief['first_stop']}",
        f"Why: {brief['decision_reason']}",
    ]
    if brief.get("stale_sync_warning"):
        lines.append(f"Sync Note: Last browser sync was {brief['last_sync']} — open Work Chrome to refresh live tickets.")
    stops = brief.get("route_stops") or []
    if stops:
        lines.append("Route Order:")
        for idx, s in enumerate(stops, 1):
            tags = []
            if s.get("p0_count"):
                tags.append(f"P0:{s['p0_count']}")
            if s.get("p1_count"):
                tags.append(f"P1:{s['p1_count']}")
            if s.get("deprioritized_count"):
                tags.append(f"CB-Batch:{s['deprioritized_count']}")
            tag_str = f" [{' '.join(tags)}]" if tags else ""
            lines.append(f"  {idx}. {s['site']}{tag_str} ({s['open_count']} open)")
            if s.get("gear_list"):
                lines.append(f"     Pack: {', '.join(s['gear_list'])}")
    else:
        lines.append("Route Order: No open zone tickets synced yet.")
    lines.append(
        f"Queue: {brief['comms_count']} comms | {brief['ready_to_close_count']} ready-to-close | "
        f"Filtered: {brief['deduped_outlook_count']} dup-mail, {brief['filtered_teams_count']} teams-noise, {brief['deprioritized_count']} CB-batch"
    )
    if brief.get("dashboard_url"):
        lines.append(f"Dashboard: {brief['dashboard_url']}")
    if brief.get("google_maps_url"):
        lines.append(f"Schools Map: {brief['google_maps_url']}")
    return "\n".join(lines)


_SERVICE_INFER_RULES: list[tuple[str, re.Pattern[str], str, str]] = [
    (
        "Freshservice / Helpdesk Portal",
        re.compile(r"\b(freshservice|status\.fresh|helpdesk|ticketing|service\s*desk|portal|support\s*portal|agent\s*ui)\b", re.I),
        "Technicians & staff submitting or updating tickets",
        "Ticket updates, portal loading, or new submissions may lag or fail; use cached Dispatch queue here and copy notes once restored.",
    ),
    (
        "Campus Wi-Fi / Network",
        re.compile(r"\b(wi-?fi|wireless|network|internet|wan|isp|firewall|switch|access\s*point|\bap\b|idf|mdf|dhcp|dns|connectivity)\b", re.I),
        "Teachers, students & front office at affected campus(es)",
        "Classroom casting, Chromebooks, cloud logins, and phones may drop or stall — prioritize affected building(s) first.",
    ),
    (
        "SSO / Identity & Login",
        re.compile(r"\b(sso|entra|azure\s*ad|okta|google\s*auth|classlink|clever|sign-?in|authentication|login|mfa|idp)\b", re.I),
        "All staff & students signing into district/org apps",
        "Users may hit login loops or MFA failures across web tools; avoid unnecessary password resets until identity health recovers.",
    ),
    (
        "Email / Teams & M365",
        re.compile(r"\b(outlook|exchange|microsoft\s*365|m365|o365|teams|onedrive|sharepoint|email|mailflow|status\.cloud\.microsoft|status\.office)\b", re.I),
        "Staff, coordinators & office teams relying on email/Teams",
        "Messages, calendar invites, or Teams notifications may be delayed; verify urgent dispatches directly by phone if needed.",
    ),
    (
        "Google Workspace / Chromebooks",
        re.compile(r"\b(google\s*workspace|appsstatus|classroom|drive|gmail|g\s*suite|chromebook\s*management|google\s*admin)\b", re.I),
        "Teachers & student Chromebook classrooms",
        "Drive docs, Classroom, or Chromebook enrollments may fail or time out until Google services stabilize.",
    ),
    (
        "Printing / PaperCut",
        re.compile(r"\b(papercut|print\s*server|printing|copier|badge\s*release|follow-?me\s*print)\b", re.I),
        "Teachers & front-office staff printing or copying",
        "Badge release or print queues may stall; direct urgent jobs to local USB/backup workroom printer if available.",
    ),
    (
        "Voice / Campus Phones & PA",
        re.compile(r"\b(phone|voip|sip|intercom|bell\s*system|pa\s*system|teams\s*voice)\b", re.I),
        "Front office, nurse & attendance desks",
        "Inbound/outbound campus calls or paging may fail — treat front-office / nurse desk impact as P0.",
    ),
]

_GENERIC_ALERT_TITLE_RE = re.compile(
    r"^(?:active\s+)?(?:service\s+status\s+alert|service\s+alert|status\s+alert|investigating|identified|monitoring|incident|outage|degraded(?:\s+performance)?|major\s+outage|partial\s+outage)$",
    re.I,
)
_NETWORK_OUTAGE_TICKET_RE = re.compile(
    r"\b(wi-?fi\s+(?:down|out|offline)|ap\s+(?:down|offline)|switch\s+(?:down|offline)|network\s+(?:down|outage|offline)|no\s+internet|idf\s+down|mdf\s+down|building\s+offline|service\s+outage|major\s+outage)\b",
    re.I,
)


def enrich_outage_alerts(
    raw_alerts: list[Any],
    tickets: list[dict[str, Any]],
    comms: list[dict[str, Any]],
    zone_cfg: dict[str, Any],
    clean_fn: Any,
    ack_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Transform bare status-page / outage snippets into structured What / Who / How / Action alert cards."""
    ack_set = ack_ids or set()
    sites_cfg = zone_cfg.get("sites") or {}
    open_tickets = [t for t in tickets if not t.get("checked")]
    enriched: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, raw in enumerate(raw_alerts or []):
        obj = raw if isinstance(raw, dict) else {"title": str(raw or "")}
        raw_title = clean_fn(str(obj.get("title") or obj.get("name") or "Service Status Alert").strip())
        raw_summary = clean_fn(str(obj.get("summary") or obj.get("what_happening") or obj.get("description") or obj.get("message") or "").strip())
        raw_phase = clean_fn(str(obj.get("status_phase") or obj.get("phase") or obj.get("status") or "Active").strip())
        raw_service = clean_fn(str(obj.get("service") or "").strip())
        raw_who = clean_fn(str(obj.get("who_affected") or obj.get("impact") or "").strip())
        raw_how = clean_fn(str(obj.get("how_affected") or "").strip())
        raw_url = str(obj.get("url") or "").strip()
        raw_page_title = clean_fn(str(obj.get("page_title") or "").strip())
        raw_updated = clean_fn(str(obj.get("updated_at") or "").strip())
        comps = [clean_fn(str(c)) for c in (obj.get("affected_components") or []) if str(c).strip()]

        blob = f"{raw_title} {raw_summary} {raw_service} {' '.join(comps)} {raw_url} {raw_page_title}".strip()

        inferred_service = raw_service or (", ".join(comps[:3]) if comps else "")
        default_who = "Check status page / zone tickets to confirm affected buildings"
        default_how = "Service disruption reported — verify whether portal tools, logins, or campus access are degraded."
        for svc_name, pat, svc_who, svc_how in _SERVICE_INFER_RULES:
            if pat.search(blob):
                if not inferred_service:
                    inferred_service = svc_name
                default_who = svc_who
                default_how = svc_how
                break
        if not inferred_service:
            inferred_service = "External / Platform Service"

        matched_sites: list[str] = []
        for sname, smeta in sites_cfg.items():
            if sname.lower() in blob.lower():
                matched_sites.append(sname)
                continue
            for alias in (smeta.get("aliases") or []):
                if alias and re.search(rf"\b{re.escape(str(alias).lower())}\b", blob.lower()):
                    matched_sites.append(sname)
                    break

        rel_tids: list[str] = []
        svc_tokens = [w.lower() for w in re.findall(r"[A-Za-z0-9]{4,}", inferred_service) if w.lower() not in ("service", "portal", "campus", "external", "platform")]
        for t in open_tickets:
            t_blob = f"{t.get('site', '')} {t.get('subject', '')} {t.get('snippet', '')}".lower()
            site_hit = t.get("site") in matched_sites if matched_sites else False
            svc_hit = any(tok in t_blob for tok in svc_tokens)
            if site_hit or svc_hit or (_NETWORK_OUTAGE_TICKET_RE.search(t_blob) and _NETWORK_OUTAGE_TICKET_RE.search(blob)):
                tid = str(t.get("id") or "")
                if tid and tid not in rel_tids:
                    rel_tids.append(tid)
                if t.get("site") and t["site"] not in matched_sites and t["site"] != "Unmapped / District":
                    matched_sites.append(str(t["site"]))

        raw_sev = str(obj.get("severity") or "").strip().lower()
        if raw_sev in ("critical", "major", "high") or re.search(r"\b(major\s+outage|service\s+down|critical|unavailable|whole\s+building\s+offline)\b", blob, re.I):
            sev = "critical"
            sev_label = "MAJOR OUTAGE"
        elif raw_sev in ("maintenance", "planned") or re.search(r"\bmaintenance\b", blob, re.I):
            sev = "maintenance"
            sev_label = "MAINTENANCE"
        else:
            sev = "degraded"
            sev_label = "DEGRADED / INCIDENT"

        if _GENERIC_ALERT_TITLE_RE.match(raw_title) and not raw_summary:
            headline = f"{inferred_service}: {raw_title}"
            what_happening = (
                f"Status page flagged '{raw_title}' for {inferred_service}, but the vendor status banner did not include incident details in the DOM. "
                "Open the status link for live engineering notes."
            )
        elif _GENERIC_ALERT_TITLE_RE.match(raw_title) and raw_summary:
            headline = f"{inferred_service}: {raw_summary[:95]}"
            what_happening = raw_summary
        else:
            headline = raw_title
            what_happening = raw_summary or f"{raw_title} ({raw_phase or 'active'})."

        who_parts: list[str] = []
        if raw_who:
            who_parts.append(raw_who)
        elif matched_sites:
            who_parts.append(f"Matched site(s): {', '.join(matched_sites[:4])}")
        else:
            who_parts.append(default_who)
        if comps and ", ".join(comps[:2]).lower() not in who_parts[0].lower():
            who_parts.append(f"Components: {', '.join(comps[:4])}")
        if rel_tids:
            who_parts.append(f"{len(rel_tids)} matching open zone ticket(s): {', '.join('#' + x for x in rel_tids[:4])}")
        who_affected = " • ".join(who_parts)

        how_affected = raw_how or default_how
        if rel_tids:
            rec_action = f"Check #{rel_tids[0]} / matched site first before dispatching across zone."
        elif "freshservice" in inferred_service.lower():
            rec_action = "Keep working from cached Dispatch queue; paste ticket notes once portal recovers."
        elif raw_url:
            rec_action = "Open Status Incident for live vendor scope & ETA."
        else:
            rec_action = "Verify local building impact before changing today's route."

        aid_raw = f"{headline}|{raw_phase}|{','.join(matched_sites)}|{what_happening[:80]}"
        aid = "out-" + hashlib.sha256(aid_raw.encode("utf-8")).hexdigest()[:10]
        if aid in seen_ids:
            aid = f"{aid}-{idx}"
        seen_ids.add(aid)

        enriched.append({
            "id": aid,
            "title": headline,
            "status": str(obj.get("status") or "active"),
            "status_phase": raw_phase.title() if raw_phase.islower() else (raw_phase or "Active"),
            "severity": sev,
            "severity_label": sev_label,
            "service": inferred_service,
            "affected_components": comps[:6],
            "what_happening": what_happening,
            "who_affected": who_affected,
            "how_affected": how_affected,
            "recommended_action": rec_action,
            "affected_sites": matched_sites[:6],
            "related_ticket_ids": rel_tids[:8],
            "updated_at": raw_updated,
            "url": raw_url,
            "source": str(obj.get("source") or "status_page"),
            "acknowledged": aid in ack_set,
        })

    if not enriched:
        net_tix = [
            t for t in open_tickets
            if _NETWORK_OUTAGE_TICKET_RE.search(f"{t.get('subject', '')} {t.get('snippet', '')}")
        ]
        net_sites = list(dict.fromkeys(str(t.get("site") or "") for t in net_tix if t.get("site") and t.get("site") != "Unmapped / District"))
        if len(net_tix) >= 2:
            tids = [str(t.get("id")) for t in net_tix[:6] if t.get("id")]
            aid = "out-cluster-" + hashlib.sha256(("|".join(tids)).encode("utf-8")).hexdigest()[:8]
            enriched.append({
                "id": aid,
                "title": f"Zone Network / Service Disruption ({len(net_tix)} active outage tickets)",
                "status": "active",
                "status_phase": "Zone Ticket Signal",
                "severity": "critical",
                "severity_label": "ZONE DISRUPTION",
                "service": "Campus Wi-Fi / Network",
                "affected_components": ["Campus Network / Access Points"],
                "what_happening": "; ".join(f"#{t['id']} ({t.get('site')}: {t.get('subject_display') or t.get('subject')})" for t in net_tix[:3]),
                "who_affected": f"Affected campus(es): {', '.join(net_sites) if net_sites else 'Zone sites'} • {len(net_tix)} open ticket(s)",
                "how_affected": "Classroom Wi-Fi, cloud apps, or office connectivity disrupted — treat affected buildings as P0 priority.",
                "recommended_action": f"Jump to {net_sites[0]} or coordinate with network team before routine stops." if net_sites else "Coordinate with network team.",
                "affected_sites": net_sites[:6],
                "related_ticket_ids": tids,
                "updated_at": "",
                "url": "",
                "source": "ticket_signal",
                "acknowledged": aid in ack_set,
            })

    return enriched


def build_daily_plan(profile_dir: pathlib.Path, safe_screen: bool | None = None) -> dict[str, Any]:
    from modules.work_dispatch import phase_d as _pd

    st = load_state(profile_dir)
    zone_cfg = load_zone_config(profile_dir)
    local_ov = load_local_override(profile_dir)
    summer_mode = is_summer_project_mode(st, zone_cfg, local_ov)
    safe = st.get("safe_screen", True) if safe_screen is None else safe_screen
    checked = set(st.get("checked_ids", []))
    priority_sites = {str(s).lower().strip() for s in (zone_cfg.get("priority_sites") or [])}

    def _clean(v: str) -> str:
        return safe_scrub(v, profile_dir) if safe else v

    tickets = []
    ticket_id_set: set[str] = set()
    closed_ticket_set: set[str] = {_norm_ticket_id(x) for x in (st.get("closed_ticket_ids") or []) if _norm_ticket_id(x)}
    ticket_subj_map: dict[str, str] = {}
    ticket_topic_index: list[dict[str, Any]] = []
    cb_deprio_cnt = 0

    closed_pruned_live = 0
    for t in st.get("tickets", []):
        if is_terminal_ticket_status(t.get("status")):
            closed_pruned_live += 1
            ct_norm = _norm_ticket_id(t.get("id"))
            if ct_norm:
                closed_ticket_set.add(ct_norm)
            continue
        tid = str(t.get("id"))
        tid_norm = _norm_ticket_id(tid)
        ticket_id_set.add(tid_norm)
        subj_key = _norm_subject_key(t.get("subject", ""))
        if len(subj_key) >= 12:
            ticket_subj_map[subj_key] = tid_norm

        rescored = score_ticket_impact(t, zone_cfg, summer_mode=summer_mode)
        merged_t = {
            **t,
            **rescored,
            "subject_display": _clean(t.get("subject", "")),
            "snippet_display": _clean(t.get("snippet", "")),
            "checked": f"ticket:{tid}" in checked,
            "outlook_reply_ping": False,
        }
        prime_ctx = _pd.classify_ticket_prime_and_context(merged_t, _clean, safe)
        merged_t.update(prime_ctx)
        t_site_norm = str(merged_t.get("site") or "").strip().lower()
        t_room_norm = str(merged_t.get("room_display") or merged_t.get("room") or "").strip().lower()
        t_toks = _topic_tokens(
            f"{t.get('subject', '')} {t.get('snippet', '')} {t_room_norm}",
            site_name=t_site_norm,
        )
        if t_toks:
            ticket_topic_index.append({
                "tid": tid_norm,
                "site": t_site_norm,
                "room": t_room_norm,
                "tokens": t_toks,
            })
        if merged_t.get("deprioritized") and f"ticket:{tid}" not in checked:
            cb_deprio_cnt += 1
        tickets.append(merged_t)

    # Phase A1, A3 & D (IDEA-030): Deduplicate Outlook Freshservice/noise emails & coordinator/Teams tasks against tickets
    dedupe_on = bool(zone_cfg.get("outlook_dedupe_enabled", True))
    outlook_deduped = 0
    outlook_noise_filtered = 0
    teams_filtered = 0
    coordinator_deduped = 0
    replied_ticket_ids: set[str] = set()
    seen_comms_sig: set[tuple[str, str]] = set()
    seen_comms_trefs: set[str] = set()
    kept_topic_sigs: list[tuple[str, set[str], int]] = []
    comms: list[dict[str, Any]] = []

    def _match_existing_ticket(title_txt: str, snip_txt: str, url_txt: str, site_txt: str, tref_norm: str) -> tuple[str, bool]:
        """Return (matched_tid_norm, is_closed_match)."""
        if tref_norm:
            if tref_norm in ticket_id_set:
                return tref_norm, False
            if tref_norm in closed_ticket_set:
                return tref_norm, True
        blob_txt = f"{title_txt} {snip_txt}"
        mail_key = _norm_subject_key(title_txt)
        if len(mail_key) >= 12:
            for skey, stid in ticket_subj_map.items():
                if skey in mail_key or mail_key in skey:
                    return stid, False
        eff_site = (site_txt or "").strip().lower()
        if not eff_site or eff_site == "unmapped / district":
            eff_site = match_site(blob_txt, zone_cfg).strip().lower()
        if eff_site and eff_site != "unmapped / district":
            c_toks = _topic_tokens(blob_txt, site_name=eff_site)
            if len(c_toks) >= 2:
                best_hit = (0, 0.0, "")
                for tmeta in ticket_topic_index:
                    if tmeta["site"] != eff_site:
                        continue
                    shared = c_toks & tmeta["tokens"]
                    if len(shared) < 2:
                        continue
                    union_n = len(c_toks | tmeta["tokens"]) or 1
                    jacc = len(shared) / union_n
                    room_hit = bool(tmeta["room"] and tmeta["room"] in c_toks)
                    if room_hit or jacc >= 0.4 or len(shared) >= 3:
                        cand = (len(shared), jacc, tmeta["tid"])
                        if cand > best_hit:
                            best_hit = cand
                if best_hit[2]:
                    return best_hit[2], False
        return "", False

    # Sort richer items (teams-adhoc, items with author/links) ahead of raw sidebar teams-unread snippets
    raw_comms = sorted(
        st.get("comms_tasks", []),
        key=lambda c: (
            1 if str(c.get("id") or "").startswith("teams-unread-") else 0,
            0 if c.get("links") else 1,
            0 if c.get("author") else 1,
        ),
    )

    for c in raw_comms:
        cid = str(c.get("id"))
        src_kind = str(c.get("source") or "teams").lower()
        title_raw = str(c.get("title") or "")
        snip_raw = str(c.get("snippet") or "")
        url_raw = str(c.get("url") or "")
        site_raw = str(c.get("site") or "")
        blob_all = f"{title_raw} {snip_raw}".strip()
        tref = _norm_ticket_id(str(c.get("ticket_ref") or "").strip() or extract_ticket_ref(f"{blob_all} {url_raw}"))
        is_distinct_non_ticket = bool(_DISTINCT_NON_TICKET_COMMS_RE.search(blob_all))

        if src_kind == "outlook" and dedupe_on:
            is_fs_mail = bool(c.get("is_ticket_email") or tref or FRESHSERVICE_MAIL_RE.search(blob_all))
            matched_tid, matched_closed = _match_existing_ticket(title_raw, snip_raw, url_raw, site_raw, tref)
            if matched_tid and (is_fs_mail or not is_distinct_non_ticket):
                outlook_deduped += 1
                coordinator_deduped += 1
                if not matched_closed and REQUESTER_REPLY_RE.search(blob_all):
                    replied_ticket_ids.add(matched_tid)
                continue
            noisy, why_noise = _pd.is_outlook_noise(title_raw, snip_raw, site_raw, is_fs_mail, tref)
            if noisy:
                if why_noise == "freshservice_ticket_mail":
                    outlook_deduped += 1
                    coordinator_deduped += 1
                else:
                    outlook_noise_filtered += 1
                continue

        if src_kind == "teams" or src_kind.startswith("teams:"):
            ch_title = str(c.get("channel_name") or title_raw)
            is_pinned = bool(c.get("is_pinned", False))
            is_dm = bool(c.get("is_dm", False))
            ok_team, _why = is_teams_item_allowed(ch_title, url_raw, is_pinned, is_dm, zone_cfg, summer_mode=summer_mode)
            if not ok_team:
                teams_filtered += 1
                continue
            if dedupe_on and not is_distinct_non_ticket:
                matched_tid, matched_closed = _match_existing_ticket(title_raw, snip_raw, url_raw, site_raw, tref)
                if matched_tid:
                    coordinator_deduped += 1
                    if not matched_closed and REQUESTER_REPLY_RE.search(blob_all):
                        replied_ticket_ids.add(matched_tid)
                    continue
                if is_terminal_ticket_status(blob_all) or (tref and re.search(r"\b(?:closed|resolved|completed)\b", blob_all, re.I)):
                    coordinator_deduped += 1
                    continue

        if tref and not is_distinct_non_ticket:
            if tref in seen_comms_trefs:
                coordinator_deduped += 1
                continue
            seen_comms_trefs.add(tref)

        norm_title = _norm_subject_key(title_raw)[:48]
        sig_key = (src_kind.split(":")[0], norm_title)
        if sig_key[1] and sig_key in seen_comms_sig:
            teams_filtered += 1
            coordinator_deduped += 1
            continue
        if sig_key[1]:
            seen_comms_sig.add(sig_key)

        eff_c_site = (site_raw or match_site(blob_all, zone_cfg) or "").strip().lower()
        c_toks = _topic_tokens(blob_all, site_name=eff_c_site)
        if len(c_toks) >= 3:
            is_dup_topic = False
            for k_site, k_toks, _k_idx in kept_topic_sigs:
                if eff_c_site == k_site or eff_c_site == "unmapped / district" or k_site == "unmapped / district":
                    jacc = len(c_toks & k_toks) / (len(c_toks | k_toks) or 1)
                    if jacc >= 0.72:
                        is_dup_topic = True
                        break
            if is_dup_topic:
                coordinator_deduped += 1
                continue
            kept_topic_sigs.append((eff_c_site, c_toks, len(comms)))

        comms.append({
            **c,
            "ticket_ref": tref,
            "title_display": _clean(title_raw),
            "snippet_display": _clean(snip_raw),
            "checked": f"comms:{cid}" in checked,
        })

    for t in tickets:
        tid_norm = _norm_ticket_id(t.get("id"))
        if tid_norm in replied_ticket_ids:
            t["outlook_reply_ping"] = True
            if "Outlook reply detected" not in t["impact_reasons"]:
                t["impact_reasons"] = ["Outlook reply detected", *t["impact_reasons"]]
            if not t.get("deprioritized") and t.get("impact_tier") in ("P2", "P3"):
                t["impact_tier"] = "P1"
                t["impact_score"] = max(int(t.get("impact_score") or 0), 82)

    site_map: dict[str, list[dict[str, Any]]] = {}
    for t in tickets:
        site_map.setdefault(t.get("site") or "Unmapped / District", []).append(t)

    site_cards = []
    sites_cfg = zone_cfg.get("sites", {})
    for sname, stix in site_map.items():
        stix_sorted = sorted(stix, key=lambda x: (x["checked"], -x.get("impact_score", 0), x.get("id", "")))
        open_tix = [x for x in stix_sorted if not x["checked"]]
        max_score = max((x.get("impact_score", 0) for x in open_tix), default=0)
        p0_cnt = sum(1 for x in open_tix if x.get("impact_tier") == "P0")
        p1_cnt = sum(1 for x in open_tix if x.get("impact_tier") == "P1")
        dep_cnt = sum(1 for x in open_tix if x.get("deprioritized"))
        gear = list(dict.fromkeys(g for x in open_tix for g in x.get("gear", [])))
        prep = list(dict.fromkeys(p for x in open_tix for p in x.get("prep", [])))
        smeta = sites_cfg.get(sname, {})
        if smeta.get("notes"):
            prep.insert(0, smeta["notes"])
        site_cards.append({
            "site": sname,
            "address": smeta.get("address", ""),
            "is_priority_site": sname.lower().strip() in priority_sites,
            "cluster_order": int(smeta.get("cluster_order", 99)),
            "open_count": len(open_tix),
            "total_count": len(stix_sorted),
            "p0_count": p0_cnt,
            "p1_count": p1_cnt,
            "deprioritized_count": dep_cnt,
            "max_impact_score": max_score,
            "gear_list": gear,
            "prep_notes": prep,
            "tickets": stix_sorted,
        })

    cur = st.get("current_site", "")
    pd_res = _pd.build_phase_d_enrichment(
        profile_dir=profile_dir,
        state=st,
        zone_cfg=zone_cfg,
        local_ov=local_ov,
        base_site_cards=site_cards,
        tickets=tickets,
        comms=comms,
        safe_screen=safe,
        clean_fn=_clean,
    )
    site_cards = pd_res["site_cards"]
    route_sites = pd_res["route_order"]
    maps_url = pd_res["google_maps_url"]

    tabs_health = []
    for tcfg in zone_cfg.get("watched_tabs", []):
        live = st.get("tabs_health", {}).get(tcfg["id"], {})
        tabs_health.append({
            **tcfg,
            "status": live.get("status", "waiting_sync"),
            "last_sync": live.get("last_sync", "Never"),
            "needs_login": bool(live.get("needs_login", False)),
            "item_count": int(live.get("item_count", 0)),
        })

    ack_outages = set(str(x) for x in ((st.get("route_overrides") or {}).get("ack_outages") or []))
    enriched_outages = enrich_outage_alerts(
        st.get("outage_alerts", []),
        tickets=tickets,
        comms=comms,
        zone_cfg=zone_cfg,
        clean_fn=_clean,
        ack_ids=ack_outages,
    )

    plan = {
        "date": st.get("date"),
        "updated_at": st.get("updated_at") or "Not synced yet",
        "zone_name": zone_cfg.get("zone_name", "Field Zone"),
        "dashboard_url": zone_cfg.get("dashboard_url", "http://127.0.0.1:8788"),
        "current_site": cur,
        "safe_screen": safe,
        "summer_project_mode": summer_mode,
        "phase_a_stats": {
            "outlook_deduped": outlook_deduped,
            "outlook_noise_filtered": outlook_noise_filtered,
            "teams_filtered": teams_filtered,
            "coordinator_deduped": coordinator_deduped,
            "chromebook_deprioritized": cb_deprio_cnt,
            "closed_tickets_pruned": closed_pruned_live,
            "local_override_present": local_override_path(profile_dir).exists(),
        },
        "outage_alerts": enriched_outages,
        "meetings": st.get("meetings", []),
        "route_order": route_sites,
        "google_maps_url": maps_url,
        "site_cards": site_cards,
        "assigned_to_me": [t for t in tickets if t.get("assigned_to_me")],
        "zone_unassigned": [t for t in tickets if not t.get("assigned_to_me")],
        "ready_to_close": [t for t in tickets if t.get("ready_to_close") and not t["checked"]],
        "comms_tasks": comms,
        "phase_d": pd_res["phase_d"],
        "kb_radar": {
            "mirror_stats": km.mirror_stats(profile_dir),
            "renewals_due": km.list_renewals(profile_dir, days_ahead=45),
            "gap_candidates": km.detect_kb_gaps(profile_dir, tickets),
            "second_brain_notes": st.get("second_brain_notes", []),
        },
        "tabs_health": tabs_health,
    }
    plan["morning_brief"] = build_morning_brief(profile_dir, plan=plan)
    plan["state_version"] = compute_semantic_state_version(plan)
    return plan


def compute_semantic_state_version(plan: dict[str, Any]) -> str:
    """Deterministic SHA-256 prefix over semantic dispatch state (excludes volatile clock ticks)."""
    pd_obj = plan.get("phase_d") or {}
    fp = {
        "date": plan.get("date"),
        "current_site": plan.get("current_site"),
        "safe_screen": plan.get("safe_screen"),
        "summer_project_mode": plan.get("summer_project_mode"),
        "outage_alerts": plan.get("outage_alerts") or [],
        "meetings": plan.get("meetings") or [],
        "route_order": plan.get("route_order") or [],
        "active_site": pd_obj.get("active_site"),
        "next_site": pd_obj.get("next_site"),
        "on_site_geofence": pd_obj.get("on_site_geofence"),
        "temporal_copilot": pd_obj.get("temporal_copilot"),
        "move_vs_stay": pd_obj.get("move_vs_stay"),
        "start_anchor": pd_obj.get("start_anchor"),
        "start_location_conflict": pd_obj.get("start_location_conflict"),
        "likely_start_forecast": pd_obj.get("likely_start_forecast"),
        "start_provenance": pd_obj.get("start_provenance"),
        "live_teams_location": pd_obj.get("live_teams_location"),
        "last_location_event": pd_obj.get("last_location_event"),
        "overrides": pd_obj.get("overrides"),
        "workday": pd_obj.get("workday"),
        "schedule_alerts": pd_obj.get("schedule_alerts"),
        "before_leave_alerts": pd_obj.get("before_leave_alerts"),
        "staged_deliveries": pd_obj.get("staged_deliveries"),
        "teammate_site_coverage": pd_obj.get("teammate_site_coverage"),
        "phone_support": pd_obj.get("phone_support"),
        "enriched_meetings": pd_obj.get("enriched_meetings"),
        "tomorrow_plan": pd_obj.get("tomorrow_plan"),
        "start_travel_brief": pd_obj.get("start_travel_brief"),
        "weather_summary": {
            "timing": (pd_obj.get("weather_overlay") or {}).get("rain_jacket_timing"),
            "temp": (pd_obj.get("weather_overlay") or {}).get("current_temp_f"),
            "season": ((pd_obj.get("season_info") or {}).get("season")),
        },
        "commitments": {
            "open_count": (pd_obj.get("commitments") or {}).get("open_count", 0),
            "open_ids": [p.get("id") for p in ((pd_obj.get("commitments") or {}).get("open_promises") or [])],
            "easy_close": [e.get("ticket_id") for e in ((pd_obj.get("commitments") or {}).get("easy_close") or [])],
        },
        "pending_notes": [
            (n.get("ticket_id"), bool(n.get("internal_draft")), bool(n.get("staff_draft")), n.get("shorthand"))
            for n in (pd_obj.get("pending_room_notes") or [])
        ],
        "cards": [
            (
                c.get("site"),
                c.get("open_count"),
                c.get("is_current_site"),
                c.get("is_completed"),
                c.get("is_skipped"),
                c.get("stay_mins"),
                [(t.get("id"), t.get("checked"), t.get("room_done"), t.get("impact_tier")) for t in (c.get("tickets") or [])],
            )
            for c in (plan.get("site_cards") or [])
        ],
        "comms": [(c.get("id"), c.get("checked")) for c in (plan.get("comms_tasks") or [])],
        "first_stop": (plan.get("morning_brief") or {}).get("first_stop"),
        "decision_reason": (plan.get("morning_brief") or {}).get("decision_reason"),
    }
    raw = json.dumps(fp, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def draft_reply_local(profile_dir: pathlib.Path, ticket_or_text: str, instruction: str = "") -> dict[str, Any]:
    org_cfg = load_org_config(profile_dir)
    st = load_state(profile_dir)
    item = next((t for t in st.get("tickets", []) if str(t.get("id")) == str(ticket_or_text)), None)
    context_text = (
        f"Ticket #{item['id']} | Site: {item['site']} | Subject: {item['subject']}\nDetails: {item['snippet']}"
        if item
        else ticket_or_text
    )
    query = f"{item['subject']} {item['snippet']}" if item else ticket_or_text

    ext_refs = km.search(profile_dir, query, staff_safe_only=True, limit=4)
    int_refs = km.search(
        profile_dir,
        query,
        source_types=["freshservice_internal", "second_brain_onenote"],
        limit=4,
    )

    ext_block = "\n".join(f"- [{r['source_type']}] {r['title']} ({r['url']}): {r['summary']}" for r in ext_refs) or "- None mirrored yet."
    sys_prompt = (
        "You are a helpful K-12 IT Field Support assistant drafting a short, friendly reply to a teacher or school staff member. "
        "NEVER include internal admin commands, Jamf/LAPS/sudo steps, or internal-only links. "
        "Keep it under 6 crisp sentences, ask for prep period/best time if an on-site visit is needed, and include matching External KB or Service Catalog links when provided."
    )
    user_prompt = (
        f"Context:\n{context_text}\n\n"
        f"Staff-Safe Knowledge References:\n{ext_block}\n\n"
        f"Technician direction: {instruction or 'Write a clear, polite status update or quick next-step reply.'}"
    )

    try:
        draft = pr.generate_local_ollama(org_cfg, sys_prompt, user_prompt).strip()
    except Exception as exc:
        draft = f"[Local Ollama unavailable: {exc}]"

    # Audience firewall double-check on staff reply
    check = pg.scan_and_sanitize(draft, profile_dir, audience="external")
    return {
        "ok": True,
        "draft": draft,
        "privacy_warnings": check.warnings + check.blockers,
        "staff_safe_refs": ext_refs,
        "tech_eyes_only_refs": int_refs,
    }


def review_renewal_local(profile_dir: pathlib.Path, doc_id: str) -> dict[str, Any]:
    org_cfg = load_org_config(profile_dir)
    doc = km.get_doc(profile_dir, doc_id)
    if not doc:
        return {"ok": False, "error": f"Document '{doc_id}' not found in local KB mirror."}

    related = km.search(
        profile_dir,
        f"{doc['title']} {doc['summary']}",
        source_types=["second_brain_onenote", "approved_software", "service_catalog"],
        limit=5,
    )
    rel_block = "\n".join(f"- [{r['source_type']}] {r['title']}: {r['summary']}" for r in related) or "- None indexed yet."

    sys_prompt = (
        "You are a K-12 IT Knowledge Base reviewer helping a technician review an unfamiliar Freshservice KB article due for renewal. "
        "Return 4 concise sections: (1) Plain-English Crash Course (what this system/workflow is), "
        "(2) Likely Stale / Risky Items to Verify, (3) Recommended Improvements & Accessibility Checks, "
        "(4) 2-3 Quick Questions to Confirm Before Approving Renewal."
    )
    user_prompt = (
        f"Article Title: {doc['title']}\nAudience: {doc['audience']} | Review Due: {doc['review_due']}\n\n"
        f"Article Content:\n{doc['content'][:5500]}\n\n"
        f"Cross-Referenced Org 2nd Brain / Approved Software / Service Catalog:\n{rel_block}"
    )
    try:
        brief = pr.generate_local_ollama(org_cfg, sys_prompt, user_prompt).strip()
    except Exception as exc:
        brief = f"[Local Ollama unavailable: {exc}]"
    return {"ok": True, "doc": {k: v for k, v in doc.items() if k != "content"}, "brief": brief, "related": related}


def format_brief_text(plan: dict[str, Any]) -> str:
    lines = [f"[WORK DISPATCH | {plan['zone_name']} | {plan['date']}]"]
    if plan["outage_alerts"]:
        for a in plan["outage_alerts"][:2]:
            if isinstance(a, dict):
                svc = a.get("service") or "Service"
                lines.append(
                    f"OUTAGE ALERT [{svc}]: {a.get('title', '')} | "
                    f"What: {a.get('what_happening', '')[:110]} | Who: {a.get('who_affected', '')[:90]}"
                )
            else:
                lines.append(f"OUTAGE ALERT: {a}")
    if plan["meetings"]:
        lines.append("Meetings: " + " | ".join(f"{m.get('time', '?')} {m.get('title', '')}" for m in plan["meetings"][:4]))
    open_sites = [c for c in plan["site_cards"] if c["open_count"] > 0]
    if not open_sites:
        lines.append("No open zone tickets synced yet.")
    else:
        lines.append("Suggested Route:")
        for idx, c in enumerate(open_sites[:6], 1):
            p0_tag = f" [P0:{c['p0_count']}]" if c["p0_count"] else ""
            lines.append(f"  {idx}. {c['site']}{p0_tag} ({c['open_count']} open)")
            if c["gear_list"]:
                lines.append(f"     Pack: {', '.join(c['gear_list'][:3])}")
    if plan["ready_to_close"]:
        lines.append(f"Ready to Close: {len(plan['ready_to_close'])} ticket(s)")
    if plan.get("dashboard_url"):
        lines.append(f"Dashboard: {plan['dashboard_url']}")
    if plan["google_maps_url"]:
        lines.append(f"Route Map: {plan['google_maps_url']}")
    return "\n".join(lines)


def export_scrubbed_gameplan_md(profile_dir: pathlib.Path) -> list[str]:
    plan = build_daily_plan(profile_dir, safe_screen=True)
    zone_cfg = load_zone_config(profile_dir)
    lines = [
        f"# Work Dispatch Game Plan — {plan['zone_name']} ({plan['date']})",
        f"_Updated: {plan['updated_at']} | Safe-Screen Scrubbed View_",
        "",
    ]
    if plan["outage_alerts"]:
        lines.append("## Active Service Outage Alerts")
        for a in plan["outage_alerts"]:
            if isinstance(a, dict):
                lines.append(f"- **[{a.get('severity_label', 'ALERT')} • {a.get('service', 'Service')}] {a.get('title', '')}**")
                if a.get("what_happening"):
                    lines.append(f"  - **What:** {a['what_happening']}")
                if a.get("who_affected"):
                    lines.append(f"  - **Who / Sites:** {a['who_affected']}")
                if a.get("how_affected"):
                    lines.append(f"  - **Impact:** {a['how_affected']}")
            else:
                lines.append(f"- **{a}**")
        lines.append("")
    if plan["meetings"]:
        lines.append("## Today's Meetings")
        for m in plan["meetings"]:
            lines.append(f"- **{m.get('time', '')}** — {safe_scrub(str(m.get('title', '')), profile_dir)}")
        lines.append("")
    if plan["google_maps_url"]:
        lines.append(f"**Multi-Stop Route Link:** [Open in Google Maps]({plan['google_maps_url']})\n")

    lines.append("## Ordered Site Game Plans")
    for idx, c in enumerate(plan["site_cards"], 1):
        lines.append(f"### {idx}. {c['site']} ({c['open_count']} open | P0={c['p0_count']}, P1={c['p1_count']})")
        if c["address"]:
            lines.append(f"- **Address:** {c['address']}")
        if c["gear_list"]:
            lines.append(f"- **Pack / Gear:** {'; '.join(c['gear_list'])}")
        if c["prep_notes"]:
            lines.append(f"- **Prep / Expect:** {'; '.join(c['prep_notes'])}")
        for t in c["tickets"]:
            box = "[x]" if t["checked"] else "[ ]"
            link = f"[#{t['id']}]({t['url']})" if t.get("url") else f"#{t['id']}"
            lines.append(f"- {box} `{t['impact_tier']}` {link} — {t['subject_display']} _({t['status']})_")
        lines.append("")

    md = "\n".join(lines) + "\n"
    written = []
    local_md = dispatch_dir(profile_dir) / "TODAY_GAMEPLAN.md"
    local_md.write_text(md, encoding="utf-8")
    written.append(str(local_md))

    drive_target = zone_cfg.get("drive_gameplan_path", "")
    if drive_target:
        dp = pathlib.Path(drive_target)
        if dp.drive and pathlib.Path(dp.drive + "\\").exists():
            dp.parent.mkdir(parents=True, exist_ok=True)
            dp.write_text(md, encoding="utf-8")
            written.append(str(dp))
    return written
