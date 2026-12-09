"""Phase C Engine for WorkPipeline Dispatch:
- Rolling Ticket Metrics Ledger (You vs. Zone Team vs. Peer Tier + Freshservice CSV import)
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
# 1. TICKET METRICS LEDGER (You vs. Zone Team vs. Peer Tier)
# ---------------------------------------------------------------------------

def metrics_ledger_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return _wd_dir(profile_dir) / "metrics_ledger.json"


def _norm_name(val: str) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip()).lower()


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
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")
    today_iso = datetime.date.today().isoformat()
    recorded = 0

    for raw in tickets:
        tid = str(raw.get("id") or "").strip().lstrip("#")
        if not tid:
            continue
        prev = store.get(tid) or {}
        subject = str(raw.get("subject") or prev.get("subject") or f"Ticket #{tid}")
        snippet = str(raw.get("snippet") or "")
        group = str(raw.get("group") or prev.get("group") or "").strip()
        assignee = str(raw.get("assignee") or prev.get("assignee") or "Unassigned").strip() or "Unassigned"
        site = str(raw.get("site") or prev.get("site") or eng.match_site(f"{subject} {snippet}", zone_cfg) or "Unmapped").strip()
        status = str(raw.get("status") or prev.get("status") or "Open").strip()
        priority = str(raw.get("priority") or prev.get("priority") or "Medium").strip()
        days_waiting = int(raw.get("days_waiting") or prev.get("days_waiting") or 0)
        is_resolved = bool(RESOLVED_STATUS_RE.search(status))
        created_at = str(raw.get("created_at") or prev.get("created_at") or today_iso)[:19]
        resolved_at = str(raw.get("resolved_at") or prev.get("resolved_at") or (now_iso if is_resolved else ""))[:19]

        scored = eng.score_ticket_impact(
            {"subject": subject, "snippet": snippet, "status": status, "priority": priority, "days_waiting": days_waiting},
            zone_cfg,
        )
        store[tid] = {
            "id": tid,
            "group": group,
            "assignee": assignee,
            "assigned_to_me": eng.is_assigned_to_me({"assignee": assignee}, zone_cfg),
            "in_zone": eng.is_in_zone({"group": group, "site": site, "subject": subject, "snippet": snippet, "assignee": assignee}, zone_cfg),
            "site": site,
            "status": status,
            "is_resolved": is_resolved,
            "is_waiting": bool(WAITING_STATUS_RE.search(status)),
            "priority": priority,
            "impact_tier": scored["impact_tier"],
            "deprioritized_cb": bool(scored.get("deprioritized")),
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
            "group": _pick(row, ("group", "assignment group", "team")),
            "assignee": _pick(row, ("agent", "responder", "assigned to", "assignee", "technician")) or "Unassigned",
            "site": _pick(row, ("location", "site", "school", "department", "building")),
            "status": _pick(row, ("status", "state")) or "Open",
            "priority": _pick(row, ("priority", "urgency")) or "Medium",
            "created_at": _pick(row, ("created time", "created at", "created")),
            "resolved_at": _pick(row, ("resolved time", "closed time", "resolved at", "closed at")),
        })

    if not parsed:
        return {"ok": False, "error": "No valid ticket rows found. Include columns such as Ticket ID, Agent, Group, Status, and Location."}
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

    rows = [
        r for r in all_rows
        if str(r.get("last_seen") or r.get("created_at") or "9999")[:10] >= cutoff_iso
    ]

    by_agent: dict[str, dict[str, Any]] = {}
    by_site: dict[str, dict[str, int]] = {}
    alias_map: dict[str, str] = {}
    peer_seq = 0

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
        })
        if in_zone or is_me:
            rec["in_zone"] = True
        rec["total"] += 1
        if r.get("is_resolved"):
            rec["resolved"] += 1
        else:
            rec["open"] += 1
            if r.get("is_waiting"):
                rec["waiting"] += 1
        if r.get("impact_tier") in ("P0", "P1"):
            rec["high_impact"] += 1
        if r.get("deprioritized_cb"):
            rec["cb_batch"] += 1

        if in_zone or is_me:
            sname = str(r.get("site") or "Unmapped")
            srec = by_site.setdefault(sname, {"open": 0, "resolved": 0, "high_impact": 0, "total": 0})
            srec["total"] += 1
            if r.get("is_resolved"):
                srec["resolved"] += 1
            else:
                srec["open"] += 1
            if r.get("impact_tier") in ("P0", "P1"):
                srec["high_impact"] += 1

    me_row = by_agent.get("me") or {
        "display_name": "You", "is_me": True, "in_zone": True, "scope": "me",
        "total": 0, "open": 0, "resolved": 0, "waiting": 0, "high_impact": 0, "cb_batch": 0,
    }
    named_agents = [a for k, a in by_agent.items() if k not in ("unassigned", "none", "")]
    zone_peers = [a for a in named_agents if a["in_zone"] and not a["is_me"]]
    all_peers = [a for a in named_agents if not a["is_me"]]

    def _avg(group_rows: list[dict[str, Any]], field: str) -> float:
        if not group_rows:
            return 0.0
        return round(sum(int(x.get(field) or 0) for x in group_rows) / len(group_rows), 1)

    leaderboard = sorted(
        named_agents,
        key=lambda x: (-x["resolved"], -x["total"], x["display_name"]),
    )
    site_breakdown = sorted(
        [{"site": k, **v} for k, v in by_site.items()],
        key=lambda x: (-x["open"], -x["total"], x["site"]),
    )

    return {
        "ok": True,
        "safe_screen": safe_screen,
        "days_window": days_window,
        "updated_at": ledger.get("updated_at") or "Not synced yet",
        "peer_group_label": peer_label,
        "zone_team_label": zone_label,
        "ledger_total_tickets": len(all_rows),
        "window_tickets": len(rows),
        "me": me_row,
        "zone_peer_count": len(zone_peers),
        "all_peer_count": len(all_peers),
        "zone_avg": {
            "total": _avg(zone_peers, "total"),
            "open": _avg(zone_peers, "open"),
            "resolved": _avg(zone_peers, "resolved"),
            "high_impact": _avg(zone_peers, "high_impact"),
        },
        "peer_tier_avg": {
            "total": _avg(all_peers, "total"),
            "open": _avg(all_peers, "open"),
            "resolved": _avg(all_peers, "resolved"),
            "high_impact": _avg(all_peers, "high_impact"),
        },
        "leaderboard": leaderboard[:25],
        "site_breakdown": site_breakdown[:20],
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
    # 1. Completed tickets in daily state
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
    # 2. Generated / Published KB Studio articles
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
    zone_cfg = eng.load_zone_config(profile_dir)
    local_ov = eng.load_local_override(profile_dir)

    ev_type = str(payload.get("_type") or "tasker").lower()
    event = str(payload.get("event") or "enter").lower()
    raw_site = str(payload.get("site") or payload.get("desc") or payload.get("region") or "").strip()

    matched_site = ""
    match_method = "none"
    if raw_site:
        matched_site = eng.match_site(raw_site, zone_cfg)
        if matched_site:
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
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")
    today_iso = datetime.date.today().isoformat()
    log = _load_json(location_log_path(profile_dir), {"date": today_iso, "events": []})
    if log.get("date") != today_iso:
        log = {"date": today_iso, "events": []}

    st = eng.load_state(profile_dir)
    action = "ignored_non_work_zone"
    active_site = st.get("current_site", "")

    if event in ("leave", "exit"):
        if not matched_site or matched_site.lower() == active_site.lower():
            st["current_site"] = ""
            eng.save_state(profile_dir, st)
            active_site = ""
            action = "cleared_current_site"
            log["events"].insert(0, {
                "time": now_iso,
                "event": "leave",
                "site": matched_site or "Previous Site",
                "source": ev_type,
                "method": match_method,
            })
    elif matched_site:
        st["current_site"] = matched_site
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


def build_insights_overview(profile_dir: pathlib.Path, safe_screen: bool = True) -> dict[str, Any]:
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
        "metrics": build_metrics_summary(profile_dir, safe_screen=safe_screen),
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
