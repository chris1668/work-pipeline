"""Phase D / D.2 Routing & Field-Flow Engine:
1. Chat & Calendar Anchor Extraction (start-of-day site + timed meetups)
2. Realistic 7:00 AM - 4:00 PM Schedule Engine (flexible 11:00-1:00 lunch + 2x15m breaks + overflow cutoff)
3. Prime Driver Classification (Security/Malware -> P0, Classroom Down, Network Down, Out-of-Loaners, Meetups)
4. Room # & Affected Staff/Teacher Extraction (Safe-Screen aware)
5. Room-Done Shorthand Queue + 100% Local Ollama Dual-Draft (Internal Tech Note + Staff-Safe Reply)
6. Persistent Next-Day Handoff (`next_day_plan.json`, survives nightly wipe)
7. Geofence Dynamic Rerouting, 1-Click Overrides, Missed/Emerging Radar & IDEA-030 Comms De-Noising
"""
from __future__ import annotations

import datetime
import json
import math
import pathlib
import re
from typing import Any

from core import knowledge_mirror as km
from core import provider_router as pr
from modules.work_dispatch import engine as eng
from modules.work_dispatch import field_context as _fc

# Generic anchor & noise patterns (zero org/school strings)
START_ANCHOR_RE = re.compile(
    r"\b(?:"
    r"s+tart(?:ing)?(?:\s+(?:the\s+day|off|out|tomorrow|today|morning|first|some(?:where|hwere)|probably|maybe|either|roughly))*(?:\s+(?:at|@|in|between|around|near|by|over\s+at|close\s+to))\s+"
    r"|first\s+stop(?:\s+(?:is|will\s+be|tomorrow|today|in\s+the\s+morning))?\s*(?:is|at|:|-|between|around|near)?\s*"
    r"|1st\s+stop\s*(?:is|at|:|-|between|around|near)?\s*"
    r"|due\s+to\s+start\s+(?:at|in|between|around|near)\s+"
    r"|begin(?:ning)?\s+(?:the\s+day\s+)?(?:at|in|between|around|near)\s+"
    r"|kick(?:ing)?\s+off\s+(?:at|in|between|around|near)\s+"
    r"|head(?:ing)?\s+to\s+(?P<head_clause>[^.;,\n]{2,65}?)\s+first\b"
    r"|meet(?:ing)?\s+(?:at|@)\s+(?P<meet_clause>[^.;,\n]{2,65}?)\s+(?:first|in\s+the\s+morning|at\s+[678]:\d{2})\b"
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

# Prime Driver classification patterns (generic IT field patterns)
MALWARE_SEC_RE = re.compile(
    r"\b(malware|virus|trojan|ransomware|phish(?:ing)?|compromised|spyware|adware|infected|"
    r"quarantine(?:d)?|crowdstrike|sentinelone|defender\s+alert|edr\s+alert|security\s+alert|"
    r"malicious|suspicious\s+(?:activity|login|download|extension|pop-?up)|bitlocker\s+recovery)\b",
    re.I,
)

NETWORK_DOWN_RE = re.compile(
    r"\b(wi-?fi\s+(?:down|out|offline)|ap\s+(?:down|offline)|access\s+point\s+(?:down|offline)|"
    r"switch\s+(?:down|offline)|network\s+(?:down|outage|offline)|no\s+internet|idf\s+down|mdf\s+down|"
    r"building\s+offline|whole\s+(?:wing|hall|building)\s+(?:down|offline))\b",
    re.I,
)

CLASSROOM_DOWN_RE = re.compile(
    r"\b(projector|miracast|screenbeam|classroom\s+display|smartboard|interactive\s+panel|"
    r"teacher\s+(?:laptop|computer|macbook|pc)\s+(?:down|dead|won'?t\s+boot|black\s+screen|unusable)|"
    r"cannot\s+(?:teach|cast|project|log\s*in)|front\s+office\s+(?:pc|computer|phone)\s+down|"
    r"nurse\s+(?:pc|computer)|classroom\s+audio\s+down)\b",
    re.I,
)

URGENT_BLOCK_RE = re.compile(
    r"\b(out\s+of\s+(?:loaner|spare|chromebook)|zero\s+(?:loaner|spare)|testing\s+blocked|"
    r"state\s+testing|sbac|elpa|whole\s+cart\s+(?:down|not\s+charging))\b",
    re.I,
)

# Room & Affected Staff/Teacher extraction patterns
ROOM_EXTRACT_RE = re.compile(
    r"\b(?:rm\.?|room|portable|port\.?|lab|office|annex)\s*#?\s*([A-Z]?\d{1,4}[A-Z]?)\b",
    re.I,
)
NAMED_SPACE_RE = re.compile(
    r"\b(main\s+office|front\s+office|library|media\s+center|gym(?:nasium)?|cafeteria|commons|"
    r"attendance\s+office|counseling|nurse'?s?\s+office|staff\s+lounge|workroom|band\s+room|choir\s+room)\b",
    re.I,
)
AFFECTED_STAFF_TITLE_RE = re.compile(
    r"\b(?:for|teacher|staff|help(?:ing)?|see|contact|user|with|ask\s+for)\s*[:\-]?\s*"
    r"((?:Ms\.?|Mrs\.?|Mr\.?|Mx\.?|Dr\.?)\s+[A-Z][a-z]{1,20}(?:\s+[A-Z][a-z]{1,20})?)\b"
)
AFFECTED_STAFF_FOR_RE = re.compile(
    r"\b(?:for|helping|teacher|contact|user|with|assist(?:ing)?)\s+([A-Z][a-z]{2,18}(?:\s+[A-Z][a-z]{2,18})?)\b"
)
STAFF_NAME_STOPWORDS = {
    "windows", "chromebook", "chromebooks", "macbook", "ipad", "ipads", "laptop", "desktop",
    "projector", "printer", "printers", "room", "portable", "office", "library", "gym",
    "cafeteria", "commons", "staff", "student", "students", "class", "classroom", "school",
    "elementary", "middle", "high", "district", "building", "campus", "testing", "meeting",
    "support", "help", "please", "thanks", "thank", "morning", "afternoon", "today", "tomorrow",
    "monday", "tuesday", "wednesday", "thursday", "friday", "screenbeam", "miracast", "papercut",
    "jamf", "intune", "google", "microsoft", "apple", "chrome", "teams", "outlook", "freshservice",
    "wifi", "network", "internet", "audio", "display", "smartboard", "cart", "loaner", "charger",
    "south", "north", "east", "west", "main", "front", "media", "center", "band", "choir",
}
AFFECTED_STAFF_LABEL_RE = re.compile(
    r"\b(?:affected\s+(?:user|staff|teacher)|teacher|staff\s+member|end\s+user)\s*[:\-]\s*"
    r"([A-Z][a-z]{1,20}(?:\s+[A-Z][a-z]{1,20})?)\b"
)

INTERNAL_FIREWALL_RE = re.compile(
    r"\b(sudo|jamf\s+pro|laps|local\s+admin|recovery\s+key|intune\s+console|admin\s+password|mdm\s+console)\b",
    re.I,
)

GROUP_DIRECTIVE_RE = re.compile(
    r"\b(all\s+hands|summer\s+(?:crew|move|team|project)|"
    r"let'?s\s+(?:meet|start|begin|kick\s+off)|let\s+us\s+(?:meet|start|begin)|"
    r"we(?:'re|\s+are|\s+will|'ll)\s+(?:start(?:ing)?|meet(?:ing)?|head(?:ing)?)|"
    r"both\s+of\s+(?:us|you)|coordinator|field\s+lead|group\s+start|meet\s+up\s+at|"
    r"start\s+together|everyone\s+start|(?:team|crew)\s+is\s+starting|"
    r"(?:team|crew),?\s+(?:let'?s|please|everyone|start\s+at|meet\s+at))\b",
    re.I,
)
FIRST_PERSON_SINGULAR_RE = re.compile(
    r"\b(?:i'?m|i\s+am|i'?ll|i\s+will|i\s+was|i'?d|my\s+first\s+stop|on\s+my\s+way|omw|"
    r"i\s+(?:might|think|plan|need|have|can|could|should|gonna|going|headed|heading|started|starting))\b",
    re.I,
)
DIRECT_SECOND_PERSON_RE = re.compile(
    r"\b(can\s+you\s+(?:start|head|go|cover|take)|could\s+you\s+(?:start|head|go|cover|take)|"
    r"would\s+you\s+(?:start|head|go|cover|take)|"
    r"please\s+(?:start|head|go)\s+(?:at|to)|need\s+you\s+(?:at|to\s+start|to\s+head)|you(?:'re|\s+are)\s+starting\s+at)\b",
    re.I,
)
IMPERATIVE_START_RE = re.compile(
    r"^\s*(?:please\s+)?(?:start|head|go|report|begin|kick\s+off)\s+(?:at|to)\b",
    re.I,
)
START_PIVOT_RE = re.compile(
    r"\b(?:actually|instead|never\s*mind|scratch\s+that|changed\s+my\s+mind|"
    r"new\s+plan|pivoting\s+to|now\s+(?:starting|heading)|update\s*:)\b",
    re.I,
)
GENERIC_AUTHOR_PLACEHOLDERS = {"participant", "unknown", "teams user", "guest", "user"}
SOLO_SELF_STATUS_RE = re.compile(
    r"(?:^\s*(?:starting|heading|going|at)\b|\b(?:i'?m|i\s+am|i'?ll\s+be|i\s+will\s+be)\s+(?:start(?:ing)?|head(?:ing)?|at|over\s+at)\b)",
    re.I,
)
TEAMS_DELIVERY_NL_RE = re.compile(
    r"\b(ready\s+for\s+delivery|waiting\s+for\s+delivery|staged\s+for\s+delivery|"
    r"placed\s+on\s+the\s+sds|on\s+the\s+sds|sds\s+(?:shelf|staging|rack)|"
    r"waiting\s+for\s+(?:pickup|drop-?off)|delivery\s+(?:for|to|ready|waiting)|"
    r"drop\s+off\s+(?:at|for|to))\b",
    re.I,
)

# Milestone L: Nuanced soft-intent start phrasing, live mobility & short thread-context replies
SOFT_START_INTENT_RE = re.compile(
    r"\b(?:"
    r"plan(?:ning)?\s+(?:to|on)\s+(?:start(?:ing)?|head(?:ing)?|hit(?:ting)?|swing(?:ing)?\s+by|stop(?:ping)?\s+by|go(?:ing)?)\s+(?:at|to|by|over\s+to|over\s+at|in|around|near|with)?\s*"
    r"|look(?:ing)?\s+(?:at|to)\s+(?:start(?:ing)?|head(?:ing)?|hit(?:ting)?|swing(?:ing)?\s+by|stop(?:ping)?\s+by|go(?:ing)?)\s+(?:at|to|by|over\s+to|over\s+at|in|around|near|with)?\s*"
    r"|think(?:ing)?\s+(?:i(?:'ll|\s+will|\s+might)\s+|of\s+|about\s+)?(?:start(?:ing)?|swing(?:ing)?\s+by|hit(?:ting)?|stop(?:ping)?\s+by|head(?:ing)?(?:\s+over)?\s+to|go(?:ing)?\s+to|grab(?:bing)?)\s+(?:at|to|by|over\s+to|the)?\s*"
    r"|(?:i'?ll\s+(?:probably\s+|likely\s+)?|might\s+|probably\s+|likely\s+|gonna\s+|going\s+to\s+)(?:hit|swing\s+by|stop\s+by|start\s+(?:at|in|with|over\s+at)|head\s+(?:over\s+)?to|grab(?:\s+the)?|take(?:\s+the)?|knock\s+out(?:\s+the)?)\s+"
    r"|(?:grabbing|taking|knocking\s+out|swinging\s+by|stopping\s+by|going\s+to|starting\s+with)\s+(?:the\s+)?(?P<soft_clause>[^.;,\n]{2,75}?)\s+(?:first|on\s+the\s+way\s+in|this\s+morning|right\s+away)\b"
    r")",
    re.I,
)

NEGATED_START_PREFIX_RE = re.compile(
    r"(?:\b(?:not|never|no|won'?t|wasn'?t|weren'?t|aren'?t|isn'?t|don'?t|didn'?t|can'?t|couldn'?t|wouldn'?t|shouldn'?t|"
    r"skip(?:ping)?|cancel(?:ed|led)?|unable\s+to|not\s+able\s+to|unlikely\s+to|no\s+longer|doubt\s+i'?ll|"
    r"moved\s+from|switching\s+from|rather\s+than|instead\s+of))\s+(?:be\s+|going\s+to\s+|planning\s+(?:to|on)\s+)?$",
    re.I,
)

LIVE_TEAMS_ARRIVED_RE = re.compile(
    r"\b(?:just\s+got\s+to|arrived\s+at|made\s+it\s+to|pulled\s+into|on\s+site\s+at|here\s+at|(?:i'?m|i\s+am)\s+(?:currently\s+|now\s+)?at)\s+(?P<arr_clause>[^.;,\n]{2,65})",
    re.I,
)

LIVE_TEAMS_ENROUTE_RE = re.compile(
    r"\b(?:head(?:ing|ed)\s+(?:over\s+)?to|on\s+my\s+way\s+(?:over\s+)?to|omw\s+to|rolling\s+(?:over\s+)?to|leaving\s+for|en\s+route\s+to|driving\s+(?:over\s+)?to|swing(?:ing)?\s+by\s+(?P<swing_next>[^.;,\n]{2,55}?)\s+(?:next|now))\s*(?P<enr_clause>[^.;,\n]{0,65})",
    re.I,
)

SHORT_THREAD_REPLY_START_RE = re.compile(
    r"^\s*(?:(?:sounds\s+good|ok(?:ay)?|got\s+it|copy|roger|sure|yep|yeah|will\s+do|cool|bet|on\s+it)[,!.\s]+)*"
    r"(?:on\s+my\s+way|omw|head(?:ing|ed)\s+(?:there|over)(?:\s+(?:now|first|next))?"
    r"|i(?:'ll|\s+will|\s+can)\s+(?:take|grab|hit|handle|start|head|swing\s+by)(?:\s+(?:that|it|this|there|over|that\s+one))?(?:\s+(?:first|now|right\s+now|next|after\s+this))?"
    r"|starting\s+there(?:\s+first)?|start\s+there(?:\s+first)?)\b",
    re.I,
)

DELIVERY_RUN_START_HINT_RE = re.compile(
    r"\b(?:start(?:ing)?\s+(?:at\s+)?schools?\s+for\s+deliver(?:y|ies)|doing\s+deliver(?:y|ies)\s+first|deliver(?:y|ies)\s+run\s+first)\b",
    re.I,
)

EOD_PICKUP_CARRYOVER_RE = re.compile(
    r"\b(?:picked\s+up\s+for\s+delivery|grabbed\s+for\s+delivery|will\s+deliver|"
    r"delivering\s+(?:tomorrow|in\s+the\s+morning|first\s+thing)|taking\s+to\s+site|"
    r"staged\s+in\s+(?:van|truck|car)|in\s+(?:my\s+)?(?:van|truck|car)\s+for\s+delivery|"
    r"first\s+thing\s+tomorrow|start(?:ing)?\s+(?:at\s+)?schools?\s+for\s+deliver(?:y|ies))\b",
    re.I,
)

_WEEKDAY_NAME_TO_IDX: dict[str, int] = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "weds": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}
_WEEKDAY_RE = re.compile(
    r"\b(monday|mon|tuesday|tues?|wednesday|weds?|thursday|thurs?|friday|fri|saturday|sat|sunday|sun)\b",
    re.I,
)

DEFAULT_START_FORECASTER_WEIGHTS: dict[str, int] = {
    "morning_commitment": 36,
    "next_visit_commitment": 18,
    "recent_self_touch": 34,
    "eod_pickup_carryover": 32,
    "self_assigned_active": 18,
    "overnight_p0_classroom": 32,
    "fresh_ticket_bonus": 8,
    "p1_urgent_window": 20,
    "corridor_tier_1": 26,
    "corridor_tier_1b": 20,
    "corridor_tier_2": 13,
    "corridor_tier_3": 4,
    "quick_win_cluster_step": 7,
    "quick_win_cluster_cap": 21,
    "sds_pickup_alignment": 16,
    "teammate_coverage_penalty": 18,
}

DEFAULT_MOBILITY_AUTOFOLLOW_CFG: dict[str, Any] = {
    "enabled": True,
    "sse_heartbeat_sec": 15,
    "fallback_poll_sec": 12,
    "interaction_hold_ms": 4000,
}


_TECH_TOKEN_STOPWORDS = {
    "tech", "support", "field", "staff", "admin", "user", "team", "hub",
    "school", "district", "center", "office", "north", "south", "east", "west", "central",
}


def _tech_identity_tokens(zone_cfg: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return (full_names_lower, first_or_handle_tokens_lower) from configured assigned_tech_names."""
    full_names: set[str] = set()
    tokens: set[str] = set()
    for raw in zone_cfg.get("assigned_tech_names") or []:
        val = str(raw or "").strip().lower()
        if not val:
            continue
        full_names.add(val)
        for part in re.split(r"[\s._@-]+", val):
            if len(part) >= 3 and part not in _TECH_TOKEN_STOPWORDS:
                tokens.add(part)
    return full_names, tokens


def _teammate_identity_tokens(zone_cfg: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return (full_names_lower, tokens_lower) from configured teammates list."""
    full_names: set[str] = set()
    tokens: set[str] = set()
    for raw in (zone_cfg.get("teammates") or zone_cfg.get("teammate_names") or []):
        val = str(raw or "").strip().lower()
        if not val:
            continue
        full_names.add(val)
        for part in re.split(r"[\s._@-]+", val):
            if len(part) >= 3:
                tokens.add(part)
    return full_names, tokens


def _split_inline_speaker_prefix(author: str, text: str) -> tuple[str, str]:
    """Recover speaker name when unattributed transcript lines carry `[time] Name: ...` or `Name: ...`."""
    cur_author = str(author or "").strip()
    if cur_author.lower() in GENERIC_AUTHOR_PLACEHOLDERS:
        cur_author = ""
    cur_txt = str(text or "").strip()
    if cur_author:
        return cur_author, cur_txt
    m = re.match(
        r"^(?:\[\d{1,2}:\d{2}(?:\s*[AP]M)?\]\s*)?([A-Z][a-z]{1,20}(?:\s+[A-Z][a-z]{1,20}){0,2})\s*:\s+(.+)$",
        cur_txt,
    )
    if m and not re.match(r"^(?:Teams|Outlook|Start|First|Alert|Update|Reminder|Support)\b", m.group(1), re.I):
        cand = m.group(1).strip()
        if cand.lower() not in GENERIC_AUTHOR_PLACEHOLDERS:
            return cand, m.group(2).strip()
    return "", cur_txt


def _strip_author_tags(author: str) -> str:
    """Strip display-name role tags such as '(IT)' or '[Zone A]' for identity matching."""
    a = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", " ", str(author or ""))
    return re.sub(r"\s+", " ", a).strip().lower()


def is_self_author(author: str, zone_cfg: dict[str, Any]) -> bool:
    a = _strip_author_tags(author)
    if not a or a in GENERIC_AUTHOR_PLACEHOLDERS:
        return False
    if a in {"me", "you", "self"}:
        return True
    full_names, tokens = _tech_identity_tokens(zone_cfg)
    if a in full_names or any(fn in a for fn in full_names):
        return True
    tm_full, tm_tokens = _teammate_identity_tokens(zone_cfg)
    if a in tm_full or any(fn in a for fn in tm_full):
        return False
    a_parts = [p for p in re.split(r"[\s,._@-]+", a) if len(p) >= 3]
    if a_parts and any(p in tm_tokens for p in a_parts) and not all(p in tokens for p in a_parts):
        return False
    if len(a_parts) >= 2 and all(p in tokens for p in a_parts[:2]):
        return True
    if len(a_parts) == 1 and a_parts[0] in tokens and a_parts[0] not in tm_tokens:
        return True
    return False


def _is_non_directive_question(text: str) -> bool:
    """Return True for pure inquiry questions ('Are you starting at X?', 'Anyone starting at X?')
    while allowing polite requests ('Can you start at X?') and group suggestions ('Should we meet at X?').
    """
    t = str(text or "").strip()
    if "?" not in t:
        return False
    q_parts = [p.strip() for p in t.split("?")[:-1] if p.strip()]
    if not q_parts:
        return False
    last_q = q_parts[-1]
    if DIRECT_SECOND_PERSON_RE.search(last_q) or GROUP_DIRECTIVE_RE.search(last_q):
        return False
    # If there's an explicit non-question declaration after the question mark, don't suppress the whole message
    tail = t.split("?")[-1].strip()
    if len(tail) >= 6:
        return False
    return True


def classify_teams_location_intent(
    author: str,
    text: str,
    zone_cfg: dict[str, Any],
    is_dm: bool = False,
) -> str:
    """Classify a chat/Teams location mention into one of 5 intents:
    - self_authored
    - direct_assignment
    - group_or_relayed_directive
    - solo_teammate_status
    - general_mention
    """
    eff_author, eff_txt = _split_inline_speaker_prefix(author, text)
    if not eff_txt or _is_non_directive_question(eff_txt):
        return "general_mention"
    has_start_phrase = bool(extract_start_site_from_text(eff_txt, zone_cfg)) or bool(extract_live_mobility_from_text(eff_txt, zone_cfg)[1])
    full_names, tokens = _tech_identity_tokens(zone_cfg)
    tm_full, tm_tokens = _teammate_identity_tokens(zone_cfg)
    low = eff_txt.lower()

    mentions_me = any(re.search(rf"(?:@|\b){re.escape(tok)}\b", low) for tok in (full_names | tokens) if len(tok) >= 3)
    mentions_teammate = any(
        re.search(rf"(?:@|\b){re.escape(tok)}\b", low)
        for tok in (tm_full | tm_tokens)
        if len(tok) >= 3 and tok not in (full_names | tokens)
    )
    self_post = is_self_author(eff_author, zone_cfg)

    if self_post and has_start_phrase:
        return "self_authored"

    if has_start_phrase:
        is_singular_self_statement = bool(FIRST_PERSON_SINGULAR_RE.search(eff_txt))
        is_explicit_second_person = bool(DIRECT_SECOND_PERSON_RE.search(eff_txt))
        if is_singular_self_statement and not self_post and not is_explicit_second_person:
            return "solo_teammate_status"
        if mentions_teammate and not mentions_me:
            return "solo_teammate_status"
        if mentions_me or (is_explicit_second_person and not mentions_teammate) or (is_dm and IMPERATIVE_START_RE.search(eff_txt) and not SOLO_SELF_STATUS_RE.search(eff_txt)):
            return "direct_assignment"
        # First-person singular phrasing ("Morning team, I'm starting at ...") from non-self or unknown author -> teammate status!
        is_explicit_group = bool(GROUP_DIRECTIVE_RE.search(eff_txt)) and not is_singular_self_statement
        if eff_author.strip() and not self_post:
            return "group_or_relayed_directive" if is_explicit_group else "solo_teammate_status"
        # Unknown/missing author (e.g. teams-adhoc-* summary or fallback line) NEVER hijacks the technician's start site!
        if is_explicit_group:
            return "group_or_relayed_directive"
        return "solo_teammate_status"

    return "general_mention"


def get_site_corridor_tier(site: str, zone_cfg: dict[str, Any]) -> tuple[str, int, str]:
    """Return (tier_id, numeric_rank, human_label) from configured 3-Tier Outward Commute Corridor."""
    cc = zone_cfg.get("commute_corridor")
    if not isinstance(cc, dict) or not cc.get("enabled", True):
        return ("unconfigured", 5, "")
    s_low = str(site or "").strip().lower()
    if not s_low:
        return ("tier_3", 4, "Tier 3 Outer / Hub")

    t1 = {str(x).strip().lower() for x in (cc.get("tier_1_gateways") or [])}
    t1b = {str(x).strip().lower() for x in (cc.get("tier_1b_extensions") or [])}
    t2 = {str(x).strip().lower() for x in (cc.get("tier_2_feeders") or [])}
    t3_hub = {str(x).strip().lower() for x in (cc.get("tier_3_hub_sites") or [])}

    if s_low in t1:
        return ("tier_1", 1, "Tier 1 Home-Corridor Gateway")
    if s_low in t1b:
        return ("tier_1b", 2, "Tier 1B Straight-Shot Extension")
    if s_low in t2:
        return ("tier_2", 3, "Tier 2 Outward Feeder")
    if s_low in t3_hub:
        return ("tier_3_hub", 4, "Tier 3 Support Hub")
    if t1 or t1b or t2:
        return ("tier_3", 4, "Tier 3 Outer Site")
    return ("unconfigured", 5, "")

DEFAULT_ROUTING_CFG: dict[str, Any] = {
    "workday_start_time": "07:00",
    "workday_end_time": "16:00",
    "lunch_window_start": "11:00",
    "lunch_window_end": "13:00",
    "lunch_duration_mins": 60,
    "break_count": 2,
    "break_duration_mins": 15,
    "max_daily_stops": 8,
    "road_factor": 1.28,
    "avg_speed_mph": 26.0,
    "parking_buffer_mins": 4,
    "corridor_radius_miles": 3.0,
    "default_stay_mins": 15,
    "max_stay_mins": 75,
    "meetup_default_mins": 30,
    "tight_buffer_mins": 10,
    "tier_minutes": {
        "P0": 28,
        "P1": 18,
        "P2": 12,
        "P3": 7,
        "deprioritized": 5,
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
        "stay_overrides": {},
        "custom_order": [],
        "completed_sites": {},
        "skipped_sites": [],
        "added_sites": [],
        "site_notes": {},
        "arrivals": {},
        "departures": {},
        "first_arrival_site": "",
        "last_location_event": {},
        "breaks_taken": [],
        "lunch_taken": False,
        "lunch_start": "auto",
        "room_notes_queue": {},
        "morning_baseline_ticket_ids": [],
        "morning_baseline_sites": [],
        "tomorrow_applied_date": "",
        "confirmed_directive_site": "",
        "dismissed_directive_sites": [],
        "dismissed_start_conflicts": [],
        "confirmed_likely_start_site": "",
        "delivery_statuses": {},
        "heading_site": "",
        "ack_outages": [],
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


def next_day_plan_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "next_day_plan.json"


def load_next_day_plan(profile_dir: pathlib.Path) -> dict[str, Any]:
    p = next_day_plan_path(profile_dir)
    if not p.exists():
        return {"target_date": "", "start_site": "", "pinned_sites": [], "notes": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            data.setdefault("target_date", "")
            data.setdefault("start_site", "")
            data.setdefault("pinned_sites", [])
            data.setdefault("notes", {})
            return data
    except Exception:
        pass
    return {"target_date": "", "start_site": "", "pinned_sites": [], "notes": {}}


def save_next_day_plan(profile_dir: pathlib.Path, data: dict[str, Any]) -> None:
    p = next_day_plan_path(profile_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _next_workday_iso(from_date: datetime.date | None = None) -> str:
    d = (from_date or datetime.date.today()) + datetime.timedelta(days=1)
    while d.weekday() >= 5:  # Skip Saturday/Sunday
        d += datetime.timedelta(days=1)
    return d.isoformat()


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
    if not text:
        return ""
    low = re.sub(r"\bhighschool\b", "high school", text.lower())
    low = re.sub(r"\bmiddleschool\b", "middle school", low)
    best: tuple[int, int, str] | None = None
    for sname, info in (zone_cfg.get("sites") or {}).items():
        if not isinstance(info, dict):
            continue
        terms = [sname] + [str(a) for a in (info.get("aliases") or []) if str(a).strip()]
        for term in terms:
            t_low = re.sub(r"\bhighschool\b", "high school", term.lower().strip())
            t_low = re.sub(r"\bmiddleschool\b", "middle school", t_low)
            if len(t_low) < 3:
                continue
            m = re.search(rf"\b{re.escape(t_low)}\b", low)
            if m:
                cand = (m.start(), -len(t_low), sname)
                if best is None or cand < best:
                    best = cand
    return best[2] if best else ""


def _positive_and_negated_weekdays(low_text: str) -> tuple[set[int], set[int]]:
    """Classify weekday mentions into positive vs negated ('not Tuesday', 'except Tuesday', 'other than Tuesday')."""
    pos: set[int] = set()
    neg: set[int] = set()
    for m in _WEEKDAY_RE.finditer(low_text):
        w = m.group(1).lower()
        idx = _WEEKDAY_NAME_TO_IDX.get(w)
        if idx is None:
            continue
        prefix = low_text[max(0, m.start() - 24) : m.start()]
        if re.search(r"\b(?:not|except|besides|other\s+than|skip(?:ping)?|no)\s+(?:on\s+|for\s+)?$", prefix):
            neg.add(idx)
        else:
            pos.add(idx)
    return pos, neg


def _message_targets_tomorrow(
    text: str,
    msg_time_str: str = "",
    now_dt: datetime.datetime | None = None,
) -> bool:
    """Return True when a Teams message posted today explicitly plans for tomorrow / next workday."""
    ref_dt = now_dt or _SELFTEST_NOW_DT or datetime.datetime.now()
    low = str(text or "").lower()
    if not low:
        return False
    t_str = str(msg_time_str or "").strip()
    # If the message itself is from yesterday, 'tomorrow' in that message actually means today!
    if re.search(r"\byesterday\b", t_str, re.I):
        return False
    m_iso = re.search(r"(\d{4}-\d{2}-\d{2})", t_str)
    if m_iso:
        try:
            d_part = datetime.date.fromisoformat(m_iso.group(1))
            if (ref_dt.date() - d_part).days >= 1:
                return False
        except ValueError:
            pass
    # Check sentence-by-sentence first so 'Phones today. Start at X tomorrow.' works cleanly!
    sentences = [s.strip() for s in re.split(r"[.;\n]+", low) if s.strip()]
    for sent in sentences or [low]:
        if re.search(r"\btoday\b", sent) and not re.search(r"\btomorrow\b", sent):
            continue
        if re.search(r"\btomorrow\b", sent) and not re.search(r"\btoday\b", sent):
            return True
        nxt_date = datetime.date.fromisoformat(_next_workday_iso(ref_dt.date()))
        pos_wds, neg_wds = _positive_and_negated_weekdays(sent)
        if nxt_date.weekday() in pos_wds and nxt_date.weekday() not in neg_wds and ref_dt.weekday() not in pos_wds:
            return True
    return False


def _message_targets_other_day(
    text: str,
    msg_time_str: str = "",
    now_dt: datetime.datetime | None = None,
    freshness_hours: int = 14,
) -> bool:
    """Return True if a Teams message explicitly refers to another weekday/past day (e.g., Monday plan read on Tuesday, or 'Monday not Tuesday')."""
    ref_dt = now_dt or _SELFTEST_NOW_DT or datetime.datetime.now()
    low = str(text or "").lower()
    if not low:
        return False

    pos_wds, neg_wds = _positive_and_negated_weekdays(low)

    # Check explicit ISO date stamp on message metadata if provided (e.g., '2026-12-14 16:30')
    t_str = str(msg_time_str or "").strip()
    if t_str:
        m_iso = re.search(r"(\d{4}-\d{2}-\d{2})(?:[T\s](\d{1,2}):(\d{2}))?", t_str)
        if m_iso:
            try:
                d_part = datetime.date.fromisoformat(m_iso.group(1))
                age_days = (ref_dt.date() - d_part).days
                if age_days >= 2:
                    return True
                if age_days == 1:
                    # Yesterday's message is valid for today ONLY if it positively targets "tomorrow" or today's weekday
                    mentions_today_wd = (ref_dt.weekday() in pos_wds) and (ref_dt.weekday() not in neg_wds)
                    if not (re.search(r"\btomorrow\b", low) or mentions_today_wd):
                        if m_iso.group(2) and m_iso.group(3):
                            msg_dt = datetime.datetime(d_part.year, d_part.month, d_part.day, int(m_iso.group(2)), int(m_iso.group(3)))
                            if (ref_dt - msg_dt).total_seconds() > max(4, int(freshness_hours)) * 3600:
                                return True
                        else:
                            return True
            except ValueError:
                pass

    if re.search(r"\b(?:yesterday|last\s+week)\b", low) and not re.search(r"\btoday\b", low):
        return True

    # Weekday guard: if message negates today's weekday ("start at Hub Monday, not Tuesday") or only names other weekdays
    if not re.search(r"\btoday\b", low):
        if ref_dt.weekday() in neg_wds and ref_dt.weekday() not in pos_wds:
            return True
        if pos_wds and ref_dt.weekday() not in pos_wds:
            return True
    return False


def _segment_for_today_weekday(text: str, now_dt: datetime.datetime | None = None) -> str:
    """When a message mentions other weekdays or negates today's weekday (e.g., 'Monday at Hub not Tuesday, ...'), drop non-today clauses."""
    if not text:
        return ""
    ref_dt = now_dt or _SELFTEST_NOW_DT or datetime.datetime.now()
    pos_wds, neg_wds = _positive_and_negated_weekdays(text.lower())
    if not (pos_wds or neg_wds):
        return text
    parts = re.split(r"[.;,\n]|\b(?:but|then|while|whereas)\b", text, flags=re.I)
    kept_parts: list[str] = []
    for p in parts:
        p_low = p.lower()
        p_pos, p_neg = _positive_and_negated_weekdays(p_low)
        if ref_dt.weekday() in p_neg and ref_dt.weekday() not in p_pos:
            continue
        if p_pos and ref_dt.weekday() not in p_pos and not re.search(r"\btoday\b", p_low):
            continue
        kept_parts.append(p)
    return " ".join(kept_parts)


def extract_live_mobility_from_text(text: str, zone_cfg: dict[str, Any]) -> tuple[str, str]:
    """Extract live Teams mobility status: ('arrived'|'en_route', site) or ('', '')."""
    if not text:
        return "", ""
    for m in LIVE_TEAMS_ARRIVED_RE.finditer(text):
        prefix = text[max(0, m.start() - 22) : m.start()]
        if NEGATED_START_PREFIX_RE.search(prefix):
            continue
        clause = re.split(r"\b(?:then|after|before|and\s+then|next)\b|[.;\n]", m.group("arr_clause"), maxsplit=1, flags=re.I)[0]
        site = find_site_in_text_ordered(clause, zone_cfg)
        if site:
            return "arrived", site
    for m in LIVE_TEAMS_ENROUTE_RE.finditer(text):
        prefix = text[max(0, m.start() - 22) : m.start()]
        if NEGATED_START_PREFIX_RE.search(prefix):
            continue
        gd = m.groupdict()
        raw_cl = gd.get("swing_next") or gd.get("enr_clause") or ""
        clause = re.split(r"\b(?:then|after|before|and\s+then|next)\b|[.;\n]", raw_cl, maxsplit=1, flags=re.I)[0]
        site = find_site_in_text_ordered(clause, zone_cfg)
        if site:
            return "en_route", site
    return "", ""


def extract_start_site_from_text(text: str, zone_cfg: dict[str, Any], now_dt: datetime.datetime | None = None) -> str:
    if not text:
        return ""
    if _is_non_directive_question(text):
        return ""
    focused = _segment_for_today_weekday(text, now_dt=now_dt)
    if not focused.strip():
        return ""

    def _scan_chunk(chunk: str) -> str:
        for pat in (START_ANCHOR_RE, SOFT_START_INTENT_RE):
            for m in pat.finditer(chunk):
                prefix = chunk[max(0, m.start() - 28) : m.start()]
                if NEGATED_START_PREFIX_RE.search(prefix):
                    continue
                gd = m.groupdict()
                window = gd.get("head_clause") or gd.get("meet_clause") or gd.get("soft_clause") or chunk[m.end() : m.end() + 65]
                clause = re.split(r"\b(?:then|after|before|and\s+then|followed\s+by|instead\s+of|rather\s+than)\b|[.;\n]", window, maxsplit=1, flags=re.I)[0]
                if "?" in clause and not (DIRECT_SECOND_PERSON_RE.search(chunk[: m.end() + len(clause)]) or GROUP_DIRECTIVE_RE.search(chunk[: m.end() + len(clause)])):
                    continue
                site = find_site_in_text_ordered(clause, zone_cfg)
                if site:
                    return site
        return ""

    # If the message contains an explicit pivot ("actually", "instead", "changed my mind"), prefer the updated post-pivot site!
    pivots = list(START_PIVOT_RE.finditer(focused))
    for piv in reversed(pivots):
        post_pivot = focused[piv.start() :]
        piv_site = _scan_chunk(post_pivot)
        if piv_site:
            return piv_site
    return _scan_chunk(focused)


def is_outlook_noise(title: str, snippet: str, site: str, is_ticket_email: bool, ticket_ref: str) -> tuple[bool, str]:
    blob = f"{title or ''} {snippet or ''}".strip()
    has_site = bool(site and site != "Unmapped / District")
    if is_ticket_email or ticket_ref or FS_AUTO_NOTIFY_RE.search(blob):
        return True, "freshservice_ticket_mail"
    if OUTLOOK_NOISE_RE.search(blob):
        if not (has_site and DIRECT_ACTION_RE.search(blob)):
            return True, "outlook_automated_noise"
    return False, ""


def classify_ticket_prime_and_context(ticket: dict[str, Any], clean_fn, safe_screen: bool) -> dict[str, Any]:
    """Promote Malware/Security alerts to P0 Prime Drivers, tag Classroom/Network/Urgent drivers,
    and extract Room # + Affected Teacher/Staff (respecting Safe Screen).
    """
    subj = str(ticket.get("subject") or "")
    snip = str(ticket.get("snippet") or "")
    inotes = str(ticket.get("internal_notes") or "")
    blob = f"{subj} {snip} {inotes}"
    tier = str(ticket.get("impact_tier") or "P2")
    score = int(ticket.get("impact_score") or 50)
    reasons = list(ticket.get("impact_reasons") or [])
    deprio = bool(ticket.get("deprioritized", False))
    is_supply_delivery = bool(eng.SUPPLY_DELIVERY_RE.search(blob) and not eng.ACTIVE_OUTAGE_EMERGENCY_RE.search(blob))

    prime_driver = False
    prime_kind = ""
    prime_label = ""

    if MALWARE_SEC_RE.search(blob):
        prime_driver = True
        prime_kind = "security"
        prime_label = "SECURITY / MALWARE"
        tier = "P0"
        score = max(score, 98)
        deprio = False
        if "Security / Malware alert" not in reasons:
            reasons.insert(0, "Security / Malware alert")
    elif NETWORK_DOWN_RE.search(blob):
        prime_driver = True
        prime_kind = "network"
        prime_label = "NETWORK / WI-FI"
        tier = "P0"
        score = max(score, 95)
        deprio = False
        if "Network / AP down" not in reasons:
            reasons.insert(0, "Network / AP down")
    elif is_supply_delivery:
        # Never misclassify staged supply/equipment deliveries as classroom-down emergencies
        prime_driver = False
        if tier in ("P0", "P1"):
            tier = "P2"
        score = min(score, 52)
    elif URGENT_BLOCK_RE.search(blob):
        prime_driver = True
        prime_kind = "urgent_block"
        prime_label = "URGENT / BLOCKING"
        if tier not in ("P0", "P1"):
            tier = "P1"
        score = max(score, 88)
        deprio = False
    elif tier == "P0" or (CLASSROOM_DOWN_RE.search(blob) and not deprio and score >= 80):
        prime_driver = True
        prime_kind = "classroom"
        prime_label = "CLASSROOM DOWN"
    elif tier == "P1" and not deprio and score >= 82:
        prime_driver = True
        prime_kind = "priority"
        prime_label = "HIGH PRIORITY"

    # Room extraction (column first, then subject/snippet)
    room_val = str(ticket.get("room") or "").strip()
    if not room_val:
        rm = ROOM_EXTRACT_RE.search(blob)
        if rm:
            room_val = rm.group(1).upper()
        else:
            ns = NAMED_SPACE_RE.search(blob)
            if ns:
                room_val = ns.group(1).title()

    # Affected staff / teacher extraction (distinct from requester if mentioned in text)
    raw_staff = str(ticket.get("affected_staff") or "").strip()
    if not raw_staff:
        m_st = AFFECTED_STAFF_TITLE_RE.search(blob) or AFFECTED_STAFF_LABEL_RE.search(blob)
        if m_st:
            raw_staff = m_st.group(1).strip()
        else:
            for m_f in AFFECTED_STAFF_FOR_RE.finditer(blob):
                cand = m_f.group(1).strip()
                parts = [w.lower() for w in cand.split()]
                if parts and not any(w in STAFF_NAME_STOPWORDS for w in parts):
                    raw_staff = cand
                    break

    if raw_staff:
        staff_display = "Staff noted (Safe Screen ON)" if safe_screen else raw_staff
    else:
        staff_display = ""

    return {
        "impact_tier": tier,
        "impact_score": score,
        "impact_reasons": reasons,
        "deprioritized": deprio,
        "prime_driver": prime_driver,
        "prime_kind": prime_kind,
        "prime_label": prime_label,
        "room_display": room_val,
        "affected_staff_display": staff_display,
        "has_affected_staff": bool(raw_staff),
    }


def _has_delivery_hashtag(text: str, zone_cfg: dict[str, Any]) -> bool:
    dl_cfg = zone_cfg.get("delivery_logistics") or {}
    d_tags = [str(t).strip().lower() for t in (dl_cfg.get("delivery_tags") or ["#delivery"]) if str(t).strip()]
    z_tags = [str(t).strip().lower() for t in (dl_cfg.get("zone_tags") or []) if str(t).strip()]
    low = str(text or "").lower()
    if not any(dt in low for dt in d_tags):
        return False
    if not z_tags:
        return True
    return any(zt in low for zt in z_tags)


def _has_sds_staging_keywords(text: str, zone_cfg: dict[str, Any]) -> bool:
    dl_cfg = zone_cfg.get("delivery_logistics") or {}
    kws = [
        str(k).strip().lower()
        for k in (
            dl_cfg.get("staging_keywords")
            or ["placed on the sds", "on the sds", "ready for delivery", "staged for delivery", "waiting for delivery"]
        )
        if str(k).strip()
    ]
    low = str(text or "").lower()
    return any(kw in low for kw in kws)


def capture_teams_thread_signals(
    state: dict[str, Any],
    thread: dict[str, Any],
    zone_cfg: dict[str, Any],
    now_iso: str,
    profile_dir: pathlib.Path | None = None,
) -> list[dict[str, Any]]:
    chat_title = str(thread.get("chat_title") or "Teams Chat")
    is_dm = bool(thread.get("is_dm", False))
    msgs = thread.get("messages") or []
    fb = str(thread.get("fallback_text") or "").strip()
    now_dt = _SELFTEST_NOW_DT or datetime.datetime.now()
    sf_cfg = zone_cfg.get("start_forecaster") or {}
    freshness_hours = int(sf_cfg.get("teams_freshness_hours") or 14)

    # Index tickets by normalized ID so thread short-replies referencing a parent ticket resolve its building
    ticket_site_by_id: dict[str, str] = {}
    for t in state.get("tickets") or []:
        tid_n = str(t.get("id") or "").strip().lstrip("#").lstrip("0")
        tsite = str(t.get("site") or "").strip()
        if tid_n and tsite and tsite != "Unmapped / District":
            ticket_site_by_id[tid_n] = tsite

    msg_entries: list[dict[str, str]] = []
    for m in msgs[-30:]:
        if not isinstance(m, dict):
            continue
        txt = str(m.get("text") or "").strip()
        if txt:
            msg_entries.append({
                "author": str(m.get("author") or "").strip(),
                "time": str(m.get("time") or "").strip(),
                "text": txt,
            })
    if not msg_entries and fb:
        for ln in fb.splitlines()[-30:]:
            if len(ln.strip()) >= 6:
                msg_entries.append({"author": "", "time": "", "text": ln.strip()})

    if profile_dir is not None and msg_entries:
        try:
            _fc.extract_phone_support_signals(profile_dir, msg_entries, zone_cfg, is_self_author, now_dt=now_dt)
        except Exception:
            pass

    mb_cfg = zone_cfg.get("morning_brief") or {}
    routing_cfg = get_routing_cfg(zone_cfg)
    w_start_mins = parse_time_to_minutes(str(routing_cfg.get("workday_start_time") or mb_cfg.get("workday_start_time") or "07:00")) or (7 * 60)
    midday_cutoff_mins = w_start_mins + int(sf_cfg.get("midday_pivot_after_mins") or 105)

    found: list[dict[str, Any]] = []
    latest_start: dict[str, Any] | None = None
    latest_live_mob: dict[str, Any] | None = None

    ctx_site = ""
    ctx_ticket = ""
    ctx_idx = -10

    for idx, entry in enumerate(msg_entries):
        author, txt = _split_inline_speaker_prefix(entry["author"], entry["text"])
        if author.lower() in GENERIC_AUTHOR_PLACEHOLDERS:
            author = ""
        self_post = is_self_author(author, zone_cfg)
        is_other_day = _message_targets_other_day(txt, entry["time"], now_dt=now_dt, freshness_hours=freshness_hours)
        is_tomorrow_msg = _message_targets_tomorrow(txt, entry["time"], now_dt=now_dt)
        tm = parse_time_to_minutes(txt) or parse_time_to_minutes(entry["time"])
        is_midday_msg = bool(tm is not None and tm >= midday_cutoff_mins)

        # Track parent thread context (site or ticket reference) for short follow-up replies
        mentioned_site = find_site_in_text_ordered(txt, zone_cfg)
        mentioned_ticket = eng.extract_ticket_ref(txt)
        if not mentioned_site and mentioned_ticket and mentioned_ticket in ticket_site_by_id:
            mentioned_site = ticket_site_by_id[mentioned_ticket]

        # Capture delivery-run morning intent ("starting at schools for deliveries")
        if not is_other_day and self_post and DELIVERY_RUN_START_HINT_RE.search(txt):
            found.append({
                "kind": "delivery_start_hint",
                "author": author,
                "time_mins": tm,
                "time_label": fmt_minutes_12h(tm) if tm is not None else "",
                "source": "teams",
                "channel": chat_title[:40],
                "title": txt[:140],
                "captured_at": now_iso,
            })

        # 1. Start-anchor extraction (explicit + soft-intent + ticket-ref + short-reply thread context)
        # First check tomorrow start intent per-sentence/clause so "start at X tomorrow" saves to next_day_plan instead of hijacking today
        raw_sents = [s.strip() for s in re.split(r"[.;\n]+", txt) if s.strip()] or [txt]
        split_sents: list[tuple[str, bool]] = []
        for rs in raw_sents:
            if re.search(r"\btoday\b", rs, re.I) and re.search(r"\btomorrow\b", rs, re.I):
                lead_start = bool(START_ANCHOR_RE.match(rs) or SOFT_START_INTENT_RE.match(rs))
                sub_parts = [p.strip() for p in re.split(r",|\b(?:and|but|then|while)\b", rs, flags=re.I) if p.strip()]
                for sp_idx, sp in enumerate(sub_parts or [rs]):
                    split_sents.append((sp, lead_start and sp_idx > 0))
            else:
                split_sents.append((rs, False))

        today_txt_parts: list[str] = []
        for sent, inherited_start_verb in split_sents:
            if _message_targets_tomorrow(sent, entry["time"], now_dt=now_dt):
                t_site = extract_start_site_from_text(sent, zone_cfg, now_dt=now_dt)
                if t_site:
                    t_intent = classify_teams_location_intent(author, sent, zone_cfg, is_dm=is_dm)
                    if t_intent in ("self_authored", "direct_assignment", "group_or_relayed_directive"):
                        found.append({
                            "kind": "tomorrow_start",
                            "intent": t_intent,
                            "author": author,
                            "site": t_site,
                            "target_date": _next_workday_iso(now_dt.date()),
                            "source": "teams",
                            "channel": chat_title[:40],
                            "title": sent[:140],
                            "captured_at": now_iso,
                        })
                        if profile_dir is not None:
                            try:
                                ndp = load_next_day_plan(profile_dir)
                                nxt_iso = _next_workday_iso(now_dt.date())
                                if str(ndp.get("start_source") or "") != "manual":
                                    ndp["target_date"] = nxt_iso
                                    ndp["start_site"] = t_site
                                    ndp["start_source"] = "teams_tomorrow"
                                    ndp["start_note"] = sent[:140]
                                    pinned = list(ndp.get("pinned_sites") or [])
                                    if t_site not in pinned:
                                        pinned.insert(0, t_site)
                                    ndp["pinned_sites"] = pinned
                                    ndp.setdefault("notes", {})[t_site] = sent[:180]
                                    save_next_day_plan(profile_dir, ndp)
                            except Exception:
                                pass
                    continue
            if inherited_start_verb and not (START_ANCHOR_RE.search(sent) or SOFT_START_INTENT_RE.search(sent)):
                if find_site_in_text_ordered(sent, zone_cfg):
                    sent = f"starting at {sent}"
            today_txt_parts.append(sent)
        today_txt = ". ".join(today_txt_parts).strip()
        if not today_txt:
            continue

        s_site = "" if is_other_day else extract_start_site_from_text(today_txt, zone_cfg, now_dt=now_dt)
        resolved_via = "explicit"
        has_soft_or_start_verb = bool(START_ANCHOR_RE.search(today_txt) or SOFT_START_INTENT_RE.search(today_txt))
        if not s_site and not is_other_day and self_post and has_soft_or_start_verb and mentioned_ticket in ticket_site_by_id:
            if not NEGATED_START_PREFIX_RE.search(today_txt[:28]):
                s_site = ticket_site_by_id[mentioned_ticket]
                resolved_via = "ticket_ref"
        if not s_site and not is_other_day and SHORT_THREAD_REPLY_START_RE.search(today_txt) and (idx - ctx_idx) <= 4 and ctx_site:
            if self_post:
                if not is_midday_msg or re.search(r"\b(?:start(?:ing)?|first)\b", today_txt, re.I):
                    s_site = ctx_site
                    resolved_via = "thread_context"
            elif author:
                # Teammate short reply ("on my way" / "I'll take that first") -> teammate coverage ONLY!
                found.append({
                    "kind": "teammate_coverage",
                    "intent": "solo_teammate_status",
                    "author": author,
                    "site": ctx_site,
                    "time_mins": tm,
                    "time_label": fmt_minutes_12h(tm) if tm is not None else "",
                    "source": "teams",
                    "channel": chat_title[:40],
                    "title": today_txt[:140],
                    "captured_at": now_iso,
                })

        if s_site:
            intent = (
                "self_authored"
                if resolved_via in ("thread_context", "ticket_ref")
                else classify_teams_location_intent(author, today_txt, zone_cfg, is_dm=is_dm)
            )
            if intent == "solo_teammate_status":
                found.append({
                    "kind": "teammate_coverage",
                    "intent": intent,
                    "author": author or "Teammate",
                    "site": s_site,
                    "time_mins": tm,
                    "time_label": fmt_minutes_12h(tm) if tm is not None else "",
                    "source": "teams",
                    "channel": chat_title[:40],
                    "title": today_txt[:140],
                    "captured_at": now_iso,
                })
            elif intent == "self_authored" and is_midday_msg and not re.search(r"\b(?:start(?:ing)?|first\s+stop)\b", today_txt, re.I):
                # Mid-day soft-intent site pivot ("thinking I'll swing by Feeder Middle" at 11:15 AM) -> live mobility!
                latest_live_mob = {
                    "kind": "live_teams_location",
                    "mobility_kind": "en_route",
                    "author": author,
                    "site": s_site,
                    "time_mins": tm,
                    "time_label": fmt_minutes_12h(tm) if tm is not None else "",
                    "source": "teams",
                    "channel": chat_title[:40],
                    "title": today_txt[:140],
                    "msg_order": idx,
                    "captured_at": now_iso,
                }
            elif intent in ("self_authored", "direct_assignment", "group_or_relayed_directive"):
                prio_map = {"self_authored": 90, "direct_assignment": 85, "group_or_relayed_directive": 72}
                cand_prio = prio_map[intent]
                cand_rank = (cand_prio, tm if tm is not None else -1, idx)
                prev_rank = (
                    int(latest_start.get("priority") or 0),
                    int(latest_start.get("time_mins") if latest_start.get("time_mins") is not None else -1),
                    int(latest_start.get("msg_order") or -1),
                ) if latest_start else (-1, -1, -1)
                newer_direct_override = bool(
                    latest_start
                    and intent == "direct_assignment"
                    and latest_start.get("intent") == "self_authored"
                    and tm is not None
                    and latest_start.get("time_mins") is not None
                    and int(tm) > int(latest_start["time_mins"])
                )
                if latest_start is None or cand_rank >= prev_rank or newer_direct_override:
                    latest_start = {
                        "kind": "start_site",
                        "intent": intent,
                        "author": author,
                        "site": s_site,
                        "time_mins": tm,
                        "time_label": fmt_minutes_12h(tm) if tm is not None else "",
                        "source": "teams",
                        "channel": chat_title[:40],
                        "title": today_txt[:140],
                        "priority": cand_prio,
                        "resolved_via": resolved_via,
                        "msg_order": idx,
                        "captured_at": now_iso,
                    }

        # 2. Live Teams mobility updates ("at <Site> now" / "heading to <Site> now" / short reply "on my way")
        if not is_other_day:
            mob_kind, mob_site = extract_live_mobility_from_text(txt, zone_cfg)
            if not mob_site and self_post and SHORT_THREAD_REPLY_START_RE.search(txt) and (idx - ctx_idx) <= 4 and ctx_site:
                if is_midday_msg or re.search(r"\b(?:on\s+my\s+way|omw|head(?:ing|ed)\s+(?:there|over)|swing\s+by)\b", txt, re.I):
                    mob_kind, mob_site = "en_route", ctx_site
            if mob_site:
                if self_post:
                    prev_mob_rank = (
                        int(latest_live_mob.get("time_mins") if latest_live_mob.get("time_mins") is not None else -1),
                        int(latest_live_mob.get("msg_order") or -1),
                    ) if latest_live_mob else (-1, -1)
                    if latest_live_mob is None or (tm if tm is not None else -1, idx) >= prev_mob_rank:
                        latest_live_mob = {
                            "kind": "live_teams_location",
                            "mobility_kind": mob_kind,
                            "author": author,
                            "site": mob_site,
                            "time_mins": tm,
                            "time_label": fmt_minutes_12h(tm) if tm is not None else "",
                            "source": "teams",
                            "channel": chat_title[:40],
                            "title": txt[:140],
                            "msg_order": idx,
                            "captured_at": now_iso,
                        }
                elif author:
                    # Teammate live movement -> teammate coverage ONLY, never overrides tech's location!
                    found.append({
                        "kind": "teammate_coverage",
                        "intent": "solo_teammate_status",
                        "author": author,
                        "site": mob_site,
                        "time_mins": tm,
                        "time_label": fmt_minutes_12h(tm) if tm is not None else "",
                        "source": "teams",
                        "channel": chat_title[:40],
                        "title": txt[:140],
                        "captured_at": now_iso,
                    })

        if mentioned_site:
            ctx_site = mentioned_site
            ctx_ticket = mentioned_ticket
            ctx_idx = idx

        tm_meet = parse_time_to_minutes(txt)
        if tm_meet is not None and MEETUP_HINT_RE.search(txt) and not is_other_day:
            m_site = find_site_in_text_ordered(txt, zone_cfg)
            if m_site:
                found.append({
                    "kind": "meetup",
                    "author": author,
                    "site": m_site,
                    "time_mins": tm_meet,
                    "time_label": fmt_minutes_12h(tm_meet),
                    "source": "teams",
                    "channel": chat_title[:40],
                    "title": txt[:140],
                    "captured_at": now_iso,
                })

        # Capture Teams delivery signals (Pattern 1 hashtag + Pattern 2 natural-language announcement)
        has_ht = _has_delivery_hashtag(txt, zone_cfg)
        has_nl = bool(TEAMS_DELIVERY_NL_RE.search(txt))
        if has_ht or has_nl:
            d_site = find_site_in_text_ordered(txt, zone_cfg)
            tref = eng.extract_ticket_ref(txt)
            if d_site or tref or has_ht:
                found.append({
                    "kind": "delivery_notice",
                    "signal_pattern": "hashtag" if has_ht else "teams_nl",
                    "also_teams_nl": has_nl,
                    "author": author,
                    "site": d_site or "",
                    "ticket_ref": tref,
                    "source": "teams",
                    "channel": chat_title[:40],
                    "title": txt[:180],
                    "captured_at": now_iso,
                })

    if latest_live_mob:
        found.insert(0, latest_live_mob)
    if latest_start:
        found.insert(0, latest_start)

    existing = [
        s for s in (state.get("route_signals") or [])
        if not (s.get("source") == "teams" and s.get("channel") == chat_title[:40])
    ]
    if found or len(existing) != len(state.get("route_signals") or []):
        seen_keys: set[tuple[Any, ...]] = set()
        merged: list[dict[str, Any]] = []
        for sig in existing + found:
            key = (sig.get("kind"), sig.get("site"), sig.get("ticket_ref"), sig.get("author"), sig.get("time_mins"), sig.get("source"), sig.get("mobility_kind"))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            merged.append(sig)
        state["route_signals"] = merged[-40:]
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
    live_teams_candidates: list[dict[str, Any]] = []
    now_dt = _SELFTEST_NOW_DT or datetime.datetime.now()
    sf_cfg = zone_cfg.get("start_forecaster") or {}
    freshness_hours = int(sf_cfg.get("teams_freshness_hours") or 14)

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

    confirmed_dir_site = str(ov.get("confirmed_directive_site") or "").strip().lower()
    dismissed_dir_sites = {str(x).strip().lower() for x in (ov.get("dismissed_directive_sites") or [])}
    teammate_coverage: list[dict[str, Any]] = []
    seen_cov: set[tuple[str, str]] = set()

    if ov.get("start_site"):
        start_candidates.append({
            "site": str(ov["start_site"]),
            "source": "manual",
            "intent": "manual_override",
            "provenance_badge": "",
            "needs_confirmation": False,
            "reason": f"Manual start-of-day override ({ov['start_site']})",
            "time_mins": None,
            "time_label": "",
            "priority": 100,
        })

    for sname, tval in (ov.get("pinned_times") or {}).items():
        tm = parse_time_to_minutes(str(tval))
        if tm is not None and sname:
            _add_meetup(str(sname), tm, f"Pinned arrival / meetup ({fmt_minutes_12h(tm)})", "manual", 30)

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

    state_date = str(state.get("date") or "")
    for sig in state.get("route_signals") or []:
        if not isinstance(sig, dict):
            continue
        cap_raw = str(sig.get("captured_at") or "").strip()
        if cap_raw and state_date:
            try:
                cap_dt = datetime.datetime.fromisoformat(cap_raw)
                if cap_dt <= now_dt and cap_dt.date().isoformat() < state_date:
                    if (now_dt - cap_dt).total_seconds() > max(4, freshness_hours) * 3600:
                        continue
            except Exception:
                pass
        site = str(sig.get("site") or "")
        if sig.get("kind") == "teammate_coverage" and site:
            raw_who = str(sig.get("author") or "").strip()
            if raw_who.lower() in GENERIC_AUTHOR_PLACEHOLDERS:
                raw_who = ""
            who = clean_fn(raw_who or "Teammate")[:40]
            ck = (who.lower(), site.lower())
            if ck not in seen_cov:
                seen_cov.add(ck)
                teammate_coverage.append({
                    "teammate": who,
                    "site": site,
                    "time_label": str(sig.get("time_label") or ""),
                    "channel": str(sig.get("channel") or "Teams"),
                    "note": clean_fn(str(sig.get("title") or ""))[:110],
                })
            continue
        if not site:
            continue
        if sig.get("kind") == "live_teams_location":
            live_teams_candidates.append({
                "site": site,
                "mobility_kind": str(sig.get("mobility_kind") or "en_route"),
                "time_mins": sig.get("time_mins"),
                "time_label": str(sig.get("time_label") or ""),
                "channel": str(sig.get("channel") or "Teams"),
                "title": clean_fn(str(sig.get("title") or ""))[:115],
                "captured_at": str(sig.get("captured_at") or ""),
                "msg_order": int(sig.get("msg_order") or 0),
            })
            continue
        if sig.get("kind") == "start_site":
            intent = str(sig.get("intent") or "self_authored")
            if intent == "solo_teammate_status":
                continue
            if intent == "group_or_relayed_directive" and site.lower() in dismissed_dir_sites:
                continue
            is_confirmed = (intent == "group_or_relayed_directive" and site.lower() == confirmed_dir_site)
            author_lbl = clean_fn(str(sig.get("author") or "")).strip()
            chan_lbl = str(sig.get("channel") or "chat")
            prov_badge = ""
            if intent == "group_or_relayed_directive":
                prov_badge = f"Group / Coordinator Directive • {author_lbl + ' in ' if author_lbl else ''}{chan_lbl}"
            elif intent == "direct_assignment":
                prov_badge = f"Direct Assignment • {author_lbl or chan_lbl}"
            elif intent == "self_authored":
                tl = str(sig.get("time_label") or "").strip()
                rv = str(sig.get("resolved_via") or "")
                via = " (thread reply)" if rv == "thread_context" else (" (ticket ref)" if rv == "ticket_ref" else "")
                prov_badge = f"Confirmed from your {tl + ' ' if tl else ''}Teams message{via}"
            start_candidates.append({
                "site": site,
                "source": str(sig.get("source") or "teams"),
                "intent": intent,
                "provenance_badge": prov_badge,
                "needs_confirmation": bool(intent == "group_or_relayed_directive" and not is_confirmed),
                "confirmed": is_confirmed,
                "reason": clean_fn(f"Teams start anchor ({chan_lbl}): {sig.get('title') or site}")[:115],
                "time_mins": sig.get("time_mins"),
                "time_label": str(sig.get("time_label") or ""),
                "msg_order": int(sig.get("msg_order") or 0),
                "captured_at": str(sig.get("captured_at") or ""),
                "priority": 92 if is_confirmed else int(sig.get("priority") or 80),
            })
        elif sig.get("kind") == "meetup" and sig.get("time_mins") is not None:
            _add_meetup(site, int(sig["time_mins"]), str(sig.get("title") or "Teams meetup"), "teams", 30)

    channels_with_signals = {
        str(sig.get("channel") or "").lower()
        for sig in (state.get("route_signals") or [])
        if isinstance(sig, dict) and sig.get("source") == "teams" and sig.get("channel")
    }
    for c in comms:
        if c.get("checked"):
            continue
        cid_str = str(c.get("id") or "")
        blob = f"{c.get('title') or ''} {c.get('snippet') or ''}"
        if _message_targets_other_day(blob, str(c.get("seen_at") or ""), now_dt=now_dt, freshness_hours=freshness_hours):
            continue
        src_raw = str(c.get("source") or "teams").lower()
        src_tag = "teams" if src_raw.startswith("teams") else "outlook"
        c_author = str(c.get("author") or "").strip()
        if c_author.lower() in GENERIC_AUTHOR_PLACEHOLDERS:
            c_author = ""
        chan_low = str(c.get("channel_name") or "").lower()
        today_only_sents = [
            s.strip() for s in re.split(r"[.;\n]+", blob)
            if s.strip() and not _message_targets_tomorrow(s, str(c.get("seen_at") or ""), now_dt=now_dt)
        ]
        today_blob = ". ".join(today_only_sents).strip()
        s_site = extract_start_site_from_text(today_blob, zone_cfg, now_dt=now_dt) if today_blob else ""
        if s_site:
            intent = classify_teams_location_intent(c_author, today_blob, zone_cfg, is_dm=bool(c.get("is_dm", False)))
            if intent == "solo_teammate_status":
                who = clean_fn(c_author or "Teammate")[:40]
                ck = (who.lower(), s_site.lower())
                if ck not in seen_cov:
                    seen_cov.add(ck)
                    teammate_coverage.append({
                        "teammate": who,
                        "site": s_site,
                        "time_label": "",
                        "channel": str(c.get("channel_name") or src_tag.title()),
                        "note": clean_fn(blob)[:110],
                    })
            elif cid_str.startswith(("teams-adhoc-", "teams-unread-")) and (chan_low in channels_with_signals or not c_author):
                # Never let an unattributed LLM/unread task summary recreate a start candidate over structured thread signals
                pass
            elif not (intent == "group_or_relayed_directive" and s_site.lower() in dismissed_dir_sites):
                is_confirmed = (intent == "group_or_relayed_directive" and s_site.lower() == confirmed_dir_site)
                prov_badge = (
                    f"Group / Coordinator Directive • {c.get('channel_name') or src_tag.title()}"
                    if intent == "group_or_relayed_directive"
                    else ""
                )
                start_candidates.append({
                    "site": s_site,
                    "source": src_tag,
                    "intent": intent,
                    "provenance_badge": prov_badge,
                    "needs_confirmation": bool(intent == "group_or_relayed_directive" and not is_confirmed),
                    "confirmed": is_confirmed,
                    "reason": clean_fn(f"{src_tag.title()} start anchor: {c.get('title') or s_site}")[:115],
                    "time_mins": parse_time_to_minutes(blob),
                    "time_label": "",
                    "msg_order": 0,
                    "captured_at": str(c.get("seen_at") or ""),
                    "priority": 92 if is_confirmed else (75 if src_tag == "teams" else 60),
                })
        tm = parse_time_to_minutes(blob)
        if tm is not None and MEETUP_HINT_RE.search(blob):
            m_site = str(c.get("site") or "")
            if not m_site or m_site == "Unmapped / District":
                m_site = find_site_in_text_ordered(blob, zone_cfg)
            if m_site and m_site != "Unmapped / District":
                _add_meetup(m_site, tm, str(c.get("title") or "Scheduled meetup"), src_tag, 30)

    def _cap_epoch(iso_val: Any) -> float:
        s = str(iso_val or "").strip()
        if not s:
            return 0.0
        try:
            return datetime.datetime.fromisoformat(s).timestamp()
        except Exception:
            return 0.0

    start_candidates.sort(
        key=lambda x: (
            int(x.get("priority") or 0),
            int(x.get("time_mins") if x.get("time_mins") is not None else -1),
            int(x.get("msg_order") or 0),
            _cap_epoch(x.get("captured_at")),
        ),
        reverse=True,
    )
    live_teams_candidates.sort(
        key=lambda x: (
            int(x.get("time_mins") if x.get("time_mins") is not None else (_iso_to_minutes(str(x.get("captured_at") or "")) or -1)),
            int(x.get("msg_order") or 0),
            _cap_epoch(x.get("captured_at")),
        ),
        reverse=True,
    )
    meetups.sort(key=lambda x: (x["time_mins"], x["site"]))
    meetups_by_site: dict[str, list[dict[str, Any]]] = {}
    for m in meetups:
        meetups_by_site.setdefault(m["site"], []).append(m)

    return {
        "start_anchor": start_candidates[0] if start_candidates else None,
        "start_candidates": start_candidates[:5],
        "live_teams_location": live_teams_candidates[0] if live_teams_candidates else None,
        "teammate_site_coverage": teammate_coverage,
        "meetups": meetups,
        "meetups_by_site": meetups_by_site,
    }


def estimate_stay_minutes(
    card: dict[str, Any],
    site_meetups: list[dict[str, Any]],
    site_comms: list[dict[str, Any]],
    routing_cfg: dict[str, Any],
    override_mins: int | None = None,
) -> int:
    if override_mins and int(override_mins) >= 10:
        return min(120, int(override_mins))

    tiers = routing_cfg.get("tier_minutes") or DEFAULT_ROUTING_CFG["tier_minutes"]
    open_tix = [t for t in card.get("tickets", []) if not t.get("checked") and not t.get("room_done")]
    open_tix.sort(key=lambda x: (0 if x.get("prime_driver") else 1, -int(x.get("impact_score") or 0)))

    total = 0.0
    for idx, t in enumerate(open_tix):
        if t.get("deprioritized"):
            base = float(tiers.get("deprioritized", 5))
        else:
            base = float(tiers.get(str(t.get("impact_tier") or "P2"), 12))
        weight = 1.0 if idx < 3 else (0.35 if idx < 7 else 0.15)
        total += base * weight

    open_comms = [c for c in site_comms if not c.get("checked")]
    total += min(15.0, len(open_comms) * 6.0)

    meetup_mins = sum(int(m.get("duration_mins") or routing_cfg.get("meetup_default_mins", 30)) for m in site_meetups)
    if meetup_mins:
        total = max(total, float(meetup_mins) + min(20.0, len(open_tix) * 6.0))

    min_stay = int(routing_cfg.get("default_stay_mins", 15))
    max_stay = int(routing_cfg.get("max_stay_mins", 75))
    if total <= 0:
        return min_stay
    return max(min_stay, min(max_stay, int(round(total))))


def build_corridor_morning_check(
    active_pool: list[dict[str, Any]],
    start_anchor: dict[str, Any] | None,
    zone_cfg: dict[str, Any],
) -> dict[str, Any]:
    """Build compact 3-Tier Outward Commute Corridor morning summary (Tier 1 -> Tier 1B -> Tier 2 -> Tier 3)."""
    cc = zone_cfg.get("commute_corridor")
    enabled = bool(isinstance(cc, dict) and cc.get("enabled", True) and (cc.get("tier_1_gateways") or cc.get("tier_2_feeders")))
    if not enabled:
        return {"enabled": False, "summary_line": "", "recommended_corridor_start": "", "recommended_tier_label": "", "tiers": {}}

    tiers: dict[str, list[dict[str, Any]]] = {"tier_1": [], "tier_1b": [], "tier_2": [], "tier_3": []}
    for c in active_pool:
        non_dep = [t for t in c.get("tickets", []) if not t.get("checked") and not t.get("deprioritized")]
        if not non_dep and not c.get("meetups") and not c.get("open_comms_count"):
            continue
        tid = c.get("corridor_tier") or "tier_3"
        bucket = "tier_3" if tid in ("tier_3", "tier_3_hub", "unconfigured") else tid
        tiers.setdefault(bucket, []).append({
            "site": c["site"],
            "open_count": c.get("open_count", 0),
            "p0_count": c.get("p0_count", 0),
            "p1_count": c.get("p1_count", 0),
            "max_impact_score": c.get("max_impact_score", 0),
        })

    for b in tiers.values():
        b.sort(key=lambda x: (-x["p0_count"], -x["p1_count"], -x["max_impact_score"], x["site"]))

    rec_site = ""
    rec_lbl = ""
    if not start_anchor:
        for bk, lbl in (
            ("tier_1", "Tier 1 Home-Corridor Gateway"),
            ("tier_1b", "Tier 1B Straight-Shot Extension"),
            ("tier_2", "Tier 2 Outward Feeder"),
        ):
            if tiers.get(bk):
                rec_site = tiers[bk][0]["site"]
                rec_lbl = lbl
                break

    parts: list[str] = []
    for bk, short in (("tier_1", "T1 Gateways"), ("tier_1b", "T1B Extension"), ("tier_2", "T2 Feeders"), ("tier_3", "T3 Hub/Outer")):
        items = tiers.get(bk) or []
        if items:
            names = ", ".join(f"{x['site']} ({x['open_count']})" for x in items[:3])
            parts.append(f"{short}: {names}")
    summary = " -> ".join(parts) if parts else "Zero gateway/feeder stops needing morning pickup."
    return {
        "enabled": True,
        "recommended_corridor_start": rec_site,
        "recommended_tier_label": rec_lbl,
        "summary_line": summary,
        "tiers": tiers,
    }


def detect_staged_deliveries(
    state: dict[str, Any],
    tickets: list[dict[str, Any]],
    comms: list[dict[str, Any]],
    zone_cfg: dict[str, Any],
    today_cards: list[dict[str, Any]],
    teammate_coverage: list[dict[str, Any]],
    clean_fn,
) -> list[dict[str, Any]]:
    """Detect, correlate & deduplicate staged hub/SDS deliveries across all 3 real-world signals:
    (1) `#delivery` + configured `zone_tags` hashtag markers
    (2) Natural-language Teams delivery notices
    (3) Ticket conversation / internal notes across BOTH assigned and shared zone queues
    """
    dl_cfg = zone_cfg.get("delivery_logistics") or {}
    if not dl_cfg.get("enabled", True):
        return []
    hub_site = str(dl_cfg.get("pickup_hub_site") or (zone_cfg.get("morning_brief") or {}).get("planning_space_label") or "Support Hub")
    ov = ensure_route_overrides(state)
    status_map: dict[str, str] = ov.get("delivery_statuses") or {}

    records: dict[str, dict[str, Any]] = {}

    def _upsert(key: str, *, ticket_id: str, dest_site: str, summary: str, pattern: str, assigned_to_me: bool, assignee: str, url: str = "") -> None:
        rec = records.get(key)
        if rec is None:
            rec = {
                "delivery_id": key,
                "ticket_id": ticket_id,
                "destination_site": dest_site or "Unmapped / Zone Site",
                "pickup_hub_site": hub_site,
                "item_summary": clean_fn(summary)[:150],
                "signals_matched": [],
                "assigned_to_me": assigned_to_me,
                "assignee": clean_fn(assignee) if assignee else "Unassigned",
                "url": url,
            }
            records[key] = rec
        if pattern not in rec["signals_matched"]:
            rec["signals_matched"].append(pattern)
        if ticket_id and not rec["ticket_id"]:
            rec["ticket_id"] = ticket_id
        if dest_site and (not rec["destination_site"] or rec["destination_site"] == "Unmapped / Zone Site"):
            rec["destination_site"] = dest_site
        if assigned_to_me:
            rec["assigned_to_me"] = True
        if url and not rec["url"]:
            rec["url"] = url

    # Scan tickets (BOTH assigned_to_me AND shared zone queue!)
    ticket_by_norm: dict[str, dict[str, Any]] = {}
    for t in tickets:
        if t.get("checked"):
            continue
        tid = str(t.get("id") or "").strip()
        tnorm = tid.lstrip("#").lstrip("0") or tid
        if tnorm:
            ticket_by_norm[tnorm] = t
        blob = f"{t.get('subject', '')} {t.get('snippet', '')} {t.get('internal_notes', '')}"
        has_ht = _has_delivery_hashtag(blob, zone_cfg)
        has_notes = _has_sds_staging_keywords(blob, zone_cfg)
        if has_ht or has_notes:
            key = f"tkt-{tnorm}" if tnorm else f"site-{(t.get('site') or 'zone').lower()}"
            if has_ht:
                _upsert(
                    key,
                    ticket_id=tid,
                    dest_site=str(t.get("site") or ""),
                    summary=str(t.get("subject") or blob),
                    pattern="hashtag",
                    assigned_to_me=bool(t.get("assigned_to_me")),
                    assignee=str(t.get("assignee") or "Unassigned"),
                    url=str(t.get("url") or ""),
                )
            if has_notes:
                _upsert(
                    key,
                    ticket_id=tid,
                    dest_site=str(t.get("site") or ""),
                    summary=str(t.get("subject") or blob),
                    pattern="ticket_notes",
                    assigned_to_me=bool(t.get("assigned_to_me")),
                    assignee=str(t.get("assignee") or "Unassigned"),
                    url=str(t.get("url") or ""),
                )

    # Scan Teams route_signals (`delivery_notice`) + active comms_tasks
    chat_items: list[dict[str, Any]] = []
    for sig in state.get("route_signals") or []:
        if isinstance(sig, dict) and sig.get("kind") == "delivery_notice":
            chat_items.append({
                "text": str(sig.get("title") or ""),
                "site": str(sig.get("site") or ""),
                "ticket_ref": str(sig.get("ticket_ref") or ""),
                "author": str(sig.get("author") or ""),
                "url": "",
            })
    for c in comms:
        if c.get("checked"):
            continue
        if str(c.get("source") or "").lower().startswith("teams"):
            blob = f"{c.get('title', '')} {c.get('snippet', '')}"
            chat_items.append({
                "text": blob,
                "site": str(c.get("site") or ""),
                "ticket_ref": str(c.get("ticket_ref") or "") or eng.extract_ticket_ref(blob),
                "author": str(c.get("author") or ""),
                "url": str(c.get("url") or ""),
            })

    for ci in chat_items:
        txt = ci["text"]
        has_ht = _has_delivery_hashtag(txt, zone_cfg)
        has_nl = bool(TEAMS_DELIVERY_NL_RE.search(txt))
        if not (has_ht or has_nl):
            continue
        tref_raw = str(ci["ticket_ref"] or "").strip()
        tnorm = tref_raw.lstrip("#").lstrip("0") or tref_raw
        matched_t = ticket_by_norm.get(tnorm) if tnorm else None
        dsite = (matched_t.get("site") if matched_t else "") or ci["site"] or find_site_in_text_ordered(txt, zone_cfg)
        # Correlate with an already-detected ticket at the same destination site if ticket # wasn't pasted in chat!
        key = ""
        if tnorm:
            key = f"tkt-{tnorm}"
        elif dsite:
            existing_for_site = next(
                (k for k, v in records.items() if str(v.get("destination_site") or "").lower() == dsite.lower()),
                "",
            )
            key = existing_for_site or f"site-{dsite.lower().replace(' ', '-')}"
        else:
            key = f"msg-{abs(hash(txt[:60])) % 100000}"

        asg_me = bool(matched_t.get("assigned_to_me")) if matched_t else False
        asg_who = str(matched_t.get("assignee") if matched_t else (ci["author"] or "Shared Zone"))
        summary_txt = str(matched_t.get("subject") if matched_t else txt)
        if has_ht:
            _upsert(key, ticket_id=tref_raw, dest_site=dsite, summary=summary_txt, pattern="hashtag", assigned_to_me=asg_me, assignee=asg_who, url=ci["url"])
        if has_nl:
            _upsert(key, ticket_id=tref_raw, dest_site=dsite, summary=summary_txt, pattern="teams_nl", assigned_to_me=asg_me, assignee=asg_who, url=ci["url"])

    # Compute route-aware pickup recommendation & teammate cross-check
    today_sites_lower = {c["site"].lower() for c in today_cards}
    passes_beyond_feeders = any((c.get("corridor_rank") or 4) >= 3 for c in today_cards)
    visits_hub = hub_site.lower() in today_sites_lower
    cov_by_site = {str(tc.get("site") or "").lower(): tc.get("teammate") or "Teammate" for tc in teammate_coverage}

    out: list[dict[str, Any]] = []
    for key, rec in records.items():
        dest = rec["destination_site"]
        dest_low = dest.lower()
        dest_on_route = dest_low in today_sites_lower

        if dest_on_route and (passes_beyond_feeders or visits_hub):
            rec_label = "Pick Up Today on Route"
            rec_code = "pick_up_today"
            rec_reason = f"Route passes outward feeder/hub zone toward {dest} today."
        elif dest_on_route or (len(today_cards) <= 4 and passes_beyond_feeders):
            rec_label = "Defer to Later Today"
            rec_code = "later_today"
            rec_reason = f"Morning stays in inner corridor; swing by {hub_site} later today if heading toward {dest}."
        else:
            rec_label = "Defer to Another Day"
            rec_code = "another_day"
            rec_reason = f"{dest} is not on today's active stop loop — batch pickup next outward run."

        teammate_hint = ""
        tm_at_dest = cov_by_site.get(dest_low, "")
        tm_at_hub = cov_by_site.get(hub_site.lower(), "")
        asg_raw = rec.get("assignee", "")
        non_me_assignee = bool(asg_raw and asg_raw.lower() not in {"unassigned", "shared zone"} and not rec["assigned_to_me"])

        if tm_at_dest:
            teammate_hint = f"{tm_at_dest} is covering {dest} today — likely to grab or easy handoff."
        elif tm_at_hub:
            teammate_hint = f"{tm_at_hub} is starting near {hub_site} — can coordinate pickup."
        elif non_me_assignee and dest_on_route:
            teammate_hint = f"Assigned to {asg_raw}, and you're visiting {dest} today — offer to grab for teammate?"
        elif non_me_assignee:
            teammate_hint = f"Held by teammate ({asg_raw}) in zone queue."

        pill_val = status_map.get(key, "")
        rec.update({
            "recommendation": rec_label,
            "recommendation_code": rec_code,
            "recommendation_reason": rec_reason,
            "teammate_hint": teammate_hint,
            "status_pill": pill_val,
        })
        out.append(rec)

    prio_rec = {"pick_up_today": 0, "later_today": 1, "another_day": 2}
    out.sort(key=lambda r: (prio_rec.get(r["recommendation_code"], 3), 0 if r["assigned_to_me"] else 1, r["destination_site"]))
    return out


def _get_start_forecaster_cfg(zone_cfg: dict[str, Any]) -> dict[str, Any]:
    raw = zone_cfg.get("start_forecaster") or {}
    weights = dict(DEFAULT_START_FORECASTER_WEIGHTS)
    if isinstance(raw.get("weights"), dict):
        for k, v in raw["weights"].items():
            if k in weights:
                try:
                    weights[k] = int(v)
                except (TypeError, ValueError):
                    pass
    return {
        "enabled": bool(raw.get("enabled", True)),
        "teams_freshness_hours": int(raw.get("teams_freshness_hours") or 14),
        "midday_pivot_after_mins": int(raw.get("midday_pivot_after_mins") or 105),
        "weights": weights,
    }


def _get_mobility_autofollow_cfg(zone_cfg: dict[str, Any]) -> dict[str, Any]:
    raw = zone_cfg.get("mobility_autofollow") or {}
    return {
        "enabled": bool(raw.get("enabled", DEFAULT_MOBILITY_AUTOFOLLOW_CFG["enabled"])),
        "sse_heartbeat_sec": max(5, min(60, int(raw.get("sse_heartbeat_sec") or DEFAULT_MOBILITY_AUTOFOLLOW_CFG["sse_heartbeat_sec"]))),
        "fallback_poll_sec": max(5, min(120, int(raw.get("fallback_poll_sec") or DEFAULT_MOBILITY_AUTOFOLLOW_CFG["fallback_poll_sec"]))),
        "interaction_hold_ms": max(1000, min(15000, int(raw.get("interaction_hold_ms") or DEFAULT_MOBILITY_AUTOFOLLOW_CFG["interaction_hold_ms"]))),
    }


def _visited_pickup_hub_yesterday_eod(profile_dir: pathlib.Path | None, zone_cfg: dict[str, Any], yest_iso: str) -> bool:
    """Check gitignored location_log.json (site name + time only, zero GPS) to see if tech visited pickup_hub_site yesterday >= 2:00 PM."""
    if profile_dir is None:
        return False
    dl_cfg = zone_cfg.get("delivery_logistics") or {}
    hub_low = str(
        dl_cfg.get("pickup_hub_site")
        or (zone_cfg.get("morning_brief") or {}).get("planning_space_label")
        or ""
    ).strip().lower()
    if not hub_low:
        return False
    log_p = eng.dispatch_dir(profile_dir) / "location_log.json"
    if not log_p.exists():
        return False
    try:
        raw = json.loads(log_p.read_text(encoding="utf-8-sig"))
    except Exception:
        return False
    if not isinstance(raw, dict):
        return False
    prev_eod = raw.get("previous_eod_hub_visit")
    if isinstance(prev_eod, dict) and str(prev_eod.get("date") or "") == yest_iso:
        if str(prev_eod.get("site") or "").strip().lower() == hub_low:
            return True
    if str(raw.get("date") or "") == yest_iso:
        for ev in (raw.get("events") or []):
            if not isinstance(ev, dict):
                continue
            if str(ev.get("site") or "").strip().lower() == hub_low:
                ev_mins = _iso_to_minutes(str(ev.get("time") or ""))
                if ev_mins is None or ev_mins >= 14 * 60:
                    return True
    return False


def compute_likely_start_forecast(
    *,
    active_pool: list[dict[str, Any]],
    zone_cfg: dict[str, Any],
    promises_by_site: dict[str, list[dict[str, Any]]],
    teammate_coverage: list[dict[str, Any]],
    now_dt: datetime.datetime,
    profile_dir: pathlib.Path | None = None,
    route_signals: list[dict[str, Any]] | None = None,
    active_meeting_sites: list[str] | None = None,
) -> dict[str, Any]:
    """Calibrated Ticket-Implied & Pattern-Learned Likely-Start Forecaster.
    Blends (1) commitments & recently self-touched / EOD delivery carryover tickets,
    (2) overnight/morning P0/P1 urgency weighted by the 3-Tier Outward Commute Corridor,
    (3) historical start-location habits (weekday & pre-meeting patterns),
    and (4) same-building quick-win cluster density + SDS alignment minus teammate coverage.
    """
    cfg = _get_start_forecaster_cfg(zone_cfg)
    pattern_prof = _fc.compute_start_pattern_profile(profile_dir, zone_cfg, now_dt, active_meeting_sites=active_meeting_sites)
    pattern_scores = pattern_prof.get("site_scores") or {}
    if not cfg.get("enabled", True) or (not active_pool and not pattern_scores):
        return {
            "enabled": bool(cfg.get("enabled", True)),
            "site": "",
            "score": 0,
            "confidence": "low",
            "provenance_label": "",
            "reasons": [],
            "candidates": [],
            "pattern_profile": pattern_prof,
        }

    w = cfg["weights"]
    tm_sites = {str(tc.get("site") or "").strip().lower() for tc in teammate_coverage if tc.get("site")}
    today_iso = now_dt.date().isoformat()
    yest_iso = (now_dt.date() - datetime.timedelta(days=1)).isoformat()
    hub_eod_yesterday = _visited_pickup_hub_yesterday_eod(profile_dir, zone_cfg, yest_iso)
    has_delivery_run_hint = any(
        isinstance(s, dict) and s.get("kind") == "delivery_start_hint"
        for s in (route_signals or [])
    )

    scored: list[dict[str, Any]] = []
    for card in active_pool:
        sname = str(card.get("site") or "")
        if not sname:
            continue
        sl = sname.lower()
        open_tix = [t for t in (card.get("tickets") or []) if not t.get("checked")]
        non_dep = [t for t in open_tix if not t.get("deprioritized")]
        site_promises = promises_by_site.get(sl, [])
        if not non_dep and not site_promises and not card.get("meetups"):
            continue

        score = 0
        reasons: list[str] = []

        # 1. Persistent commitments (morning/today vs next_visit)
        today_pr = [p for p in site_promises if str(p.get("trigger") or "") == "today"]
        next_pr = [p for p in site_promises if str(p.get("trigger") or "") == "next_visit"]
        if today_pr:
            score += w["morning_commitment"]
            reasons.append(f"{len(today_pr)} today promise(s)")
        elif next_pr:
            score += w["next_visit_commitment"]
            reasons.append(f"{len(next_pr)} next-visit promise(s)")

        # 2. Recent self-touch, EOD pickup carryover, and self-assigned active tickets
        touched_tids: list[str] = []
        carryover_tids: list[str] = []
        my_active = [t for t in non_dep if t.get("assigned_to_me")]
        for t in my_active:
            tid = str(t.get("id") or "")
            blob = f"{t.get('subject') or ''} {t.get('snippet') or ''} {t.get('internal_notes') or ''}"
            is_deliv_tkt = bool(
                eng.SUPPLY_DELIVERY_RE.search(blob)
                or _has_delivery_hashtag(blob, zone_cfg)
                or _has_sds_staging_keywords(blob, zone_cfg)
            )
            if EOD_PICKUP_CARRYOVER_RE.search(blob) or (is_deliv_tkt and (hub_eod_yesterday or has_delivery_run_hint)):
                carryover_tids.append(tid)
            if t.get("last_touched_by_me") or t.get("self_commented"):
                touched_tids.append(tid)
            else:
                upd = str(t.get("updated_at") or t.get("last_activity_at") or "")
                if upd.startswith(today_iso) or upd.startswith(yest_iso):
                    if t.get("internal_notes") or int(t.get("days_waiting") or 0) == 0:
                        touched_tids.append(tid)
        if carryover_tids:
            score += w["eod_pickup_carryover"]
            reasons.append(f"EOD delivery carryover (#{carryover_tids[0]})")
        if touched_tids:
            score += w["recent_self_touch"]
            reasons.append(f"your recent activity on #{touched_tids[0]}")
        if my_active:
            score += w["self_assigned_active"]
            if not touched_tids and not carryover_tids:
                reasons.append(f"your active ticket #{my_active[0].get('id')}")

        # 3. Overnight/morning P0 classroom/security & P1 urgent tickets
        p0_tix = [t for t in non_dep if t.get("impact_tier") == "P0" or t.get("prime_kind") in ("security", "network", "classroom")]
        p1_tix = [t for t in non_dep if t.get("impact_tier") == "P1" and t not in p0_tix]
        if p0_tix:
            score += w["overnight_p0_classroom"]
            reasons.append(f"{len(p0_tix)} P0/classroom ticket(s)")
        elif p1_tix:
            score += w["p1_urgent_window"]
            reasons.append(f"{len(p1_tix)} P1 urgent ticket(s)")
        fresh_tix = [
            t for t in non_dep
            if str(t.get("created_at") or "").startswith(today_iso)
            or (str(t.get("created_at") or "").startswith(yest_iso) and t.get("impact_tier") in ("P0", "P1"))
        ]
        if fresh_tix:
            score += w["fresh_ticket_bonus"]

        # 4. 3-Tier Outward Commute Corridor alignment
        ctier = str(card.get("corridor_tier") or "tier_3")
        tier_w = {
            "tier_1": (w["corridor_tier_1"], "corridor gateway"),
            "tier_1b": (w["corridor_tier_1b"], "corridor extension"),
            "tier_2": (w["corridor_tier_2"], "Tier 2 feeder"),
            "tier_3": (w["corridor_tier_3"], ""),
            "tier_3_hub": (w["corridor_tier_3"], ""),
        }.get(ctier, (0, ""))
        if tier_w[0] > 0:
            score += tier_w[0]
            if tier_w[1]:
                reasons.append(tier_w[1])

        # 5. Same-building quick-win cluster density & SDS pickup alignment
        quick_cnt = len(non_dep)
        if quick_cnt >= 2:
            q_bonus = min(w["quick_win_cluster_cap"], (quick_cnt - 1) * w["quick_win_cluster_step"])
            score += q_bonus
            reasons.append(f"{quick_cnt} open items cluster")
        has_sds = any(
            _has_delivery_hashtag(f"{t.get('subject') or ''} {t.get('snippet') or ''} {t.get('internal_notes') or ''}", zone_cfg)
            or _has_sds_staging_keywords(f"{t.get('subject') or ''} {t.get('snippet') or ''} {t.get('internal_notes') or ''}", zone_cfg)
            for t in open_tix
        )
        if has_sds and ctier in ("tier_1", "tier_1b", "tier_2"):
            score += w["sds_pickup_alignment"]
            reasons.append("SDS delivery alignment")

        # 6. Historical start-location habit (weekday + pre-meeting pattern)
        pat_hit = pattern_scores.get(sl)
        if pat_hit and int(pat_hit.get("bonus") or 0) > 0:
            score += int(pat_hit["bonus"])
            if pat_hit.get("reason"):
                reasons.append(str(pat_hit["reason"]))

        # 7. Teammate coverage penalty (skip doubling up unless the technician has direct P0/meetup/commitment)
        if sl in tm_sites and not card.get("meetups") and not carryover_tids and not today_pr:
            score = max(0, score - w["teammate_coverage_penalty"])
            reasons.append("teammate already covering (-)")

        if score > 0:
            scored.append({
                "site": sname,
                "score": int(score),
                "reasons": reasons[:4],
                "corridor_rank": int(card.get("corridor_rank") or 5),
                "p0_count": int(card.get("p0_count") or 0),
                "open_count": int(card.get("open_count") or 0),
            })

    # Include strong historical start sites even if they currently have 0 open tickets
    seen_scored_low = {s["site"].lower() for s in scored}
    for sl_low, pat_hit in pattern_scores.items():
        if sl_low in seen_scored_low or sl_low in tm_sites:
            continue
        p_bonus = int(pat_hit.get("bonus") or 0)
        if p_bonus >= 6:
            _, c_rank, _ = get_site_corridor_tier(pat_hit["site"], zone_cfg)
            scored.append({
                "site": pat_hit["site"],
                "score": p_bonus + (w["corridor_tier_1"] // 2 if c_rank == 1 else 0),
                "reasons": [str(pat_hit.get("reason") or "habitual start site")],
                "corridor_rank": c_rank,
                "p0_count": 0,
                "open_count": 0,
            })

    scored.sort(key=lambda x: (-x["score"], -x["p0_count"], x["corridor_rank"], x["site"]))
    if not scored:
        return {
            "enabled": True,
            "site": "",
            "score": 0,
            "confidence": "low",
            "provenance_label": "",
            "reasons": [],
            "candidates": [],
            "pattern_profile": pattern_prof,
        }

    top = scored[0]
    conf = "high" if top["score"] >= 65 else ("medium" if top["score"] >= 35 else "low")
    why_str = " + ".join(top["reasons"][:3]) if top["reasons"] else "active tickets + corridor"
    return {
        "enabled": True,
        "site": top["site"],
        "score": top["score"],
        "confidence": conf,
        "provenance_label": f"Likely Start: {top['site']} — implied by {why_str}",
        "reasons": top["reasons"],
        "candidates": [{"site": c["site"], "score": c["score"], "reasons": c["reasons"]} for c in scored[:4]],
        "pattern_profile": pattern_prof,
    }


def evaluate_start_location_conflict(
    *,
    actual_site: str,
    start_candidates: list[dict[str, Any]],
    meetups_by_site: dict[str, list[dict[str, Any]]],
    promises_by_site: dict[str, list[dict[str, Any]]],
    completed_map: dict[str, str],
    dismissed_conflicts: set[str],
    now_mins: int,
    workday_start_mins: int,
    zone_cfg: dict[str, Any],
    routing_cfg: dict[str, Any],
) -> dict[str, Any] | None:
    """Only alert when tech physically arrived at `actual_site` while a REAL hard obligation exists elsewhere:
    - Scheduled calendar/Teams/pinned meeting or meetup at another site
    - Explicit direct assignment or un-dismissed coordinator/group directive at another site
    - Open `today` commitment at another site mentioning a meetup/time/appointment
    NEVER alerts on default planning space, corridor guesses, ticket forecasts, or solo teammate status.
    """
    if not actual_site:
        return None
    act_low = actual_site.strip().lower()
    comp_low = {str(k).strip().lower() for k in completed_map.keys()}

    conflicts: list[tuple[int, dict[str, Any]]] = []

    # 1. Timed meetings / pinned arrivals at another non-completed site
    for other_site, mlist in meetups_by_site.items():
        if not other_site or other_site.lower() == act_low or other_site.lower() in comp_low:
            continue
        drive_mins, _dist = estimate_drive(actual_site, other_site, zone_cfg, routing_cfg)
        for mtg in mlist:
            m_mins = int(mtg.get("time_mins") or 0)
            if m_mins < now_mins - 15:
                continue
            slack_after_drive = m_mins - (now_mins + drive_mins)
            is_morning_window = m_mins <= workday_start_mins + 180
            if is_morning_window or slack_after_drive <= 30:
                ckey = f"{act_low}::{other_site.lower()}::meeting::{m_mins}"
                if ckey in dismissed_conflicts:
                    continue
                t_lbl = str(mtg.get("time_label") or fmt_minutes_12h(m_mins))
                title = str(mtg.get("title") or "Scheduled meeting")
                urgency = 100 if slack_after_drive <= 15 else 90
                conflicts.append((
                    urgency,
                    {
                        "active": True,
                        "actual_site": actual_site,
                        "expected_site": other_site,
                        "conflict_kind": "meeting",
                        "conflict_key": ckey,
                        "badge": f"⚠️ MEETING @ {other_site} ({t_lbl})",
                        "message": f"You arrived at {actual_site}, but you have '{title}' at {other_site} at {t_lbl} (~{drive_mins}m drive).",
                        "drive_mins": drive_mins,
                        "time_label": t_lbl,
                        "reason": title,
                        "maps_url": eng.build_maps_url([other_site], zone_cfg, origin_site=actual_site),
                    },
                ))

    # 2. Direct assignments & active coordinator/group directives at another non-completed site
    for cand in start_candidates:
        intent = str(cand.get("intent") or "")
        other_site = str(cand.get("site") or "")
        if intent not in ("direct_assignment", "group_or_relayed_directive"):
            continue
        if not other_site or other_site.lower() == act_low or other_site.lower() in comp_low:
            continue
        ckey = f"{act_low}::{other_site.lower()}::{intent}"
        if ckey in dismissed_conflicts:
            continue
        drive_mins, _dist = estimate_drive(actual_site, other_site, zone_cfg, routing_cfg)
        kind_lbl = "DIRECT ASSIGNMENT" if intent == "direct_assignment" else "COORDINATOR DIRECTIVE"
        reason_txt = str(cand.get("reason") or cand.get("provenance_badge") or f"Directed to start at {other_site}")
        t_lbl = str(cand.get("time_label") or "")
        conflicts.append((
            85 if intent == "direct_assignment" else 78,
            {
                "active": True,
                "actual_site": actual_site,
                "expected_site": other_site,
                "conflict_kind": intent,
                "conflict_key": ckey,
                "badge": f"⚠️ {kind_lbl} @ {other_site}",
                "message": f"You arrived at {actual_site}, but you were asked to start at {other_site} (~{drive_mins}m drive): {reason_txt}",
                "drive_mins": drive_mins,
                "time_label": t_lbl,
                "reason": reason_txt,
                "maps_url": eng.build_maps_url([other_site], zone_cfg, origin_site=actual_site),
            },
        ))

    # 3. Open `today` verbal/chat meetup commitment at another non-completed site
    for sl_key, plist in promises_by_site.items():
        if sl_key == act_low or sl_key in comp_low:
            continue
        for p in plist:
            if str(p.get("trigger") or "") != "today":
                continue
            summ = str(p.get("summary_display") or p.get("summary") or "")
            if not (MEETUP_HINT_RE.search(summ) or TIME_MENTION_RE.search(summ)):
                continue
            other_site = str(p.get("site") or "")
            if not other_site:
                continue
            ckey = f"{act_low}::{other_site.lower()}::planned_meetup::{p.get('id', '')}"
            if ckey in dismissed_conflicts:
                continue
            drive_mins, _dist = estimate_drive(actual_site, other_site, zone_cfg, routing_cfg)
            t_m = parse_time_to_minutes(summ)
            t_lbl = fmt_minutes_12h(t_m) if t_m is not None else ""
            conflicts.append((
                80,
                {
                    "active": True,
                    "actual_site": actual_site,
                    "expected_site": other_site,
                    "conflict_kind": "planned_meetup",
                    "conflict_key": ckey,
                    "badge": f"⚠️ PLANNED MEETUP @ {other_site}" + (f" ({t_lbl})" if t_lbl else ""),
                    "message": f"You arrived at {actual_site}, but you have a planned today commitment at {other_site} (~{drive_mins}m drive): {summ}",
                    "drive_mins": drive_mins,
                    "time_label": t_lbl,
                    "reason": summ,
                    "maps_url": eng.build_maps_url([other_site], zone_cfg, origin_site=actual_site),
                },
            ))

    if not conflicts:
        return None
    conflicts.sort(key=lambda x: -x[0])
    return conflicts[0][1]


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


_SELFTEST_NOW_DT: datetime.datetime | None = None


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
    today_iso = (_SELFTEST_NOW_DT or datetime.datetime.now()).date().isoformat()
    state_dirty = False
    upcoming_mtgs = _fc.load_upcoming_meetings(profile_dir, now_dt=_SELFTEST_NOW_DT)
    today_up_mtgs = [m for m in upcoming_mtgs if not m.get("date") or str(m.get("date")) == today_iso]
    if today_up_mtgs:
        existing_mtgs = list(state.get("meetings") or [])
        seen_m = {(str(m.get("title") or "").lower(), str(m.get("time") or "").lower()) for m in existing_mtgs if isinstance(m, dict)}
        for um in today_up_mtgs:
            mk = (str(um.get("title") or "").lower(), str(um.get("time") or "").lower())
            if mk not in seen_m:
                existing_mtgs.append(um)
                seen_m.add(mk)
        state = {**state, "meetings": existing_mtgs}

    # Apply persisted next_day_plan.json if its target_date is today (survives 7 PM nightly wipe)
    ndp = load_next_day_plan(profile_dir)
    if ndp.get("target_date") == today_iso and ov.get("tomorrow_applied_date") != today_iso:
        if ndp.get("start_site") and not ov.get("start_site"):
            ov["start_site"] = str(ndp["start_site"])
        for ps in ndp.get("pinned_sites") or []:
            if ps and ps not in ov["added_sites"]:
                ov["added_sites"].append(str(ps))
        for s_k, n_v in (ndp.get("notes") or {}).items():
            if s_k and n_v and not ov["site_notes"].get(s_k):
                ov["site_notes"][str(s_k)] = str(n_v)
        ov["tomorrow_applied_date"] = today_iso
        state_dirty = True

    if tickets and not ov.get("morning_baseline_ticket_ids"):
        ov["morning_baseline_ticket_ids"] = [str(t.get("id")) for t in tickets if t.get("id")]
        ov["morning_baseline_sites"] = sorted({str(t.get("site")) for t in tickets if t.get("site")})
        state_dirty = True

    if state_dirty:
        try:
            eng.save_state(profile_dir, state)
        except Exception:
            pass

    room_queue: dict[str, dict[str, Any]] = ov.get("room_notes_queue") or {}
    # Attach room_done / pending_notes flags onto every ticket object
    ticket_by_id: dict[str, dict[str, Any]] = {}
    for t in tickets:
        tid = str(t.get("id") or "")
        ticket_by_id[tid] = t
        rq = room_queue.get(tid)
        t["room_done"] = bool(rq and not rq.get("logged"))
        t["room_done_logged"] = bool(rq and rq.get("logged"))
        t["room_shorthand"] = clean_fn(str(rq.get("shorthand") or "")) if rq else ""
        t["room_done_at"] = str(rq.get("done_at") or "") if rq else ""

    anchors = extract_route_anchors(state, comms, zone_cfg, clean_fn)
    start_anchor = anchors.get("start_anchor")
    start_candidates = anchors.get("start_candidates") or []
    live_teams_location = anchors.get("live_teams_location")
    meetups_by_site = anchors.get("meetups_by_site") or {}

    # Compute workday clock & open promises early so conflict guard and likely-start forecaster have full context
    mb_cfg = zone_cfg.get("morning_brief") or {}
    workday_start_str = str(local_ov.get("workday_start_time") or routing_cfg.get("workday_start_time") or mb_cfg.get("workday_start_time") or "07:00")
    workday_end_str = str(local_ov.get("workday_end_time") or routing_cfg.get("workday_end_time") or "16:00")
    workday_start_mins = parse_time_to_minutes(workday_start_str) or (7 * 60)
    workday_end_mins = parse_time_to_minutes(workday_end_str) or (16 * 60)
    now_dt = _SELFTEST_NOW_DT or datetime.datetime.now()
    now_mins = now_dt.hour * 60 + now_dt.minute

    from modules.work_dispatch import commitments as _cmt

    raw_ledger = _cmt.load_ledger(profile_dir)
    early_promises_by_site: dict[str, list[dict[str, Any]]] = {}
    for raw_p in raw_ledger.get("items") or []:
        if str(raw_p.get("status") or "open") != "open":
            continue
        ps = str(raw_p.get("site") or "").strip()
        if ps:
            early_promises_by_site.setdefault(ps.lower(), []).append({
                **raw_p,
                "summary_display": clean_fn(str(raw_p.get("summary") or "")),
            })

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
    stay_overrides: dict[str, int] = ov.get("stay_overrides") or {}
    arrivals_map: dict[str, str] = ov.get("arrivals") or {}
    departures_map: dict[str, str] = ov.get("departures") or {}
    site_notes: dict[str, str] = ov.get("site_notes") or {}
    tomorrow_pinned_set = set(ndp.get("pinned_sites") or [])
    dismissed_conflicts = {str(x).strip().lower() for x in (ov.get("dismissed_start_conflicts") or [])}

    # Clear stale live Teams mobility if that site is already marked completed/skipped
    if live_teams_location:
        lt_s = str(live_teams_location.get("site") or "")
        if not lt_s or lt_s in completed_map or lt_s in skipped_set or lt_s not in sites_cfg:
            live_teams_location = None

    # Timestamp recency guard: if a fresher mid-day Teams mobility signal points to another site
    # AFTER an earlier geofence arrival (missed mobile exit), let the fresher Teams move supersede stale cur_site!
    teams_supersedes_geofence = False
    if cur_site and live_teams_location and live_teams_location.get("site"):
        lt_s = str(live_teams_location["site"])
        if lt_s.lower() != cur_site.lower():
            lt_m = live_teams_location.get("time_mins")
            arr_m = _iso_to_minutes(arrivals_map.get(cur_site, ""))
            if lt_m is not None and arr_m is not None and int(lt_m) > int(arr_m) + 5:
                teams_supersedes_geofence = True
    eff_cur_site = "" if teams_supersedes_geofence else cur_site

    # HOT-20261215-002: Smart Geofence Auto-Start Adoption + Commitment Conflict Guard
    start_location_conflict: dict[str, Any] | None = None
    if eff_cur_site:
        start_location_conflict = evaluate_start_location_conflict(
            actual_site=eff_cur_site,
            start_candidates=start_candidates,
            meetups_by_site=meetups_by_site,
            promises_by_site=early_promises_by_site,
            completed_map=completed_map,
            dismissed_conflicts=dismissed_conflicts,
            now_mins=now_mins,
            workday_start_mins=workday_start_mins,
            zone_cfg=zone_cfg,
            routing_cfg=routing_cfg,
        )
        if start_location_conflict is None:
            # Zero-click auto-update: silently adopt live arrival as start anchor when no meeting/directive conflicts!
            arr_lbl = _fmt_iso_time(arrivals_map.get(eff_cur_site, ""))
            start_anchor = {
                "site": eff_cur_site,
                "source": "geofence",
                "intent": "live_location_auto",
                "provenance_badge": f"📍 Auto-Updated from Live Arrival • {eff_cur_site}" + (f" ({arr_lbl})" if arr_lbl else ""),
                "needs_confirmation": False,
                "confirmed": True,
                "auto_adopted": True,
                "reason": f"Auto-updated from your live arrival @ {eff_cur_site}" + (f" ({arr_lbl})" if arr_lbl else ""),
                "time_mins": _iso_to_minutes(arrivals_map.get(eff_cur_site, "")),
                "time_label": arr_lbl,
                "priority": 96,
            }

    extra_sites: list[str] = []
    if cur_site:
        extra_sites.append(cur_site)
    if start_anchor and start_anchor.get("site"):
        extra_sites.append(str(start_anchor["site"]))
    if live_teams_location and live_teams_location.get("site"):
        extra_sites.append(str(live_teams_location["site"]))
    extra_sites.extend(list(meetups_by_site.keys()))
    extra_sites.extend(list(added_set))
    extra_sites.extend(list(pinned_times.keys()))
    extra_sites.extend(list(completed_map.keys()))
    extra_sites.extend(list(skipped_set))

    for sname in extra_sites:
        if sname and sname not in card_by_site and sname in sites_cfg:
            card_by_site[sname] = _make_empty_card(sname, zone_cfg, priority_sites)

    # Enrich each card with Prime Drivers, room-done counts, and stay estimate
    for sname, card in card_by_site.items():
        smeta = sites_cfg.get(sname) or {}
        s_meetups = meetups_by_site.get(sname, [])
        s_comms = comms_by_site.get(sname, [])
        s_open_comms = [c for c in s_comms if not c.get("checked")]
        s_tix = card.get("tickets", [])
        s_open_tix = [t for t in s_tix if not t.get("checked")]
        s_ready_close = [t for t in s_open_tix if t.get("ready_to_close")]

        # Prime Drivers at this building (why you're targeting it)
        prime_tix = [t for t in s_open_tix if t.get("prime_driver")]
        secondary_tix = [t for t in s_open_tix if not t.get("prime_driver")]
        prime_badges: list[str] = []
        if any(t.get("prime_kind") == "security" for t in prime_tix):
            prime_badges.append("SECURITY / MALWARE")
        if any(t.get("prime_kind") == "network" for t in prime_tix):
            prime_badges.append("NETWORK / WI-FI")
        if any(t.get("prime_kind") == "classroom" for t in prime_tix):
            prime_badges.append("CLASSROOM DOWN")
        if any(t.get("prime_kind") == "urgent_block" for t in prime_tix):
            prime_badges.append("URGENT BLOCKING")
        if s_meetups:
            prime_badges.append(f"MEETUP {s_meetups[0]['time_label']}")
        if not prime_badges and any(t.get("prime_kind") == "priority" for t in prime_tix):
            prime_badges.append("HIGH PRIORITY")

        is_cur = bool(eff_cur_site and sname.lower() == eff_cur_site.lower())
        is_start = bool(start_anchor and sname.lower() == str(start_anchor.get("site") or "").lower())
        is_teams_mob = bool(live_teams_location and sname.lower() == str(live_teams_location.get("site") or "").lower())
        is_completed = sname in completed_map
        is_skipped = sname in skipped_set and not is_cur
        is_added = sname in added_set
        has_work = (
            card.get("open_count", 0) > 0
            or bool(s_meetups)
            or bool(s_open_comms)
            or is_cur
            or is_start
            or is_teams_mob
            or is_added
            or (sname in pinned_times)
        )
        all_tix_done = card.get("total_count", 0) > 0 and card.get("open_count", 0) == 0 and not (s_meetups or s_open_comms or is_cur or is_added)
        if all_tix_done:
            is_completed = True

        earliest_meetup = s_meetups[0] if s_meetups else None
        stay_ov = stay_overrides.get(sname)
        pending_notes_here = sum(1 for t in s_tix if t.get("room_done"))
        c_tier_id, c_tier_rank, c_tier_lbl = get_site_corridor_tier(sname, zone_cfg)

        card.update({
            "zone": str(smeta.get("zone") or ""),
            "in_primary_zone": bool(smeta.get("in_primary_zone", True)),
            "corridor_tier": c_tier_id,
            "corridor_rank": c_tier_rank,
            "corridor_tier_label": c_tier_lbl,
            "lat": smeta.get("lat"),
            "lon": smeta.get("lon"),
            "meetups": s_meetups,
            "comms": s_comms,
            "open_comms_count": len(s_open_comms),
            "ready_to_close_tickets": s_ready_close,
            "prime_count": len(prime_tix) + (1 if s_meetups else 0),
            "security_count": sum(1 for t in prime_tix if t.get("prime_kind") == "security"),
            "prime_badges": prime_badges,
            "prime_ticket_count": len(prime_tix),
            "secondary_ticket_count": len(secondary_tix),
            "pending_notes_count": pending_notes_here,
            "is_current_site": is_cur,
            "is_start_anchor": is_start,
            "start_anchor_source": start_anchor["source"] if is_start and start_anchor else "",
            "start_anchor_reason": start_anchor["reason"] if is_start and start_anchor else "",
            "pinned_time": pinned_times.get(sname, ""),
            "pinned_for_tomorrow": sname in tomorrow_pinned_set,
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
            "stay_override_mins": int(stay_ov) if stay_ov else 0,
            "stay_mins": estimate_stay_minutes(card, s_meetups, s_comms, routing_cfg, stay_ov),
            "overflow_tomorrow": False,
        })

    active_pool = [c for c in card_by_site.values() if c["has_active_work"]]
    completed_cards = [c for c in card_by_site.values() if c["is_completed"] and not c["is_current_site"]]
    skipped_cards = [c for c in card_by_site.values() if c["is_skipped"] and not c["is_completed"]]
    completed_cards.sort(key=lambda c: c.get("completed_at") or "", reverse=True)
    skipped_cards.sort(key=lambda c: (-c["prime_count"], c["site"]))

    # Calibrated Ticket-Implied & Pattern-Learned Likely-Start Forecaster (always computed for provenance + fallback lead)
    teammate_cov = anchors.get("teammate_site_coverage") or []
    active_mtg_sites = [str(m.get("site") or "") for m in (anchors.get("meetups") or []) if m.get("site")]
    likely_start_forecast = compute_likely_start_forecast(
        active_pool=active_pool,
        zone_cfg=zone_cfg,
        promises_by_site=early_promises_by_site,
        teammate_coverage=teammate_cov,
        now_dt=now_dt,
        profile_dir=profile_dir,
        route_signals=state.get("route_signals") or [],
        active_meeting_sites=active_mtg_sites,
    )
    weather_overlay = _fc.get_weather_overlay(profile_dir, zone_cfg, local_ov, now_dt=now_dt, allow_network=False)
    season_info = weather_overlay.get("season") or _fc.resolve_season_info(now_dt)
    phone_support = _fc.build_phone_support_view(profile_dir, zone_cfg, now_dt=now_dt)

    # Order active pool: Lead (On-Site > Live Teams Mobility > Start Anchor > Strong Likely-Start Forecast) -> Custom Order -> Prime + Corridor
    custom_order = [str(s) for s in (ov.get("custom_order") or [])]
    custom_idx = {s.lower(): i for i, s in enumerate(custom_order)}

    ordered_active: list[dict[str, Any]] = []
    remaining = list(active_pool)

    lead: dict[str, Any] | None = None
    for c in remaining:
        if c["is_current_site"]:
            lead = c
            break
    if lead is None and live_teams_location and live_teams_location.get("site"):
        lt_low = str(live_teams_location["site"]).lower()
        for c in remaining:
            if c["site"].lower() == lt_low:
                lead = c
                break
    if lead is None:
        for c in remaining:
            if c["is_start_anchor"]:
                lead = c
                break
    if lead is None and likely_start_forecast.get("site") and int(likely_start_forecast.get("score") or 0) >= 25:
        fc_low = str(likely_start_forecast["site"]).lower()
        for c in remaining:
            if c["site"].lower() == fc_low:
                lead = c
                break
    if lead is not None:
        ordered_active.append(lead)
        remaining.remove(lead)

    if custom_idx:
        in_custom = [c for c in remaining if c["site"].lower() in custom_idx]
        in_custom.sort(key=lambda c: custom_idx[c["site"].lower()])
        not_custom = [c for c in remaining if c["site"].lower() not in custom_idx]
        ordered_active.extend(in_custom)
        remaining = not_custom

    def _base_rank(c: dict[str, Any]) -> tuple[Any, ...]:
        has_meetup = 0 if c["earliest_meetup_mins"] is not None else 1
        m_mins = c["earliest_meetup_mins"] if c["earliest_meetup_mins"] is not None else 9999
        c_rank = int(c.get("corridor_rank") or 5)
        has_corridor_work = 0 if (c_rank <= 3 and (c.get("open_count", 0) - c.get("deprioritized_count", 0)) > 0) else 1
        return (
            -c["security_count"],
            -c["p0_count"],
            has_meetup,
            m_mins,
            has_corridor_work,
            c_rank if has_corridor_work == 0 else 9,
            -c["prime_count"],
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
                if c["security_count"] > 0 or c["p0_count"] > 0:
                    tier_bucket = 0
                elif c["earliest_meetup_mins"] is not None:
                    tier_bucket = 1
                elif c["prime_count"] > 0 or c["max_impact_score"] >= 80:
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
                    -c["security_count"],
                    -c["p0_count"],
                    -c["max_impact_score"] if tier_bucket <= 2 else 0,
                    dist_rank if prev_coords else c["cluster_order"],
                    0 if c["is_priority_site"] else 1,
                    c["cluster_order"],
                    c["site"],
                )

            remaining.sort(key=_next_key)
            ordered_active.append(remaining.pop(0))

    # Realistic 7:00 AM - 4:00 PM Timeline with Flexible 11:00 AM - 1:00 PM Lunch + 2x15m Breaks + Overflow Cutoff
    lunch_win_start = parse_time_to_minutes(str(routing_cfg.get("lunch_window_start") or "11:00")) or (11 * 60)
    lunch_win_end = parse_time_to_minutes(str(routing_cfg.get("lunch_window_end") or "13:00")) or (13 * 60)
    lunch_dur = int(routing_cfg.get("lunch_duration_mins", 60))
    break_dur = int(routing_cfg.get("break_duration_mins", 15))
    max_daily_stops = int(routing_cfg.get("max_daily_stops", 8))

    if (workday_start_mins - 30) <= now_mins <= (workday_end_mins - 15):
        clock_mins = max(workday_start_mins, now_mins)
    else:
        clock_mins = workday_start_mins

    breaks_taken = [int(b) for b in (ov.get("breaks_taken") or []) if int(b) in (1, 2)]
    lunch_taken = bool(ov.get("lunch_taken", False))
    lunch_pref_str = str(ov.get("lunch_start") or "auto").strip()
    lunch_pinned_mins = None if lunch_pref_str.lower() == "auto" else parse_time_to_minutes(lunch_pref_str)
    lunch_inserted = lunch_taken
    break1_applied = 1 in breaks_taken
    break2_applied = 2 in breaks_taken

    tight_buf = int(routing_cfg.get("tight_buffer_mins", 10))
    timeline: list[dict[str, Any]] = []
    today_cards: list[dict[str, Any]] = []
    overflow_cards: list[dict[str, Any]] = []
    schedule_alerts: list[dict[str, Any]] = []
    overall_status = "on_track"
    prev_site_name = ""
    lunch_slot_info: dict[str, Any] | None = None

    def _insert_lunch(at_mins: int) -> None:
        nonlocal clock_mins, lunch_inserted, lunch_slot_info
        start_m = max(lunch_win_start, min(lunch_win_end, at_mins))
        if at_mins > lunch_win_end:
            start_m = at_mins
        end_m = start_m + lunch_dur
        lunch_inserted = True
        lunch_slot_info = {
            "kind": "lunch",
            "stop_number": 0,
            "site": "Lunch Break (1 hr)",
            "eta_arrive_label": fmt_minutes_12h(start_m),
            "eta_depart_label": fmt_minutes_12h(end_m),
            "stay_mins": lunch_dur,
            "drive_from_prev_mins": 0,
            "distance_from_prev_mi": None,
            "open_count": 0,
            "p0_count": 0,
            "p1_count": 0,
            "prime_badges": [],
            "meetup_label": "",
            "schedule_status": "flexible",
            "is_current_site": False,
            "is_start_anchor": False,
        }
        timeline.append(lunch_slot_info)
        clock_mins = max(clock_mins, end_m)

    for idx, card in enumerate(ordered_active):
        # Soft break cushions if not yet taken
        if idx > 0 and not break1_applied and clock_mins >= (9 * 60 + 20) and clock_mins < lunch_win_start:
            clock_mins += break_dur
            break1_applied = True
        if idx > 0 and lunch_inserted and not break2_applied and clock_mins >= (14 * 60):
            clock_mins += break_dur
            break2_applied = True

        if idx == 0:
            drive_mins, dist_mi = 0, 0.0
            leg_traffic = {"traffic_delay_mins": 0, "traffic_level": "light", "traffic_note": "Start stop", "source": "start"}
        else:
            leg_traffic = _fc.estimate_leg_travel(
                profile_dir,
                prev_site_name,
                card["site"],
                clock_mins,
                zone_cfg,
                routing_cfg=routing_cfg,
                allow_network=False,
            )
            drive_mins = int(leg_traffic["mins"])
            dist_mi = leg_traffic.get("distance_mi")

        # Auto-slot 1-hour flexible Lunch between 11:00 AM and 1:00 PM
        if not lunch_inserted and idx > 0:
            projected_end = clock_mins + drive_mins + card["stay_mins"]
            meetup_m = card.get("earliest_meetup_mins")
            should_lunch = False
            target_l = clock_mins
            if lunch_pinned_mins is not None:
                if clock_mins >= lunch_pinned_mins - 10 or (projected_end > lunch_pinned_mins + 15 and (meetup_m is None or meetup_m >= lunch_pinned_mins + lunch_dur)):
                    should_lunch = True
                    target_l = max(clock_mins, lunch_pinned_mins)
            else:
                if clock_mins >= lunch_win_start:
                    # Take lunch if we're past 12:10 PM or this stop would push lunch past 1:00 PM
                    if clock_mins >= (12 * 60 + 10) or projected_end > lunch_win_end:
                        if meetup_m is None or meetup_m >= max(clock_mins, lunch_win_start) + lunch_dur - 5:
                            should_lunch = True
                            target_l = max(clock_mins, lunch_win_start)
                elif projected_end > lunch_win_end and (meetup_m is None or meetup_m >= lunch_win_start + lunch_dur):
                    should_lunch = True
                    target_l = lunch_win_start
            if should_lunch:
                _insert_lunch(target_l)

        if idx == 0:
            if card["is_current_site"] and card.get("arrived_at"):
                arr_m = _iso_to_minutes(card["arrived_at"])
                arrive_mins = arr_m if arr_m is not None else clock_mins
                depart_mins = max(arrive_mins + card["stay_mins"], clock_mins + 10)
            else:
                arrive_mins = clock_mins
                depart_mins = arrive_mins + card["stay_mins"]
        else:
            arrive_mins = clock_mins + drive_mins
            depart_mins = arrive_mins + card["stay_mins"]

        # Workday 4:00 PM cap & realistic stop limit (keep Stop #1, on-site, pinned, or pre-4pm meetup)
        must_include = (
            idx == 0
            or card["is_current_site"]
            or card["is_start_anchor"]
            or (card.get("earliest_meetup_mins") is not None and card["earliest_meetup_mins"] < workday_end_mins)
            or bool(card.get("pinned_time"))
        )
        if not must_include and (arrive_mins >= workday_end_mins - 20 or len(today_cards) >= max_daily_stops):
            card.update({
                "stop_number": 0,
                "overflow_tomorrow": True,
                "drive_from_prev_mins": drive_mins,
                "distance_from_prev_mi": dist_mi,
                "eta_arrive_mins": arrive_mins,
                "eta_arrive_label": "If time / Tomorrow",
                "eta_depart_mins": depart_mins,
                "eta_depart_label": "",
                "slack_mins": None,
                "schedule_status": "flexible",
                "site_maps_url": eng.build_maps_url([card["site"]], zone_cfg),
            })
            overflow_cards.append(card)
            continue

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
            if arrive_mins < meetup_mins:
                depart_mins = max(depart_mins, meetup_mins + int(routing_cfg.get("meetup_default_mins", 30)))

        stop_num = len(today_cards) + 1
        arr_hr = max(0, min(23, int(arrive_mins) // 60))
        hr_weather = (weather_overlay.get("by_hour") or {}).get(arr_hr) or (weather_overlay.get("by_hour") or {}).get(str(arr_hr)) or {}
        card.update({
            "stop_number": stop_num,
            "overflow_tomorrow": False,
            "drive_from_prev_mins": drive_mins,
            "distance_from_prev_mi": dist_mi,
            "traffic_delay_mins": int(leg_traffic.get("traffic_delay_mins") or 0),
            "traffic_level": str(leg_traffic.get("traffic_level") or "light"),
            "traffic_note": str(leg_traffic.get("traffic_note") or ""),
            "travel_source": str(leg_traffic.get("source") or "road_model"),
            "weather_icon": str(hr_weather.get("icon") or ""),
            "weather_rain_prob": hr_weather.get("precip_prob"),
            "eta_arrive_mins": arrive_mins,
            "eta_arrive_label": fmt_minutes_12h(arrive_mins),
            "eta_depart_mins": depart_mins,
            "eta_depart_label": fmt_minutes_12h(depart_mins),
            "slack_mins": slack_mins,
            "schedule_status": sched_status,
            "site_maps_url": eng.build_maps_url([card["site"]], zone_cfg),
        })
        today_cards.append(card)

        timeline.append({
            "kind": "stop",
            "stop_number": stop_num,
            "site": card["site"],
            "is_current_site": card["is_current_site"],
            "is_start_anchor": card["is_start_anchor"],
            "drive_from_prev_mins": drive_mins,
            "distance_from_prev_mi": dist_mi,
            "traffic_delay_mins": int(leg_traffic.get("traffic_delay_mins") or 0),
            "traffic_level": str(leg_traffic.get("traffic_level") or "light"),
            "traffic_note": str(leg_traffic.get("traffic_note") or ""),
            "travel_source": str(leg_traffic.get("source") or "road_model"),
            "weather_icon": str(hr_weather.get("icon") or ""),
            "weather_rain_prob": hr_weather.get("precip_prob"),
            "eta_arrive_label": card["eta_arrive_label"],
            "stay_mins": card["stay_mins"],
            "eta_depart_label": card["eta_depart_label"],
            "open_count": card["open_count"],
            "p0_count": card["p0_count"],
            "p1_count": card["p1_count"],
            "prime_count": card["prime_count"],
            "security_count": card["security_count"],
            "prime_badges": card["prime_badges"],
            "meetup_label": card["earliest_meetup_label"],
            "schedule_status": sched_status,
            "slack_mins": slack_mins,
            "arrived_label": card["arrived_label"],
        })

        clock_mins = depart_mins
        prev_site_name = card["site"]

    # If lunch wasn't inserted yet and the day ran past 11:00 AM, show lunch at the end of morning stops
    if not lunch_inserted and today_cards and clock_mins >= lunch_win_start and clock_mins <= lunch_win_end + 30:
        _insert_lunch(max(clock_mins, lunch_win_start))

    # Dynamic Google Maps URL scoped to Today's realistic stops (not all 16)
    today_with_addr = [c["site"] for c in today_cards if c.get("address")]
    if cur_site and cur_site in today_with_addr and len(today_with_addr) >= 2:
        remaining_dests = [s for s in today_with_addr if s.lower() != cur_site.lower()]
        maps_url = eng.build_maps_url(remaining_dests, zone_cfg, origin_site=cur_site)
    else:
        maps_url = eng.build_maps_url(today_with_addr, zone_cfg)

    # Missed / Emerging Sites Radar
    radar_items: list[dict[str, Any]] = []
    baseline_tids = set(ov.get("morning_baseline_ticket_ids") or [])
    top_two = {c["site"].lower() for c in today_cards[:2]}
    today_names = {c["site"].lower() for c in today_cards}
    corridor_mi = float(routing_cfg.get("corridor_radius_miles", 3.0))
    anchor_ref_sites = [c["site"] for c in today_cards[:2] if site_coords(c["site"], zone_cfg)]
    seen_radar: set[tuple[str, str]] = set()

    for sname, card in card_by_site.items():
        if card["is_completed"] or card["is_current_site"]:
            continue
        open_tix = [t for t in card.get("tickets", []) if not t.get("checked")]
        open_comms = [c for c in card.get("comms", []) if not c.get("checked")]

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

        new_hot = [
            t for t in open_tix
            if (t.get("impact_tier") in ("P0", "P1") or t.get("prime_driver"))
            and baseline_tids
            and str(t.get("id")) not in baseline_tids
        ]
        if new_hot and (sname.lower(), "emerging") not in seen_radar:
            seen_radar.add((sname.lower(), "emerging"))
            radar_items.append({
                "site": sname,
                "category": "emerging",
                "badge": "NEW PRIME / HOT",
                "reason": f"{len(new_hot)} new P0/P1 or security ticket(s) arrived since morning.",
                "distance_mi": best_dist,
                "drive_mins": best_drive,
                "open_count": card["open_count"],
                "p0_count": card["p0_count"],
                "p1_count": card["p1_count"],
                "prime_badges": card["prime_badges"],
                "already_in_route": sname.lower() in today_names,
            })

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
                "prime_badges": card["prime_badges"],
                "already_in_route": sname.lower() in today_names,
            })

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
                "prime_badges": card["prime_badges"],
                "already_in_route": sname.lower() in today_names,
            })

    cat_order = {"emerging": 0, "corridor": 1, "unassigned_zone": 2}
    radar_items.sort(key=lambda r: (cat_order.get(r["category"], 9), -r["p0_count"], -r["p1_count"], r["distance_mi"] if r["distance_mi"] is not None else 999))

    # Pending Room Notes Queue (for Desk / Sit-Down Mode)
    pending_notes_list: list[dict[str, Any]] = []
    for tid, item in room_queue.items():
        if item.get("logged"):
            continue
        t_ref = ticket_by_id.get(tid) or {}
        pending_notes_list.append({
            "ticket_id": tid,
            "site": str(item.get("site") or t_ref.get("site") or ""),
            "room": str(item.get("room") or t_ref.get("room_display") or ""),
            "subject": clean_fn(str(item.get("subject") or t_ref.get("subject") or f"Ticket #{tid}")),
            "url": str(item.get("url") or t_ref.get("url") or ""),
            "shorthand": clean_fn(str(item.get("shorthand") or "")),
            "source": str(item.get("source") or "dashboard"),
            "done_at": str(item.get("done_at") or ""),
            "done_label": _fmt_iso_time(str(item.get("done_at") or "")),
            "internal_draft": str(item.get("internal_draft") or ""),
            "staff_draft": str(item.get("staff_draft") or ""),
        })
    pending_notes_list.sort(key=lambda x: x.get("done_at") or "", reverse=True)

    # Aging / Follow-up Tickets (for Desk / Sit-Down Mode)
    aging_tickets = [
        {
            "id": t["id"],
            "site": t.get("site", ""),
            "room_display": t.get("room_display", ""),
            "subject_display": t.get("subject_display", ""),
            "url": t.get("url", ""),
            "status": t.get("status", ""),
            "days_waiting": int(t.get("days_waiting") or 0),
            "impact_tier": t.get("impact_tier", "P2"),
            "ready_to_close": bool(t.get("ready_to_close")),
            "assigned_to_me": bool(t.get("assigned_to_me")),
        }
        for t in tickets
        if not t.get("checked") and (int(t.get("days_waiting") or 0) >= 2 or t.get("ready_to_close"))
    ]
    aging_tickets.sort(key=lambda x: (0 if x["ready_to_close"] else 1, -x["days_waiting"], x["site"]))

    # "Before You Leave Current Site" alerts (for Vehicle / Next Mode)
    cur_card = next((c for c in today_cards if c["is_current_site"]), None) or (today_cards[0] if today_cards else None)
    next_card = next((c for c in today_cards if cur_card and c["site"] != cur_card["site"]), None)
    before_leave_alerts: list[dict[str, Any]] = []
    if cur_card:
        new_here = [
            t for t in cur_card.get("tickets", [])
            if not t.get("checked")
            and not t.get("room_done")
            and (t.get("prime_driver") or (baseline_tids and str(t.get("id")) not in baseline_tids))
        ]
        if new_here:
            preview = ", ".join(
                f"#{t['id']}" + (f" (Rm {t['room_display']})" if t.get("room_display") else "")
                for t in new_here[:3]
            )
            extra_more = f" +{len(new_here) - 3} more" if len(new_here) > 3 else ""
            before_leave_alerts.append({
                "kind": "prime_here",
                "message": f"{len(new_here)} Prime / new ticket(s) still open at {cur_card['site']} before you roll out: {preview}{extra_more}.",
            })
        if cur_card.get("open_comms_count"):
            before_leave_alerts.append({
                "kind": "comms_here",
                "message": f"{cur_card['open_comms_count']} open Teams/Outlook ask(s) tied to {cur_card['site']}.",
            })
        if cur_card.get("pending_notes_count"):
            before_leave_alerts.append({
                "kind": "notes_here",
                "message": f"{cur_card['pending_notes_count']} finished room(s) queued for Freshservice notes (ready in Desk Mode).",
            })

    # 70-site picker directory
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
            "prime_count": card_ref["prime_count"] if card_ref else 0,
            "has_coords": smeta.get("lat") is not None and smeta.get("lon") is not None,
        })
    all_sites_picker.sort(key=lambda x: (0 if x["in_primary_zone"] else 1, -x["prime_count"], -x["open_count"], x["site"]))

    corridor_check = build_corridor_morning_check(active_pool, start_anchor, zone_cfg)
    staged_deliveries = detect_staged_deliveries(
        state=state,
        tickets=tickets,
        comms=comms,
        zone_cfg=zone_cfg,
        today_cards=today_cards,
        teammate_coverage=teammate_cov,
        clean_fn=clean_fn,
    )

    final_site_cards = today_cards + overflow_cards + completed_cards + skipped_cards
    if eff_cur_site and eff_cur_site in card_by_site:
        active_cockpit_site = eff_cur_site
    elif live_teams_location and live_teams_location.get("site") in card_by_site:
        active_cockpit_site = str(live_teams_location["site"])
    else:
        active_cockpit_site = today_cards[0]["site"] if today_cards else (completed_cards[0]["site"] if completed_cards else "")

    # Phase E (Approved Option A): Adaptive Temporal Copilot, Move-vs-Stay Planner & Commitments Ledger
    commitments_view = _cmt.build_commitments_view(
        profile_dir=profile_dir,
        tickets=tickets,
        pending_room_notes=pending_notes_list,
        staged_deliveries=staged_deliveries,
        focus_site=active_cockpit_site,
        clean_fn=clean_fn,
    )
    promises_by_site = commitments_view.get("promises_by_site") or {}
    cov_by_site_list: dict[str, list[dict[str, Any]]] = {}
    for tc in teammate_cov:
        cov_by_site_list.setdefault(str(tc.get("site") or "").lower(), []).append(tc)
    for scard in final_site_cards:
        sl = scard["site"].lower()
        scard["site_promises"] = promises_by_site.get(sl, [])
        scard["teammate_presence"] = cov_by_site_list.get(sl, [])

    active_card_obj = card_by_site.get(active_cockpit_site) if active_cockpit_site else None
    move_vs_stay = _cmt.compute_move_vs_stay(
        active_card=active_card_obj,
        today_cards=today_cards,
        now_mins=now_mins,
        routing_cfg=routing_cfg,
    )
    completed_or_departed_cnt = len(set(completed_map.keys()) | set(departures_map.keys()))
    next_target_site = next_card["site"] if next_card else (today_cards[0]["site"] if today_cards else "")
    heading_site = "" if eff_cur_site else str(ov.get("heading_site") or "")
    temporal_copilot = _cmt.resolve_temporal_phase(
        now_mins=now_mins,
        workday_start_mins=workday_start_mins,
        workday_end_mins=workday_end_mins,
        on_site_geofence=bool(eff_cur_site),
        current_site=eff_cur_site,
        today_stop_count=len(today_cards),
        pending_notes_count=len(pending_notes_list),
        easy_close_count=len(commitments_view.get("easy_close") or []),
        live_teams_location=live_teams_location,
        move_vs_stay=move_vs_stay,
        completed_or_departed_count=completed_or_departed_cnt,
        next_site=next_target_site,
        heading_site=heading_site,
    )
    predicted_start_site = (
        eff_cur_site
        or str((live_teams_location or {}).get("site") or "")
        or str((start_anchor or {}).get("site") or "")
        or str(likely_start_forecast.get("site") or "")
        or (today_cards[0]["site"] if today_cards else "")
    )
    all_raw_meetings = list(state.get("meetings") or [])
    seen_all_m = {(str(m.get("title") or "").lower(), str(m.get("time") or "").lower(), str(m.get("date") or "")) for m in all_raw_meetings if isinstance(m, dict)}
    for um in upcoming_mtgs:
        mk = (str(um.get("title") or "").lower(), str(um.get("time") or "").lower(), str(um.get("date") or today_iso))
        if mk not in seen_all_m:
            all_raw_meetings.append(um)
            seen_all_m.add(mk)
    enriched_meetings = _fc.enrich_meetings(
        all_raw_meetings,
        start_site=predicted_start_site,
        zone_cfg=zone_cfg,
        profile_dir=profile_dir,
        now_dt=now_dt,
        find_site_fn=find_site_in_text_ordered,
        parse_time_fn=parse_time_to_minutes,
    )
    start_target_mins = (
        max(workday_start_mins, now_mins + 15)
        if (not eff_cur_site and (workday_start_mins - 15) <= now_mins <= workday_end_mins)
        else workday_start_mins
    )
    start_travel_brief = _fc.compute_start_travel_brief(
        profile_dir,
        predicted_start_site,
        start_target_mins,
        zone_cfg,
        local_ov,
        allow_network=False,
    )

    moment_cockpit = _cmt.build_moment_cockpit(
        temporal_copilot=temporal_copilot,
        active_card=active_card_obj,
        next_card=next_card,
        today_cards=today_cards,
        on_site_geofence=bool(eff_cur_site),
        current_site=eff_cur_site,
        heading_site=heading_site,
        move_vs_stay=move_vs_stay,
        commitments_view=commitments_view,
        staged_deliveries=staged_deliveries,
        pending_notes_count=len(pending_notes_list),
        maps_url=maps_url,
        phone_support=phone_support,
        weather_overlay=weather_overlay,
        enriched_meetings=enriched_meetings,
    )

    # Plain-English "Why This Start" Provenance Strip
    start_provenance: dict[str, Any] = {}
    if eff_cur_site and start_location_conflict:
        start_provenance = {
            "source_kind": "geofence_conflict",
            "site": eff_cur_site,
            "badge": "📍 ON SITE (OBLIGATION ALERT)",
            "detail": start_location_conflict.get("message") or f"On-site @ {eff_cur_site}",
            "needs_confirm": False,
            "confidence": "high",
        }
    elif eff_cur_site:
        arr_lbl = _fmt_iso_time(arrivals_map.get(eff_cur_site, ""))
        start_provenance = {
            "source_kind": "geofence_arrival",
            "site": eff_cur_site,
            "badge": "📍 LIVE ARRIVAL AUTO-UPDATED",
            "detail": f"Auto-updated from your live arrival @ {eff_cur_site}" + (f" ({arr_lbl})" if arr_lbl else "") + " — no conflicting meetings or directives elsewhere.",
            "needs_confirm": False,
            "confidence": "high",
        }
    elif live_teams_location and live_teams_location.get("site"):
        lt_s = str(live_teams_location["site"])
        lt_k = str(live_teams_location.get("mobility_kind") or "en_route")
        start_provenance = {
            "source_kind": "teams_mobility",
            "site": lt_s,
            "badge": "🏫 ON SITE (TEAMS)" if lt_k == "arrived" else "🚗 EN ROUTE (TEAMS)",
            "detail": f"Auto-followed your Teams update: {live_teams_location.get('title') or lt_s}",
            "needs_confirm": False,
            "confidence": "high",
        }
    elif start_anchor and start_anchor.get("site"):
        sa_intent = str(start_anchor.get("intent") or "teams")
        start_provenance = {
            "source_kind": sa_intent,
            "site": str(start_anchor["site"]),
            "badge": str(start_anchor.get("provenance_badge") or f"START ANCHOR ({start_anchor.get('source', 'plan').upper()})"),
            "detail": str(start_anchor.get("reason") or f"Start anchor @ {start_anchor['site']}"),
            "needs_confirm": bool(start_anchor.get("needs_confirmation")),
            "confidence": "high",
        }
    elif likely_start_forecast.get("site"):
        start_provenance = {
            "source_kind": "ticket_implied",
            "site": str(likely_start_forecast["site"]),
            "badge": f"🔮 LIKELY START ({str(likely_start_forecast.get('confidence') or 'medium').upper()})",
            "detail": str(likely_start_forecast.get("provenance_label") or f"Likely Start: {likely_start_forecast['site']}"),
            "needs_confirm": True,
            "confidence": str(likely_start_forecast.get("confidence") or "medium"),
            "alternates": [
                str(c.get("site") or "")
                for c in (likely_start_forecast.get("candidates") or [])[1:4]
                if c.get("site") and str(c.get("site")).lower() != str(likely_start_forecast["site"]).lower()
            ],
        }

    mobility_autofollow_cfg = _get_mobility_autofollow_cfg(zone_cfg)

    return {
        "site_cards": final_site_cards,
        "route_order": today_with_addr,
        "google_maps_url": maps_url,
        "phase_d": {
            "active_site": active_cockpit_site,
            "next_site": next_card["site"] if next_card else "",
            "on_site_geofence": bool(eff_cur_site),
            "current_site": eff_cur_site,
            "first_arrival_site": str(ov.get("first_arrival_site") or ""),
            "last_location_event": ov.get("last_location_event") or {},
            "live_teams_location": live_teams_location,
            "mobility_autofollow": mobility_autofollow_cfg,
            "temporal_copilot": temporal_copilot,
            "moment_cockpit": moment_cockpit,
            "heading_site": heading_site,
            "move_vs_stay": move_vs_stay,
            "commitments": {
                "open_promises": commitments_view["open_promises"],
                "open_count": commitments_view["open_count"],
                "focus_site": commitments_view["focus_site"],
                "focus_site_promises": commitments_view["focus_site_promises"],
                "recent_done": commitments_view["recent_done"],
                "easy_close": commitments_view["easy_close"],
                "waiting_nudges": commitments_view["waiting_nudges"],
            },
            "start_anchor": start_anchor,
            "start_location_conflict": start_location_conflict,
            "likely_start_forecast": likely_start_forecast,
            "start_provenance": start_provenance,
            "teammate_site_coverage": teammate_cov,
            "corridor_morning_check": corridor_check,
            "staged_deliveries": staged_deliveries,
            "meetups": anchors.get("meetups") or [],
            "enriched_meetings": enriched_meetings,
            "phone_support": phone_support,
            "season_info": season_info,
            "weather_overlay": weather_overlay,
            "start_travel_brief": start_travel_brief,
            "workday": {
                "start_label": fmt_minutes_12h(workday_start_mins),
                "end_label": fmt_minutes_12h(workday_end_mins),
                "lunch_window": f"{fmt_minutes_12h(lunch_win_start)}–{fmt_minutes_12h(lunch_win_end)}",
                "lunch_taken": lunch_taken,
                "lunch_start": lunch_pref_str,
                "lunch_slot": lunch_slot_info,
                "breaks_taken": breaks_taken,
                "break_count": int(routing_cfg.get("break_count", 2)),
                "break_duration_mins": break_dur,
                "max_daily_stops": max_daily_stops,
            },
            "timeline": timeline,
            "today_stop_count": len(today_cards),
            "overflow_sites": [
                {
                    "site": c["site"],
                    "open_count": c["open_count"],
                    "p0_count": c["p0_count"],
                    "p1_count": c["p1_count"],
                    "prime_badges": c["prime_badges"],
                    "stay_mins": c["stay_mins"],
                    "pinned_for_tomorrow": c["pinned_for_tomorrow"],
                }
                for c in overflow_cards
            ],
            "overall_schedule_status": overall_status,
            "schedule_alerts": schedule_alerts,
            "before_leave_alerts": before_leave_alerts,
            "pending_room_notes": pending_notes_list,
            "aging_tickets": aging_tickets[:25],
            "tomorrow_plan": {
                "target_date": ndp.get("target_date") or _next_workday_iso(),
                "start_site": ndp.get("start_site") or "",
                "start_source": ndp.get("start_source") or "",
                "start_note": ndp.get("start_note") or "",
                "pinned_sites": ndp.get("pinned_sites") or [],
            },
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
                {
                    "site": c["site"],
                    "open_count": c["open_count"],
                    "p0_count": c["p0_count"],
                    "prime_badges": c["prime_badges"],
                    "pinned_for_tomorrow": c["pinned_for_tomorrow"],
                }
                for c in skipped_cards
            ],
            "radar": radar_items[:12],
            "general_comms": [c for c in general_comms if not c.get("checked")][:15],
            "all_sites_picker": all_sites_picker,
            "overrides": {
                "start_site": ov.get("start_site", ""),
                "pinned_times": ov.get("pinned_times", {}),
                "stay_overrides": stay_overrides,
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


def record_room_done(profile_dir: pathlib.Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Quickly mark a room/ticket done on site with optional shorthand so tech can move immediately
    and generate Freshservice internal + staff notes later at Desk Mode (works from UI & Signal).
    """
    st = eng.load_state(profile_dir)
    ov = ensure_route_overrides(st)
    tid = str(payload.get("ticket_id") or "").strip().lstrip("#")
    if not tid:
        return {"ok": False, "error": "ticket_id is required."}

    t_ref = next((t for t in st.get("tickets", []) if str(t.get("id")).lstrip("#").lower() == tid.lower()), None)
    canonical_tid = str(t_ref["id"]) if t_ref else tid
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")
    shorthand = str(payload.get("shorthand") or payload.get("note") or "").strip()[:500]
    source = str(payload.get("source") or "dashboard")

    existing = ov["room_notes_queue"].get(canonical_tid) or {}
    ov["room_notes_queue"][canonical_tid] = {
        "ticket_id": canonical_tid,
        "site": str(payload.get("site") or (t_ref.get("site") if t_ref else existing.get("site")) or ""),
        "room": str(payload.get("room") or (t_ref.get("room") if t_ref else existing.get("room")) or ""),
        "subject": str((t_ref.get("subject") if t_ref else existing.get("subject")) or f"Ticket #{canonical_tid}"),
        "url": str((t_ref.get("url") if t_ref else existing.get("url")) or ""),
        "shorthand": shorthand or str(existing.get("shorthand") or ""),
        "source": source,
        "done_at": existing.get("done_at") or now_iso,
        "updated_at": now_iso,
        "logged": False,
        "internal_draft": existing.get("internal_draft", ""),
        "staff_draft": existing.get("staff_draft", ""),
    }
    eng.save_state(profile_dir, st)
    return {"ok": True, "ticket_id": canonical_tid, "site": ov["room_notes_queue"][canonical_tid]["site"], "queued": True}


def mark_room_logged(profile_dir: pathlib.Path, ticket_id: str, logged: bool = True, also_check_ticket: bool = True) -> dict[str, Any]:
    st = eng.load_state(profile_dir)
    ov = ensure_route_overrides(st)
    tid = str(ticket_id or "").strip().lstrip("#")
    target_key = next((k for k in ov["room_notes_queue"] if k.lstrip("#").lower() == tid.lower()), "")
    if not target_key:
        return {"ok": False, "error": f"Ticket #{tid} not in pending notes queue."}
    ov["room_notes_queue"][target_key]["logged"] = bool(logged)
    if logged and also_check_ticket:
        checked = set(st.get("checked_ids") or [])
        checked.add(f"ticket:{target_key}")
        st["checked_ids"] = sorted(checked)
    eng.save_state(profile_dir, st)
    return {"ok": True, "ticket_id": target_key, "logged": bool(logged)}


def load_voice_profile(profile_dir: pathlib.Path) -> dict[str, str]:
    ov = eng.load_local_override(profile_dir)
    return {
        "voice_style": str(ov.get("draft_voice_style") or "").strip(),
        "closing_signature": str(ov.get("draft_closing_signature") or "").strip(),
    }


def save_voice_profile(profile_dir: pathlib.Path, voice_style: str = "", closing_signature: str = "") -> dict[str, Any]:
    ov = eng.load_local_override(profile_dir)
    ov["draft_voice_style"] = str(voice_style or "").strip()[:400]
    ov["draft_closing_signature"] = str(closing_signature or "").strip()[:120]
    eng.save_local_override(profile_dir, ov)
    return {"ok": True, "voice_profile": load_voice_profile(profile_dir)}


def draft_room_notes_local(profile_dir: pathlib.Path, ticket_id: str, shorthand: str = "") -> dict[str, Any]:
    """Generate BOTH an Internal Tech Note and a Staff-Safe Closing/Follow-Up message using 100% local Ollama,
    with a crisp deterministic fallback if Ollama is offline.
    """
    st = eng.load_state(profile_dir)
    ov = ensure_route_overrides(st)
    org_cfg = eng.load_org_config(profile_dir)

    tid = str(ticket_id or "").strip().lstrip("#")
    target_key = next((k for k in ov["room_notes_queue"] if k.lstrip("#").lower() == tid.lower()), tid)
    entry = ov["room_notes_queue"].get(target_key) or {}
    t_ref = next((t for t in st.get("tickets", []) if str(t.get("id")).lstrip("#").lower() == tid.lower()), None)

    notes_raw = (shorthand or str(entry.get("shorthand") or "")).strip()
    site = str(entry.get("site") or (t_ref.get("site") if t_ref else "") or "Campus")
    room = str(entry.get("room") or (t_ref.get("room") if t_ref else "") or "")
    subject = str(entry.get("subject") or (t_ref.get("subject") if t_ref else "") or f"Ticket #{target_key}")
    snippet = str((t_ref.get("snippet") if t_ref else "") or "")[:300]

    ext_refs = km.search(profile_dir, f"{subject} {notes_raw}", staff_safe_only=True, limit=2)
    ext_block = "\n".join(f"- {r['title']}: {r['url']}" for r in ext_refs) or "- None"
    voice_prof = load_voice_profile(profile_dir)
    style_dir = voice_prof.get("voice_style") or "Friendly, direct, practical K-12 field technician voice (short sentences, no corporate fluff)."
    sig_line = voice_prof.get("closing_signature") or ""

    sys_prompt = (
        "You are an IT Field Support Technician writing two concise entries for a helpdesk ticket based on quick hallway shorthand. "
        "Return ONLY valid JSON (no markdown fences) with exactly two string keys: 'internal_note' and 'staff_reply'.\n"
        "1) 'internal_note': 2-4 crisp bullet points or sentences documenting site/room visited, issue verified, actions taken, and current status/next step.\n"
        "2) 'staff_reply': Short, friendly, plain-English update or closing confirmation (3-4 sentences max) in a natural approachable field-tech voice. "
        "NEVER include internal admin commands, Jamf/Intune/LAPS/sudo steps, or internal-only links in 'staff_reply'."
    )
    sig_hint = f"\nPreferred Sign-Off: {sig_line}" if sig_line else ""
    user_prompt = (
        f"Ticket: #{target_key}\nSite: {site} | Room: {room or 'Not specified'}\n"
        f"Subject: {subject}\nContext: {snippet}\n"
        f"Tech Field Shorthand: {notes_raw or 'Visited room, verified issue, completed on-site troubleshooting.'}\n"
        f"Preferred Writing Style: {style_dir}{sig_hint}\n"
        f"Optional Staff-Safe KB Links:\n{ext_block}"
    )

    internal_note = ""
    staff_reply = ""
    used_model = "fallback"

    try:
        raw = pr.generate_local_ollama(org_cfg, sys_prompt, user_prompt)
        m = re.search(r"\{.*\}", raw or "", re.S)
        if m:
            parsed = json.loads(m.group(0))
            internal_note = str(parsed.get("internal_note") or "").strip()
            staff_reply = str(parsed.get("staff_reply") or "").strip()
            used_model = str((org_cfg.get("local_ollama") or {}).get("model") or "local_ollama")
    except Exception:
        pass

    if not internal_note:
        rm_str = f" (Room {room})" if room else ""
        internal_note = (
            f"On-site visit at {site}{rm_str} for Ticket #{target_key} ({subject}).\n"
            f"- Field notes: {notes_raw or 'Inspected device/setup on site and tested functionality.'}\n"
            f"- Status: Verified working on site; ready for user confirmation / ticket closure."
        )
    if not staff_reply:
        rm_str = f" in Room {room}" if room else ""
        action_line = f" ({notes_raw})" if notes_raw else ""
        sig_suffix = f"\n\n{sig_line}" if sig_line else ""
        staff_reply = (
            f"Hi there — I stopped by{rm_str} to take care of this issue{action_line} and verified everything is working properly. "
            f"Please give it a quick test when you have a moment and let me know if anything else pops up; otherwise I will go ahead and close this ticket out.{sig_suffix}"
        )

    # Audience firewall check on staff_reply
    if INTERNAL_FIREWALL_RE.search(staff_reply):
        staff_reply = INTERNAL_FIREWALL_RE.sub("[internal step omitted]", staff_reply)

    if target_key in ov["room_notes_queue"]:
        if notes_raw:
            ov["room_notes_queue"][target_key]["shorthand"] = notes_raw
        ov["room_notes_queue"][target_key]["internal_draft"] = internal_note
        ov["room_notes_queue"][target_key]["staff_draft"] = staff_reply
        eng.save_state(profile_dir, st)

    return {
        "ok": True,
        "ticket_id": target_key,
        "model": used_model,
        "internal_note": internal_note,
        "staff_reply": staff_reply,
    }


def manage_tomorrow_plan(profile_dir: pathlib.Path, payload: dict[str, Any]) -> dict[str, Any]:
    zone_cfg = eng.load_zone_config(profile_dir)
    action = str(payload.get("action") or "add").strip().lower()
    raw_site = str(payload.get("site") or "").strip()
    site = _resolve_known_site(raw_site, zone_cfg) if raw_site else ""
    ndp = load_next_day_plan(profile_dir)
    target_date = str(payload.get("target_date") or "").strip() or _next_workday_iso()

    if action == "clear":
        ndp = {"target_date": "", "start_site": "", "pinned_sites": [], "notes": {}}
        save_next_day_plan(profile_dir, ndp)
        return {"ok": True, "action": "clear", "tomorrow_plan": ndp}

    if not site:
        return {"ok": False, "error": "site is required."}

    ndp["target_date"] = target_date
    pinned = list(ndp.get("pinned_sites") or [])
    if action == "set_start":
        ndp["start_site"] = site
        ndp["start_source"] = "manual"
        if site not in pinned:
            pinned.insert(0, site)
    elif action == "add":
        if site not in pinned:
            pinned.append(site)
    elif action == "remove":
        pinned = [s for s in pinned if s.lower() != site.lower()]
        if str(ndp.get("start_site") or "").lower() == site.lower():
            ndp["start_site"] = ""
    else:
        return {"ok": False, "error": f"Unknown tomorrow plan action: {action}"}

    ndp["pinned_sites"] = pinned
    if payload.get("note"):
        ndp.setdefault("notes", {})[site] = str(payload["note"]).strip()[:240]
    save_next_day_plan(profile_dir, ndp)
    return {"ok": True, "action": action, "site": site, "tomorrow_plan": ndp}


def apply_route_override(profile_dir: pathlib.Path, payload: dict[str, Any]) -> dict[str, Any]:
    st = eng.load_state(profile_dir)
    zone_cfg = eng.load_zone_config(profile_dir)
    ov = ensure_route_overrides(st)
    action = str(payload.get("action") or "").strip().lower()
    raw_site = str(payload.get("site") or "").strip()
    site = _resolve_known_site(raw_site, zone_cfg) if raw_site else ""
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    if action == "reset":
        # Keep pending room notes queue when resetting route order so you never lose hallway notes!
        saved_notes = dict(ov.get("room_notes_queue") or {})
        st["route_overrides"] = default_route_overrides()
        st["route_overrides"]["room_notes_queue"] = saved_notes
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "reset"}

    if action == "clear_start":
        ov["start_site"] = ""
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "clear_start"}

    if action == "clear_current":
        st["current_site"] = ""
        ov["heading_site"] = ""
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "clear_current"}

    if action in ("ack_outage", "unack_outage"):
        aid = str(payload.get("outage_id") or "").strip()
        if not aid:
            return {"ok": False, "error": "outage_id is required."}
        cur_ack = [str(x) for x in (ov.get("ack_outages") or []) if str(x).strip()]
        if action == "ack_outage":
            if aid not in cur_ack:
                cur_ack.append(aid)
        else:
            cur_ack = [x for x in cur_ack if x != aid]
        ov["ack_outages"] = cur_ack[-20:]
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": action, "outage_id": aid, "ack_outages": ov["ack_outages"]}

    if action == "toggle_break":
        bnum = int(payload.get("break_num") or 1)
        cur_b = [int(x) for x in ov.get("breaks_taken") or []]
        if bnum in cur_b:
            cur_b.remove(bnum)
        else:
            cur_b.append(bnum)
        ov["breaks_taken"] = sorted(set(cur_b))
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "toggle_break", "breaks_taken": ov["breaks_taken"]}

    if action == "set_lunch":
        if "lunch_taken" in payload and payload["lunch_taken"] is not None:
            ov["lunch_taken"] = bool(payload["lunch_taken"])
        if payload.get("lunch_start"):
            ls = str(payload["lunch_start"]).strip()
            if ls.lower() == "auto":
                ov["lunch_start"] = "auto"
                ov["lunch_taken"] = False
            else:
                pm = parse_time_to_minutes(ls)
                if pm is None:
                    return {"ok": False, "error": "Invalid lunch time."}
                ov["lunch_start"] = fmt_minutes_12h(pm)
                ov["lunch_taken"] = False
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "set_lunch", "lunch_taken": ov["lunch_taken"], "lunch_start": ov["lunch_start"]}

    if action == "set_delivery_status":
        did = str(payload.get("delivery_id") or "").strip()
        st_val = str(payload.get("status") or "").strip().lower()
        if not did:
            return {"ok": False, "error": "delivery_id is required."}
        if st_val in ("", "clear"):
            ov["delivery_statuses"].pop(did, None)
        elif st_val in ("grab_today", "later_or_another_day", "teammate_grabbing"):
            ov["delivery_statuses"][did] = st_val
        else:
            return {"ok": False, "error": f"Invalid delivery status: {st_val}"}
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "set_delivery_status", "delivery_id": did, "status": st_val}

    if action == "dismiss_start_conflict":
        ckey = str(payload.get("conflict_key") or "").strip().lower()
        if not ckey:
            return {"ok": False, "error": "conflict_key is required."}
        cur_dis = [str(x).strip().lower() for x in (ov.get("dismissed_start_conflicts") or [])]
        if ckey not in cur_dis:
            cur_dis.append(ckey)
        ov["dismissed_start_conflicts"] = cur_dis[-30:]
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "dismiss_start_conflict", "conflict_key": ckey}

    if not site:
        return {"ok": False, "error": f"Site is required for action '{action}'."}

    if action == "confirm_likely_start":
        ov["start_site"] = site
        ov["confirmed_likely_start_site"] = site
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
        if site not in ov["added_sites"]:
            ov["added_sites"].append(site)
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "confirm_likely_start", "site": site}

    if action == "confirm_directive_start":
        ov["confirmed_directive_site"] = site
        ov["dismissed_directive_sites"] = [s for s in (ov.get("dismissed_directive_sites") or []) if s.lower() != site.lower()]
        if site not in ov["added_sites"]:
            ov["added_sites"].append(site)
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "confirm_directive_start", "site": site}

    if action == "dismiss_directive_start":
        cur_dis = [str(s) for s in (ov.get("dismissed_directive_sites") or [])]
        if site.lower() not in {x.lower() for x in cur_dis}:
            cur_dis.append(site)
        ov["dismissed_directive_sites"] = cur_dis
        if str(ov.get("confirmed_directive_site") or "").lower() == site.lower():
            ov["confirmed_directive_site"] = ""
        eng.save_state(profile_dir, st)
        return {"ok": True, "action": "dismiss_directive_start", "site": site}

    if action == "set_start":
        ov["start_site"] = site
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
        if site not in ov["added_sites"]:
            ov["added_sites"].append(site)
    elif action == "set_current":
        prev_cur = str(st.get("current_site") or "").strip()
        prev_depart = ov["departures"].get(prev_cur, "") if prev_cur else ""
        if prev_cur and prev_cur.lower() != site.lower() and prev_depart:
            _fc.record_travel_leg(profile_dir, prev_cur, site, prev_depart, now_iso)
        st["current_site"] = site
        ov["heading_site"] = ""
        ov["arrivals"].setdefault(site, now_iso)
        if not ov.get("first_arrival_site"):
            ov["first_arrival_site"] = site
            _fc.record_start_arrival(
                profile_dir,
                site,
                now_iso,
                planned_site=str(ov.get("start_site") or ""),
                meeting_sites=[str(m.get("location") or "") for m in (st.get("meetings") or []) if isinstance(m, dict)],
                now_dt=_SELFTEST_NOW_DT,
            )
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
    elif action == "heading_to":
        prev_cur = str(st.get("current_site") or "").strip()
        if prev_cur and prev_cur.lower() != site.lower():
            ov["departures"][prev_cur] = now_iso
        st["current_site"] = ""
        ov["heading_site"] = site
        ov["skipped_sites"] = [s for s in ov["skipped_sites"] if s.lower() != site.lower()]
        ov["completed_sites"].pop(site, None)
        if site not in ov["added_sites"]:
            ov["added_sites"].append(site)
        cur_order = [s for s in (ov.get("custom_order") or []) if s.lower() != site.lower()]
        ov["custom_order"] = [site] + cur_order
    elif action == "set_stay":
        mins = int(payload.get("minutes") or 0)
        if mins <= 0:
            ov["stay_overrides"].pop(site, None)
        else:
            ov["stay_overrides"][site] = max(10, min(120, mins))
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
        if str(ov.get("heading_site") or "").lower() == site.lower():
            ov["heading_site"] = ""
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
