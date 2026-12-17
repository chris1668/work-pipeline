"""Phase C Engine for WorkPipeline Dispatch:
- Rolling Ticket Metrics Ledger (Category Mix, Impact-Weighted Score, Zone/Team & Weekly Trends + CSV import)
- Personal Development (PD) Goal & Evidence Tracker (.docx + OneDrive/Word tab sync)
- Passive Android Geofence Webhook (OwnTracks & Tasker compatible, zero home-GPS retention)
"""
from __future__ import annotations

import base64
import csv
import datetime
import hmac
import io
import json
import math
import pathlib
import re
import secrets
import tempfile
from typing import Any

from core import docx_ingest as di
from core import privacy_gate as pg
from modules.work_dispatch import engine as eng
from modules.work_kb import studio as kbs

RESOLVED_STATUS_RE = re.compile(r"\b(resolved|closed|completed|done|cancelled)\b", re.I)
WAITING_STATUS_RE = re.compile(r"\b(pending|waiting|on\s+hold)\b", re.I)

DEFAULT_IMPACT_WEIGHTS: dict[str, float] = {
    "P0": 4.0,
    "P1": 3.0,
    "P2": 1.5,
    "P3": 0.75,
    "chromebook_batch": 0.75,
}

CATEGORY_LABELS: dict[str, str] = {
    "classroom_av_hot": "Classroom / AV & Display",
    "network_wifi": "Network / Wi-Fi / Phone",
    "staff_device": "Staff Laptop / Desktop",
    "printer_copier": "Printer / Copier",
    "accounts_software": "Accounts / Software / Apps",
    "chromebook_batch": "Chromebook Repair",
    "general_field": "General Field Support",
}

CATEGORY_RULES: list[tuple[str, str]] = [
    (
        "classroom_av_hot",
        r"\b(projector|miracast|screenbeam|apple\s*tv|airplay|smart\s*board|promethean|viewsonic|interactive\s*(panel|display|board)|doc\s*cam|document\s*camera|classroom\s*(audio|speaker|mic|sound|tv|display)|intercom|bell\s*system|pa\s*system|hdmi)\b",
    ),
    (
        "network_wifi",
        r"\b(wi-?fi|wireless|network|ethernet|switch|access\s*point|\bap\b|idf|mdf|vlan|dhcp|dns|internet\s*(down|out)|meraki|voip|desk\s*phone|cisco\s*phone|jack\s*not\s*working)\b",
    ),
    (
        "printer_copier",
        r"\b(printer|copier|papercut|toner|paper\s*jam|scanner|ricoh|xerox|sharp\s*copier|laserjet|print\s*queue|badge\s*tap)\b",
    ),
    (
        "chromebook_batch",
        r"\b(chromebook|chrome\s*book|cb\s*repair|cracked\s*screen|missing\s*key|broken\s*hinge|loaner\s*cart|student\s*device)\b",
    ),
    (
        "staff_device",
        r"\b(macbook|imac|laptop|desktop|workstation|windows\s*1[01]|jamf|intune|docking\s*station|dock|dual\s*monitor|second\s*monitor|staff\s*ipad|surface|blue\s*screen|bitlocker)\b",
    ),
    (
        "accounts_software",
        r"\b(password|login|log\s*in|account|locked\s*out|\bmfa\b|\bsso\b|clever|classlink|synergy|canvas|outlook|teams|office\s*365|google\s*drive|software\s*install|license|adobe|zoom|email)\b",
    ),
]


def _wd_dir(profile_dir: pathlib.Path) -> pathlib.Path:
    d = profile_dir / "work_dispatch"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_json(path: pathlib.Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def _save_json(path: pathlib.Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------------------
# 1. TICKET METRICS LEDGER (Category Mix, Impact Weights, Zone & Weekly Trends)
# ---------------------------------------------------------------------------

def metrics_ledger_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return _wd_dir(profile_dir) / "metrics_ledger.json"


def _norm_name(val: str) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip()).lower()


def _parse_date_iso(raw_val: str, fallback: str = "") -> str:
    txt = str(raw_val or "").strip()
    if not txt:
        return fallback
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T\s](\d{2}:\d{2}(?::\d{2})?))?", txt)
    if m_iso:
        return f"{m_iso.group(1)}T{m_iso.group(2)}" if m_iso.group(2) else m_iso.group(1)
    for fmt in (
        "%m/%d/%Y %I:%M %p",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%m/%d/%Y",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d",
        "%b %d, %Y %I:%M %p",
        "%b %d, %Y",
        "%d-%b-%Y %H:%M",
        "%d-%b-%Y",
    ):
        try:
            dt = datetime.datetime.strptime(txt[:25].strip(), fmt)
            return dt.strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            continue
    return txt[:19]


def _week_key(date_str: str) -> str:
    d_part = str(date_str or "")[:10]
    try:
        dt = datetime.date.fromisoformat(d_part)
        iso = dt.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    except ValueError:
        return ""


def classify_ticket_category(
    subject: str,
    snippet: str = "",
    raw_type: str = "",
    deprioritized_cb: bool = False,
    impact_tier: str = "P2",
) -> str:
    blob = f"{subject} {snippet} {raw_type}".strip()
    if deprioritized_cb:
        return "chromebook_batch"
    # If subject explicitly mentions Chromebook hardware repair without a P0/P1 outage escalation
    if re.search(r"\b(chromebook|chrome\s*book)\b", blob, re.I) and impact_tier not in ("P0", "P1"):
        return "chromebook_batch"
    for cat_key, pattern in CATEGORY_RULES:
        if re.search(pattern, blob, re.I):
            return cat_key
    return "general_field"


def _resolve_impact_weights(zone_cfg: dict[str, Any]) -> dict[str, float]:
    out = dict(DEFAULT_IMPACT_WEIGHTS)
    custom = (zone_cfg.get("metrics") or {}).get("impact_weights") or {}
    for k, v in custom.items():
        if k in out:
            try:
                out[k] = max(0.1, float(v))
            except (TypeError, ValueError):
                pass
    return out


def _ticket_impact_points(row: dict[str, Any], category: str, weights: dict[str, float]) -> float:
    tier = str(row.get("impact_tier") or "P2").upper()
    if tier == "P0":
        return weights["P0"]
    if tier == "P1":
        return weights["P1"]
    if category == "chromebook_batch" or row.get("deprioritized_cb"):
        return weights["chromebook_batch"]
    if tier == "P3":
        return weights["P3"]
    return weights["P2"]


def record_metrics_tickets(
    profile_dir: pathlib.Path,
    tickets: list[dict[str, Any]],
    zone_cfg: dict[str, Any] | None = None,
    source_tag: str = "browser_sync",
) -> dict[str, Any]:
    if not tickets:
        return {"ok": True, "recorded": 0, "total": 0}
    if zone_cfg is None:
        zone_cfg = eng.load_zone_config(profile_dir)

    ledger = _load_json(metrics_ledger_path(profile_dir), {"updated_at": "", "tickets": {}})
    store: dict[str, dict[str, Any]] = ledger.setdefault("tickets", {})
    sites_cfg = zone_cfg.get("sites") or {}
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")
    today_iso = datetime.date.today().isoformat()
    recorded = 0

    for raw in tickets:
        tid = str(raw.get("id") or "").strip().lstrip("#")
        if not tid:
            continue
        prev = store.get(tid) or {}
        raw_subj = str(raw.get("subject") or "").strip()
        subject = raw_subj or f"Ticket #{tid}"
        snippet = str(raw.get("snippet") or "")
        raw_type = str(raw.get("category") or raw.get("type") or raw.get("item") or "").strip()
        group = str(raw.get("group") or prev.get("group") or "").strip()
        assignee = str(raw.get("assignee") or prev.get("assignee") or "Unassigned").strip() or "Unassigned"

        raw_site = str(raw.get("site") or "").strip()
        matched_site = eng.match_site(f"{raw_site} {subject} {snippet}", zone_cfg)
        if matched_site != "Unmapped / District":
            site = matched_site
        else:
            site = raw_site or str(prev.get("site") or "Unmapped / District")
        site_meta = sites_cfg.get(site) or {}
        site_zone = str(site_meta.get("zone") or prev.get("site_zone") or "Unmapped")

        status = str(raw.get("status") or prev.get("status") or "Open").strip()
        priority = str(raw.get("priority") or prev.get("priority") or "Medium").strip()
        days_waiting = int(raw.get("days_waiting") or prev.get("days_waiting") or 0)
        is_resolved = bool(RESOLVED_STATUS_RE.search(status))
        created_at = _parse_date_iso(str(raw.get("created_at") or ""), str(prev.get("created_at") or today_iso))[:19]
        resolved_at = _parse_date_iso(
            str(raw.get("resolved_at") or ""),
            str(prev.get("resolved_at") or (now_iso if is_resolved else "")),
        )[:19]

        scored = eng.score_ticket_impact(
            {"subject": subject, "snippet": snippet, "status": status, "priority": priority, "days_waiting": days_waiting},
            zone_cfg,
        )
        dep_cb = bool(scored.get("deprioritized"))
        # Preserve an already-classified specific category if current sync lacks subject/type text
        if raw_subj or snippet or raw_type or dep_cb:
            category = classify_ticket_category(subject, snippet, raw_type, dep_cb, scored["impact_tier"])
        else:
            category = str(prev.get("category") or ("chromebook_batch" if prev.get("deprioritized_cb") else "general_field"))

        # Preserve prior higher-signal impact tier if current sync is a bare placeholder subject
        impact_tier = scored["impact_tier"]
        if not raw_subj and not snippet and prev.get("impact_tier"):
            impact_tier = str(prev["impact_tier"])
            dep_cb = bool(prev.get("deprioritized_cb"))

        store[tid] = {
            "id": tid,
            "group": group,
            "assignee": assignee,
            "assigned_to_me": eng.is_assigned_to_me({"assignee": assignee}, zone_cfg),
            "in_zone": eng.is_in_zone({"group": group, "site": site, "subject": subject, "snippet": snippet, "assignee": assignee}, zone_cfg),
            "site": site,
            "site_zone": site_zone,
            "status": status,
            "is_resolved": is_resolved,
            "is_waiting": bool(WAITING_STATUS_RE.search(status)),
            "priority": priority,
            "impact_tier": impact_tier,
            "deprioritized_cb": dep_cb,
            "category": category,
            "days_waiting": days_waiting,
            "created_at": created_at,
            "resolved_at": resolved_at,
            "first_seen": prev.get("first_seen") or now_iso,
            "last_seen": now_iso,
            "source": source_tag,
        }
        recorded += 1

    ledger["updated_at"] = now_iso
    _save_json(metrics_ledger_path(profile_dir), ledger)
    return {"ok": True, "recorded": recorded, "total": len(store)}


def import_metrics_csv(profile_dir: pathlib.Path, csv_text: str) -> dict[str, Any]:
    if not csv_text or not csv_text.strip():
        return {"ok": False, "error": "CSV text is empty."}
    zone_cfg = eng.load_zone_config(profile_dir)

    sample = csv_text[:2048]
    dialect = csv.excel_tab if ("\t" in sample and sample.count("\t") >= sample.count(",")) else csv.excel
    reader = csv.DictReader(io.StringIO(csv_text.strip()), dialect=dialect)

    def _pick(row: dict[str, Any], keys: tuple[str, ...]) -> str:
        low = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
        for k in keys:
            if k in low and low[k]:
                return low[k]
        for col, val in low.items():
            if val and any(k in col for k in keys):
                return val
        return ""

    parsed: list[dict[str, Any]] = []
    for row in reader:
        tid = _pick(row, ("ticket id", "id", "ticket #", "ticket number", "display id"))
        tid = re.sub(r"[^0-9A-Za-z_-]", "", tid)
        if not tid:
            continue
        parsed.append({
            "id": tid,
            "subject": _pick(row, ("subject", "title", "summary")) or f"Ticket #{tid}",
            "type": _pick(row, ("category", "sub-category", "subcategory", "item", "ticket type", "type")),
            "group": _pick(row, ("group", "assignment group", "team")),
            "assignee": _pick(row, ("agent", "responder", "assigned to", "assignee", "technician")) or "Unassigned",
            "site": _pick(row, ("location", "site", "school", "department", "building")),
            "status": _pick(row, ("status", "state")) or "Open",
            "priority": _pick(row, ("priority", "urgency")) or "Medium",
            "created_at": _pick(row, ("created time", "created at", "created")),
            "resolved_at": _pick(row, ("resolved time", "closed time", "resolved at", "closed at")),
        })

    if not parsed:
        return {"ok": False, "error": "No valid ticket rows found. Include columns such as Ticket ID, Subject, Agent, Group, Status, and Location."}
    res = record_metrics_tickets(profile_dir, parsed, zone_cfg=zone_cfg, source_tag="csv_import")
    res["imported_rows"] = len(parsed)
    return res


def build_metrics_summary(
    profile_dir: pathlib.Path,
    safe_screen: bool = True,
    days_window: int = 30,
) -> dict[str, Any]:
    zone_cfg = eng.load_zone_config(profile_dir)
    local_ov = eng.load_local_override(profile_dir)
    mcfg = zone_cfg.get("metrics") or {}
    sites_cfg = zone_cfg.get("sites") or {}
    weights = _resolve_impact_weights(zone_cfg)
    peer_label = str(mcfg.get("peer_group_label") or "Peer Tier 1")
    zone_label = str(mcfg.get("zone_team_label") or zone_cfg.get("zone_name") or "Field Zone")

    my_names = {_norm_name(n) for n in (zone_cfg.get("assigned_tech_names") or []) if str(n).strip()}
    zone_mates = {
        _norm_name(n)
        for n in (list(zone_cfg.get("teammates") or []) + list(mcfg.get("zone_teammates") or []) + list(local_ov.get("zone_teammates") or []))
        if str(n).strip()
    }
    peer_tokens = [_norm_name(t) for t in (mcfg.get("peer_group_matches") or []) if str(t).strip()]

    # Ensure currently active daily tickets are represented in ledger
    st = eng.load_state(profile_dir)
    if st.get("tickets"):
        record_metrics_tickets(profile_dir, st["tickets"], zone_cfg=zone_cfg, source_tag="daily_state")

    ledger = _load_json(metrics_ledger_path(profile_dir), {"updated_at": "", "tickets": {}})
    all_rows = list((ledger.get("tickets") or {}).values())
    cutoff_iso = (datetime.date.today() - datetime.timedelta(days=max(1, int(days_window)))).isoformat()

    def _row_date(r: dict[str, Any]) -> str:
        if r.get("is_resolved") and r.get("resolved_at"):
            return str(r.get("resolved_at"))[:10]
        return str(r.get("created_at") or r.get("last_seen") or "9999")[:10]

    rows = [
        r for r in all_rows
        if max(_row_date(r), str(r.get("last_seen") or "")[:10]) >= cutoff_iso
    ]

    by_agent: dict[str, dict[str, Any]] = {}
    by_site: dict[str, dict[str, Any]] = {}
    by_zone: dict[str, dict[str, Any]] = {}
    by_cat: dict[str, dict[str, Any]] = {}
    by_week: dict[str, dict[str, Any]] = {}
    alias_map: dict[str, str] = {}
    peer_seq = 0
    win_cb_total = 0
    win_hi_total = 0

    def _display_agent(raw_name: str, is_me: bool) -> str:
        if is_me:
            return "You"
        if _norm_name(raw_name) in ("", "unassigned", "none"):
            return "Unassigned"
        if not safe_screen:
            return raw_name
        nonlocal peer_seq
        key = _norm_name(raw_name)
        if key not in alias_map:
            peer_seq += 1
            alias_map[key] = f"Colleague #{peer_seq}"
        return alias_map[key]

    for r in rows:
        raw_agent = str(r.get("assignee") or "Unassigned").strip() or "Unassigned"
        norm_a = _norm_name(raw_agent)
        is_me = bool(r.get("assigned_to_me")) or (norm_a in my_names)
        in_zone = bool(r.get("in_zone")) or (norm_a in zone_mates)
        grp_low = _norm_name(r.get("group") or "")
        in_peer = in_zone or (not peer_tokens) or any(tok in grp_low for tok in peer_tokens)
        if not in_peer and not is_me:
            continue

        cat = str(r.get("category") or ("chromebook_batch" if r.get("deprioritized_cb") else "general_field"))
        if cat not in CATEGORY_LABELS:
            cat = "general_field"
        is_cb = (cat == "chromebook_batch") or bool(r.get("deprioritized_cb"))
        is_hi = r.get("impact_tier") in ("P0", "P1")
        is_res = bool(r.get("is_resolved"))
        pts = _ticket_impact_points(r, cat, weights)

        if is_cb:
            win_cb_total += 1
        if is_hi:
            win_hi_total += 1

        sname = str(r.get("site") or "Unmapped / District")
        smeta = sites_cfg.get(sname) or {}
        szone = str(smeta.get("zone") or r.get("site_zone") or "Unmapped")
        in_primary = bool(smeta.get("in_primary_zone", True)) if smeta else False

        scope = "me" if is_me else ("zone" if in_zone else "peer")
        key = "me" if is_me else norm_a
        rec = by_agent.setdefault(key, {
            "display_name": _display_agent(raw_agent, is_me),
            "is_me": is_me,
            "in_zone": in_zone or is_me,
            "scope": scope,
            "total": 0,
            "open": 0,
            "resolved": 0,
            "waiting": 0,
            "high_impact": 0,
            "cb_batch": 0,
            "standard_field": 0,
            "impact_score": 0.0,
            "resolved_impact_score": 0.0,
            "categories": {},
            "_sites": set(),
        })
        if in_zone or is_me:
            rec["in_zone"] = True
        rec["total"] += 1
        rec["impact_score"] += pts
        rec["categories"][cat] = rec["categories"].get(cat, 0) + 1
        if sname and not sname.lower().startswith("unmapped"):
            rec["_sites"].add(sname)

        if is_res:
            rec["resolved"] += 1
            rec["resolved_impact_score"] += pts
        else:
            rec["open"] += 1
            if r.get("is_waiting"):
                rec["waiting"] += 1

        if is_hi:
            rec["high_impact"] += 1
        elif is_cb:
            rec["cb_batch"] += 1
        else:
            rec["standard_field"] += 1

        # Category breakdown
        crec = by_cat.setdefault(cat, {
            "category": cat,
            "label": CATEGORY_LABELS.get(cat, cat),
            "total": 0,
            "open": 0,
            "resolved": 0,
            "high_impact": 0,
            "impact_score": 0.0,
        })
        crec["total"] += 1
        crec["impact_score"] += pts
        if is_res:
            crec["resolved"] += 1
        else:
            crec["open"] += 1
        if is_hi:
            crec["high_impact"] += 1

        # Feeder Zone breakdown
        zrec = by_zone.setdefault(szone, {
            "zone": szone,
            "total": 0,
            "open": 0,
            "resolved": 0,
            "high_impact": 0,
            "cb_batch": 0,
            "impact_score": 0.0,
        })
        zrec["total"] += 1
        zrec["impact_score"] += pts
        if is_res:
            zrec["resolved"] += 1
        else:
            zrec["open"] += 1
        if is_hi:
            zrec["high_impact"] += 1
        if is_cb:
            zrec["cb_batch"] += 1

        # Site breakdown (all recognized district sites + primary flag)
        srec = by_site.setdefault(sname, {
            "site": sname,
            "zone": szone,
            "in_primary_zone": in_primary,
            "open": 0,
            "resolved": 0,
            "high_impact": 0,
            "cb_batch": 0,
            "total": 0,
            "impact_score": 0.0,
        })
        srec["total"] += 1
        srec["impact_score"] += pts
        if is_res:
            srec["resolved"] += 1
        else:
            srec["open"] += 1
        if is_hi:
            srec["high_impact"] += 1
        if is_cb:
            srec["cb_batch"] += 1

        # Weekly trends
        wk = _week_key(_row_date(r))
        if wk:
            wrec = by_week.setdefault(wk, {
                "week": wk,
                "total": 0,
                "resolved": 0,
                "high_impact": 0,
                "cb_batch": 0,
                "my_total": 0,
                "my_resolved": 0,
                "my_impact": 0.0,
                "peer_impact_sum": 0.0,
                "_peer_agents": set(),
            })
            wrec["total"] += 1
            if is_res:
                wrec["resolved"] += 1
            if is_hi:
                wrec["high_impact"] += 1
            if is_cb:
                wrec["cb_batch"] += 1
            if is_me:
                wrec["my_total"] += 1
                if is_res:
                    wrec["my_resolved"] += 1
                wrec["my_impact"] += pts
            elif norm_a not in ("unassigned", "none", ""):
                wrec["peer_impact_sum"] += pts
                wrec["_peer_agents"].add(norm_a)

    # Finalize agent metrics
    for a in by_agent.values():
        tot = max(1, a["total"])
        a["impact_score"] = round(a["impact_score"], 1)
        a["resolved_impact_score"] = round(a["resolved_impact_score"], 1)
        a["cb_pct"] = round((a["cb_batch"] / tot) * 100, 1)
        a["high_impact_pct"] = round((a["high_impact"] / tot) * 100, 1)
        a["campuses_covered"] = len(a.pop("_sites", set()))
        cats = a.get("categories") or {}
        top_cat = max(cats.items(), key=lambda kv: kv[1])[0] if cats else "general_field"
        a["top_category"] = CATEGORY_LABELS.get(top_cat, top_cat)

    me_row = by_agent.get("me") or {
        "display_name": "You", "is_me": True, "in_zone": True, "scope": "me",
        "total": 0, "open": 0, "resolved": 0, "waiting": 0, "high_impact": 0,
        "cb_batch": 0, "standard_field": 0, "impact_score": 0.0,
        "resolved_impact_score": 0.0, "cb_pct": 0.0, "high_impact_pct": 0.0,
        "campuses_covered": 0, "top_category": "-", "categories": {},
    }
    named_agents = [a for k, a in by_agent.items() if k not in ("unassigned", "none", "")]
    zone_peers = [a for a in named_agents if a["in_zone"] and not a["is_me"]]
    all_peers = [a for a in named_agents if not a["is_me"]]

    def _avg(group_rows: list[dict[str, Any]], field: str) -> float:
        if not group_rows:
            return 0.0
        return round(sum(float(x.get(field) or 0) for x in group_rows) / len(group_rows), 1)

    leaderboard = sorted(
        named_agents,
        key=lambda x: (-x["impact_score"], -x["resolved"], -x["total"], x["display_name"]),
    )

    tracked_total = sum(c["total"] for c in by_cat.values()) or 1
    category_breakdown = sorted(
        [
            {
                **c,
                "impact_score": round(c["impact_score"], 1),
                "pct": round((c["total"] / tracked_total) * 100, 1),
            }
            for c in by_cat.values()
        ],
        key=lambda x: (-x["total"], x["label"]),
    )

    zone_breakdown = sorted(
        [
            {
                **z,
                "impact_score": round(z["impact_score"], 1),
                "cb_pct": round((z["cb_batch"] / max(1, z["total"])) * 100, 1),
            }
            for z in by_zone.values()
        ],
        key=lambda x: (-x["impact_score"], -x["total"], x["zone"]),
    )

    site_breakdown = sorted(
        [
            {
                **s,
                "impact_score": round(s["impact_score"], 1),
                "cb_pct": round((s["cb_batch"] / max(1, s["total"])) * 100, 1),
            }
            for s in by_site.values()
        ],
        key=lambda x: (-x["impact_score"], -x["open"], -x["total"], x["site"]),
    )

    weekly_trends = []
    for wk in sorted(by_week.keys())[-12:]:
        w = by_week[wk]
        p_cnt = len(w.pop("_peer_agents", set()))
        weekly_trends.append({
            "week": w["week"],
            "total": w["total"],
            "resolved": w["resolved"],
            "high_impact": w["high_impact"],
            "cb_batch": w["cb_batch"],
            "cb_pct": round((w["cb_batch"] / max(1, w["total"])) * 100, 1),
            "my_total": w["my_total"],
            "my_resolved": w["my_resolved"],
            "my_impact": round(w["my_impact"], 1),
            "peer_avg_impact": round(w["peer_impact_sum"] / p_cnt, 1) if p_cnt else 0.0,
        })

    return {
        "ok": True,
        "safe_screen": safe_screen,
        "days_window": days_window,
        "updated_at": ledger.get("updated_at") or "Not synced yet",
        "peer_group_label": peer_label,
        "zone_team_label": zone_label,
        "impact_weights": weights,
        "ledger_total_tickets": len(all_rows),
        "window_tickets": len(rows),
        "window_cb_pct": round((win_cb_total / max(1, len(rows))) * 100, 1),
        "window_high_impact_pct": round((win_hi_total / max(1, len(rows))) * 100, 1),
        "me": me_row,
        "zone_peer_count": len(zone_peers),
        "all_peer_count": len(all_peers),
        "zone_avg": {
            "total": _avg(zone_peers, "total"),
            "open": _avg(zone_peers, "open"),
            "resolved": _avg(zone_peers, "resolved"),
            "high_impact": _avg(zone_peers, "high_impact"),
            "impact_score": _avg(zone_peers, "impact_score"),
            "cb_pct": _avg(zone_peers, "cb_pct"),
            "campuses_covered": _avg(zone_peers, "campuses_covered"),
        },
        "peer_tier_avg": {
            "total": _avg(all_peers, "total"),
            "open": _avg(all_peers, "open"),
            "resolved": _avg(all_peers, "resolved"),
            "high_impact": _avg(all_peers, "high_impact"),
            "impact_score": _avg(all_peers, "impact_score"),
            "cb_pct": _avg(all_peers, "cb_pct"),
            "campuses_covered": _avg(all_peers, "campuses_covered"),
        },
        "leaderboard": leaderboard[:30],
        "category_breakdown": category_breakdown,
        "zone_breakdown": zone_breakdown,
        "site_breakdown": site_breakdown[:40],
        "weekly_trends": weekly_trends,
    }


# ---------------------------------------------------------------------------
# 2. PERSONAL DEVELOPMENT (PD) TRACKER (OneDrive / Word Doc Sync)
# ---------------------------------------------------------------------------

def pd_state_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return _wd_dir(profile_dir) / "pd_state.json"


def _default_pd_state() -> dict[str, Any]:
    return {
        "cycle_label": "Multi-Year PD Cycle",
        "updated_at": "",
        "next_id": 1,
        "goals": [],
        "synced_docs": [],
    }


def load_pd_state(profile_dir: pathlib.Path) -> dict[str, Any]:
    st = _load_json(pd_state_path(profile_dir), None)
    if not isinstance(st, dict):
        st = _default_pd_state()
    st.setdefault("goals", [])
    st.setdefault("synced_docs", [])
    st.setdefault("next_id", len(st["goals"]) + 1)
    return st


def save_pd_state(profile_dir: pathlib.Path, state: dict[str, Any]) -> None:
    state["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    _save_json(pd_state_path(profile_dir), state)


def add_pd_goal(
    profile_dir: pathlib.Path,
    title: str,
    category: str = "technical",
    target_date: str = "",
    description: str = "",
) -> dict[str, Any]:
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("Goal title is required.")
    cat = "soft_skill" if str(category or "").lower() in ("soft", "soft_skill", "soft_skills", "soft skill") else "technical"
    st = load_pd_state(profile_dir)
    gid = int(st.get("next_id") or 1)
    st["next_id"] = gid + 1
    goal = {
        "id": gid,
        "title": clean_title[:160],
        "category": cat,
        "target_date": str(target_date or "").strip()[:20],
        "description": str(description or "").strip()[:500],
        "progress": 0,
        "status": "in_progress",
        "evidence": [],
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    st["goals"].append(goal)
    save_pd_state(profile_dir, st)
    return {"ok": True, "goal": goal}


def update_pd_goal(
    profile_dir: pathlib.Path,
    goal_id: int,
    progress: int | None = None,
    status: str | None = None,
    evidence_note: str | None = None,
    evidence_source: str = "manual",
) -> dict[str, Any]:
    st = load_pd_state(profile_dir)
    target = next((g for g in st["goals"] if int(g.get("id") or 0) == int(goal_id)), None)
    if not target:
        raise FileNotFoundError(f"PD goal #{goal_id} not found.")
    if progress is not None:
        p_val = max(0, min(100, int(progress)))
        target["progress"] = p_val
        if p_val == 100 and status is None:
            target["status"] = "completed"
    if status in ("planned", "in_progress", "completed"):
        target["status"] = status
    if evidence_note and evidence_note.strip():
        clean_ev = pg.scan_and_sanitize(evidence_note.strip(), profile_dir, audience="external").sanitized_text[:400]
        target.setdefault("evidence", []).insert(0, {
            "date": datetime.date.today().isoformat(),
            "source": str(evidence_source or "manual"),
            "note": clean_ev,
        })
    save_pd_state(profile_dir, st)
    return {"ok": True, "goal": target}


def delete_pd_goal(profile_dir: pathlib.Path, goal_id: int) -> dict[str, Any]:
    st = load_pd_state(profile_dir)
    before = len(st["goals"])
    st["goals"] = [g for g in st["goals"] if int(g.get("id") or 0) != int(goal_id)]
    save_pd_state(profile_dir, st)
    return {"ok": True, "removed": before - len(st["goals"])}


def _extract_goals_from_text(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    cur_cat = "technical"
    for raw_line in text.splitlines():
        ln = raw_line.strip()
        if not ln:
            continue
        low = ln.lower()
        if any(k in low for k in ("soft skill", "communication", "leadership", "collaboration", "interpersonal")):
            cur_cat = "soft_skill"
        elif any(k in low for k in ("technical goal", "tech goal", "technical skill", "certification", "automation")):
            cur_cat = "technical"
        m = re.match(r"^(?:goal\s*#?\d*[:\-]|[-*•]\s*(?:goal[:\-]\s*)?|\d+[.)]\s+)(.+)$", ln, re.I)
        if m:
            cand = m.group(1).strip()
            if 10 <= len(cand) <= 150:
                found.append((cand, cur_cat))
    return found[:12]


def import_pd_docx_bytes(profile_dir: pathlib.Path, filename: str, data_b64: str) -> dict[str, Any]:
    clean_name = pathlib.Path(filename or "pd_plan.docx").name
    ext = pathlib.Path(clean_name).suffix.lower()
    if ext not in {".docx", ".md", ".txt"}:
        raise ValueError("Upload a .docx, .md, or .txt Personal Development document.")
    if "," in data_b64:
        data_b64 = data_b64.split(",", 1)[1]
    raw = base64.b64decode(data_b64)
    if len(raw) > 15 * 1024 * 1024:
        raise ValueError("Document exceeds 15 MB limit.")

    with tempfile.TemporaryDirectory() as td:
        tmp_f = pathlib.Path(td) / clean_name
        tmp_f.write_bytes(raw)
        ing = di.ingest_note_file(tmp_f, pathlib.Path(td) / "media", run_vision=False)
        text = ing.get("text") or ""

    return _record_pd_doc_text(profile_dir, clean_name, text, source_url="", source_kind="docx_upload")


def ingest_pd_tab(profile_dir: pathlib.Path, pd_sync: dict[str, Any]) -> dict[str, Any]:
    title = str(pd_sync.get("title") or "OneDrive / Word PD Tab").strip()
    url = str(pd_sync.get("url") or "").strip()
    text = str(pd_sync.get("text") or "").strip()
    return _record_pd_doc_text(profile_dir, title, text, source_url=url, source_kind="onedrive_tab")


def _record_pd_doc_text(
    profile_dir: pathlib.Path,
    title: str,
    text: str,
    source_url: str,
    source_kind: str,
) -> dict[str, Any]:
    st = load_pd_state(profile_dir)
    scrubbed = pg.scan_and_sanitize(text[:12000], profile_dir, audience="external").sanitized_text
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    docs = [d for d in st.get("synced_docs", []) if d.get("title") != title]
    docs.insert(0, {
        "title": title,
        "source_kind": source_kind,
        "url": source_url,
        "synced_at": now_iso,
        "excerpt": scrubbed[:1200],
        "char_count": len(scrubbed),
    })
    st["synced_docs"] = docs[:10]

    existing_titles = {str(g.get("title", "")).lower() for g in st["goals"]}
    suggested = []
    for cand_title, cand_cat in _extract_goals_from_text(scrubbed):
        if cand_title.lower() not in existing_titles:
            suggested.append({"title": cand_title, "category": cand_cat})

    save_pd_state(profile_dir, st)
    return {"ok": True, "title": title, "char_count": len(scrubbed), "suggested_goals": suggested}


def suggest_recent_wins(profile_dir: pathlib.Path) -> list[dict[str, str]]:
    wins: list[dict[str, str]] = []
    st = eng.load_state(profile_dir)
    checked = set(st.get("checked_ids") or [])
    for t in st.get("tickets", []):
        tid = str(t.get("id") or "")
        if f"ticket:{tid}" in checked:
            subj = eng.safe_scrub(str(t.get("subject") or ""), profile_dir)
            wins.append({
                "source": "dispatch_ticket",
                "note": f"Resolved field ticket #{tid} ({t.get('site', 'Site')}): {subj[:110]}",
            })
    for art in kbs.list_ready_to_publish(profile_dir)[:8]:
        wins.append({
            "source": "kb_studio",
            "note": f"Authored WCAG-passing {art['audience']} KB guide: '{art['title']}' (status={art['publish_status']})",
        })
    return wins[:12]


def format_boss_checkin_summary(profile_dir: pathlib.Path) -> str:
    st = load_pd_state(profile_dir)
    lines = [f"# Personal Development Progress Update ({datetime.date.today().isoformat()})", ""]
    for cat_key, heading in (("technical", "## Technical Goals"), ("soft_skill", "## Soft Skills")):
        cat_goals = [g for g in st.get("goals", []) if g.get("category") == cat_key]
        lines.append(heading)
        if not cat_goals:
            lines.append("- (No goals logged in this category yet)")
        for g in cat_goals:
            tgt = f" | Target: {g['target_date']}" if g.get("target_date") else ""
            lines.append(f"- **{g['title']}** — {g.get('progress', 0)}% ({g.get('status', 'in_progress')}){tgt}")
            for ev in (g.get("evidence") or [])[:3]:
                lines.append(f"  - [{ev.get('date', '')}] {ev.get('note', '')}")
        lines.append("")
    return "\n".join(lines).strip()


# ---------------------------------------------------------------------------
# 3. PASSIVE ANDROID GEOFENCE WEBHOOK (Tasker / OwnTracks)
# ---------------------------------------------------------------------------

def geo_token_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return _wd_dir(profile_dir) / ".geo_token"


def location_log_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return _wd_dir(profile_dir) / "location_log.json"


def get_or_create_geo_token(profile_dir: pathlib.Path) -> str:
    p = geo_token_path(profile_dir)
    if p.exists():
        tok = p.read_text(encoding="utf-8").strip()
        if len(tok) >= 24:
            return tok
    tok = secrets.token_urlsafe(32)
    p.write_text(tok, encoding="utf-8")
    return tok


def verify_geo_token(profile_dir: pathlib.Path, provided: str, auth_header: str = "") -> bool:
    expected = get_or_create_geo_token(profile_dir)
    if provided and hmac.compare_digest(provided.strip(), expected):
        return True
    if auth_header and auth_header.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(auth_header.split(" ", 1)[1].strip()).decode("utf-8", errors="ignore")
            pwd = decoded.split(":", 1)[1] if ":" in decoded else decoded
            if hmac.compare_digest(pwd.strip(), expected):
                return True
        except Exception:
            return False
    return False


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _match_site_by_coords(lat: float, lon: float, zone_cfg: dict[str, Any], local_ov: dict[str, Any]) -> tuple[str, float]:
    best_site = ""
    best_dist = 1e12
    default_rad = float((zone_cfg.get("geofence") or {}).get("default_radius_m") or 250.0)
    coord_overrides = local_ov.get("site_coords") or {}

    for sname, smeta in (zone_cfg.get("sites") or {}).items():
        co = coord_overrides.get(sname) or {}
        slat = co.get("lat", smeta.get("lat"))
        slon = co.get("lon", smeta.get("lon"))
        if slat is None or slon is None:
            continue
        rad = float(co.get("radius_m") or smeta.get("radius_m") or default_rad)
        dist = _haversine_meters(lat, lon, float(slat), float(slon))
        if dist <= rad and dist < best_dist:
            best_dist = dist
            best_site = sname
    return best_site, best_dist


def handle_geofence_event(profile_dir: pathlib.Path, payload: dict[str, Any]) -> dict[str, Any]:
    from modules.work_dispatch import phase_d as _pd

    zone_cfg = eng.load_zone_config(profile_dir)
    local_ov = eng.load_local_override(profile_dir)

    ev_type = str(payload.get("_type") or "tasker").lower()
    event = str(payload.get("event") or "enter").lower()
    raw_site = str(payload.get("site") or payload.get("desc") or payload.get("region") or "").strip()

    matched_site = ""
    match_method = "none"
    if raw_site:
        cand = eng.match_site(raw_site, zone_cfg)
        if cand and cand != "Unmapped / District":
            matched_site = cand
            match_method = "name"

    if not matched_site and payload.get("lat") is not None and payload.get("lon") is not None:
        try:
            lat = float(payload["lat"])
            lon = float(payload["lon"])
            matched_site, dist_m = _match_site_by_coords(lat, lon, zone_cfg, local_ov)
            if matched_site:
                match_method = f"gps({int(dist_m)}m)"
        except (TypeError, ValueError):
            pass

    # Privacy guard: ignore unknown/home locations completely (never persist raw GPS coords)
    now_dt = _pd._SELFTEST_NOW_DT or datetime.datetime.now()
    now_iso = now_dt.isoformat(timespec="seconds")
    today_iso = now_dt.date().isoformat()
    dl_cfg = zone_cfg.get("delivery_logistics") or {}
    hub_site_low = str(
        dl_cfg.get("pickup_hub_site")
        or (zone_cfg.get("morning_brief") or {}).get("planning_space_label")
        or ""
    ).strip().lower()
    log = _load_json(location_log_path(profile_dir), {"date": today_iso, "events": []})
    prev_eod_hub = log.get("previous_eod_hub_visit") if isinstance(log.get("previous_eod_hub_visit"), dict) else {}
    if log.get("date") != today_iso:
        old_date = str(log.get("date") or "")
        for ev in (log.get("events") or []):
            if not isinstance(ev, dict):
                continue
            ev_site = str(ev.get("site") or "").strip()
            ev_time = str(ev.get("time") or "")
            ev_mins = _pd._iso_to_minutes(ev_time)
            if hub_site_low and ev_site.lower() == hub_site_low and (ev_mins is None or ev_mins >= 14 * 60):
                prev_eod_hub = {"date": old_date, "site": ev_site}
                break
        log = {"date": today_iso, "events": [], "previous_eod_hub_visit": prev_eod_hub}

    st = eng.load_state(profile_dir)
    ov = _pd.ensure_route_overrides(st)
    action = "ignored_non_work_zone"
    active_site = st.get("current_site", "")

    if event in ("leave", "exit"):
        if not matched_site or matched_site.lower() == active_site.lower():
            departed_name = matched_site or active_site
            if departed_name:
                ov["departures"][departed_name] = now_iso
            ov["last_location_event"] = {
                "site": departed_name or "Previous Site",
                "event": "leave",
                "at": now_iso,
                "source": ev_type,
                "method": match_method,
            }
            st["current_site"] = ""
            eng.save_state(profile_dir, st)
            active_site = ""
            action = "cleared_current_site"
            log["events"].insert(0, {
                "time": now_iso,
                "event": "leave",
                "site": departed_name or "Previous Site",
                "source": ev_type,
                "method": match_method,
            })
    elif matched_site:
        from modules.work_dispatch import field_context as _fc

        last_ev = ov.get("last_location_event") if isinstance(ov.get("last_location_event"), dict) else {}
        if last_ev.get("event") == "leave" and last_ev.get("site") and last_ev.get("at"):
            _fc.record_travel_leg(profile_dir, str(last_ev["site"]), matched_site, str(last_ev["at"]), now_iso)
        st["current_site"] = matched_site
        # Phase D / Milestone L: auto-record latest arrival & live location event (site name + time only, zero GPS)
        ov["arrivals"][matched_site] = now_iso
        if not ov.get("first_arrival_site"):
            ov["first_arrival_site"] = matched_site
            _fc.record_start_arrival(
                profile_dir,
                matched_site,
                now_iso,
                planned_site=str(ov.get("start_site") or ""),
                meeting_sites=[str(m.get("location") or "") for m in (st.get("meetings") or []) if isinstance(m, dict)],
                now_dt=now_dt,
            )
        ov["last_location_event"] = {
            "site": matched_site,
            "event": "enter",
            "at": now_iso,
            "source": ev_type,
            "method": match_method,
        }
        ov["skipped_sites"] = [s for s in ov.get("skipped_sites", []) if s.lower() != matched_site.lower()]
        ov["completed_sites"].pop(matched_site, None)
        eng.save_state(profile_dir, st)
        active_site = matched_site
        action = "pinned_current_site"
        log["events"].insert(0, {
            "time": now_iso,
            "event": "enter",
            "site": matched_site,
            "source": ev_type,
            "method": match_method,
        })

    log["events"] = log["events"][:20]
    _save_json(location_log_path(profile_dir), log)
    return {
        "ok": True,
        "action": action,
        "current_site": active_site,
        "matched_site": matched_site,
        "method": match_method,
    }


def build_insights_overview(
    profile_dir: pathlib.Path,
    safe_screen: bool = True,
    days_window: int = 30,
) -> dict[str, Any]:
    zone_cfg = eng.load_zone_config(profile_dir)
    st = eng.load_state(profile_dir)
    today_iso = datetime.date.today().isoformat()
    loc_log = _load_json(location_log_path(profile_dir), {"date": today_iso, "events": []})
    if loc_log.get("date") != today_iso:
        loc_log = {"date": today_iso, "events": []}
    geo_tok = get_or_create_geo_token(profile_dir)
    dash_url = str(zone_cfg.get("dashboard_url") or "http://127.0.0.1:8788").rstrip("/")

    return {
        "ok": True,
        "metrics": build_metrics_summary(profile_dir, safe_screen=safe_screen, days_window=days_window),
        "pd": {
            **load_pd_state(profile_dir),
            "recent_wins": suggest_recent_wins(profile_dir),
            "boss_summary": format_boss_checkin_summary(profile_dir),
        },
        "geofence": {
            "current_site": st.get("current_site", ""),
            "webhook_url": f"{dash_url}/api/location/geofence",
            "token_configured": bool(geo_tok),
            "token_hint": f"{geo_tok[:4]}...{geo_tok[-4:]}" if len(geo_tok) >= 12 else "configured",
            "sites": sorted((zone_cfg.get("sites") or {}).keys()),
            "events": loc_log.get("events") or [],
        },
    }
