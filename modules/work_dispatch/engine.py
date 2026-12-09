"""Work Dispatch Engine: Field-zone triage, classroom-impact scoring, site route planning,
local Ollama reply/renewal drafting, and Safe-Screen PII guardrails."""
from __future__ import annotations

import datetime
import hashlib
import json
import pathlib
import re
import urllib.parse
from typing import Any

from core import knowledge_mirror as km
from core import privacy_gate as pg
from core import provider_router as pr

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


def dispatch_dir(profile_dir: pathlib.Path) -> pathlib.Path:
    d = profile_dir / "work_dispatch"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_zone_config(profile_dir: pathlib.Path) -> dict[str, Any]:
    p = dispatch_dir(profile_dir) / "zone_config.json"
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}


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
        "tickets": [],
        "comms_tasks": [],
        "meetings": [],
        "outage_alerts": [],
        "checked_ids": [],
        "second_brain_notes": [],
        "tabs_health": {},
        "teams_thread_hashes": {},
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
    if match_site(f"{ticket.get('site', '')} {ticket.get('subject', '')}", zone_cfg) != "Unmapped / District":
        return True
    return False


def is_assigned_to_me(ticket: dict[str, Any], zone_cfg: dict[str, Any]) -> bool:
    assignee = str(ticket.get("assignee") or "").lower()
    return any(me.lower() in assignee for me in zone_cfg.get("assigned_tech_names", []))


def score_ticket_impact(ticket: dict[str, Any], zone_cfg: dict[str, Any]) -> dict[str, Any]:
    blob = f"{ticket.get('subject', '')} {ticket.get('snippet', '')} {ticket.get('status', '')}"
    reasons: list[str] = []
    tier = "P2"
    score = 50

    for label, pat in P0_RULES:
        if re.search(pat, blob, re.I):
            tier = "P0"
            score = max(score, 100)
            reasons.append(label)

    if tier != "P0":
        for label, pat in P1_RULES:
            if re.search(pat, blob, re.I):
                tier = "P1"
                score = max(score, 80)
                reasons.append(label)

    stale_days = int(ticket.get("days_waiting") or 0)
    stale_thresh = int(zone_cfg.get("stale_waiting_days") or 3)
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

    if str(ticket.get("priority") or "").lower() in {"urgent", "high"} and tier == "P2":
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


def _fallback_teams_tasks(thread: dict[str, Any], zone_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    chat_title = str(thread.get("chat_title") or "Teams Chat")
    msgs = thread.get("messages") or []
    action_re = re.compile(
        r"\b(review|kb|article|due|renew|ooo|out of office|ticket|inc-\d+|sr-\d+|remaining|still need|left to|can someone|could you|please check|follow up|cover|task|assign)\b",
        re.I,
    )
    out: list[dict[str, Any]] = []
    for idx, m in enumerate(msgs[-15:]):
        txt = str(m.get("text") or "").strip()
        reacts = m.get("reactions") or []
        links = m.get("links") or []
        if not txt:
            continue
        if action_re.search(txt) or reacts or any("freshservice" in str(l.get("href", "")).lower() for l in links):
            slug = hashlib.sha1(f"{chat_title}|{txt[:80]}".encode("utf-8", "ignore")).hexdigest()[:10]
            note = f"Reactions: {', '.join(reacts)}" if reacts else ""
            out.append({
                "id": f"teams-adhoc-{slug}",
                "source": f"teams:{chat_title[:24]}",
                "title": txt[:110],
                "snippet": f"{note} | {txt[:220]}".strip(" |"),
                "url": links[0]["href"] if links else str(thread.get("url") or ""),
                "links": links[:6],
                "site": match_site(txt, zone_cfg),
                "urgency": "P1",
            })
    return out[-6:]


def extract_teams_tasks_local(profile_dir: pathlib.Path, thread: dict[str, Any], zone_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    org_cfg = load_org_config(profile_dir)
    chat_title = str(thread.get("chat_title") or "Teams Chat")
    msgs = thread.get("messages") or []
    fb = str(thread.get("fallback_text") or "").strip()
    if not msgs and not fb:
        return []

    my_names = ", ".join(zone_cfg.get("assigned_tech_names", ["Christopher Smith", "Chris"]))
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

    transcript = "\n".join(lines) if lines else fb[:4500]
    sys_prompt = (
        "You extract ONLY open, actionable ad-hoc tasks for an IT field technician from a Microsoft Teams chat. "
        "Track teammate or coordinator requests (KB reviews, OOO handoffs, ticket checks, site stops), "
        "pay close attention to partial progress (example: 4 KB articles requested, tech did 1 so 3 remain), "
        "and treat the tech's reply or emoji reaction (thumbs up, checkmark, eyes) as an acknowledged task to track. "
        "Ignore casual chat and fully completed tasks. "
        "Return ONLY a valid JSON array (no markdown fences) of objects with keys: "
        "id (short lowercase slug), title (concise actionable task including remaining count if partial), "
        "snippet (brief context/progress), urgency (P0, P1, or P2), site (school name or empty), "
        "urls (array of relevant URLs from the chat)."
    )
    user_prompt = f"Technician names: {my_names}\nTeams Chat: {chat_title}\n\nMessages:\n{transcript}"

    extracted: list[dict[str, Any]] = []
    try:
        raw = pr.generate_local_ollama(org_cfg, sys_prompt, user_prompt)
        parsed = _extract_json_array(raw)
        for item in parsed[:8]:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            slug_base = re.sub(r"[^a-z0-9]+", "-", str(item.get("id") or title).lower()).strip("-")[:32]
            urls = [str(u) for u in (item.get("urls") or []) if isinstance(u, str) and u.startswith("http")]
            link_objs = [{"text": u.split("/")[-1][:40] or "Open link", "href": u} for u in urls[:6]]
            if not link_objs and all_links:
                # Attach matching Freshservice/KB links if mentioned
                for l in all_links:
                    if "freshservice" in l.get("href", "").lower() and l not in link_objs:
                        link_objs.append(l)
                        if len(link_objs) >= 6:
                            break
            extracted.append({
                "id": f"teams-adhoc-{slug_base or 'task'}",
                "source": f"teams:{chat_title[:24]}",
                "title": title[:130],
                "snippet": str(item.get("snippet") or "")[:300],
                "url": link_objs[0]["href"] if link_objs else str(thread.get("url") or ""),
                "links": link_objs,
                "site": item.get("site") or match_site(f"{title} {item.get('snippet', '')}", zone_cfg),
                "urgency": str(item.get("urgency") or "P1").upper(),
            })
    except Exception:
        extracted = []

    if not extracted:
        extracted = _fallback_teams_tasks(thread, zone_cfg)
    return extracted


def ingest_payload(profile_dir: pathlib.Path, payload: dict[str, Any]) -> dict[str, Any]:
    st = load_state(profile_dir)
    zone_cfg = load_zone_config(profile_dir)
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

    counts = {"tickets": 0, "comms": 0, "meetings": 0, "alerts": 0, "kb_docs": 0}

    if "tickets" in payload and isinstance(payload["tickets"], list):
        by_id = {str(t.get("id")): t for t in st.get("tickets", []) if t.get("id")}
        for raw in payload["tickets"]:
            tid = str(raw.get("id") or "").strip()
            if not tid:
                continue
            if not is_in_zone(raw, zone_cfg):
                continue
            site = raw.get("site") or match_site(f"{raw.get('subject', '')} {raw.get('snippet', '')}", zone_cfg)
            scored = score_ticket_impact(raw, zone_cfg)
            by_id[tid] = {
                "id": tid,
                "url": str(raw.get("url") or ""),
                "subject": str(raw.get("subject") or f"Ticket #{tid}"),
                "snippet": str(raw.get("snippet") or "")[:500],
                "site": site,
                "room": str(raw.get("room") or ""),
                "group": str(raw.get("group") or zone_cfg.get("zone_name", "Field Zone")),
                "assignee": str(raw.get("assignee") or "Unassigned"),
                "assigned_to_me": is_assigned_to_me(raw, zone_cfg),
                "status": str(raw.get("status") or "Open"),
                "priority": str(raw.get("priority") or "Medium"),
                "days_waiting": int(raw.get("days_waiting") or 0),
                **scored,
                "seen_at": now_iso,
            }
            counts["tickets"] += 1
        st["tickets"] = list(by_id.values())

    if "comms_tasks" in payload and isinstance(payload["comms_tasks"], list):
        by_id = {str(c.get("id")): c for c in st.get("comms_tasks", []) if c.get("id")}
        for raw in payload["comms_tasks"]:
            cid = str(raw.get("id") or "").strip()
            if not cid:
                continue
            by_id[cid] = {
                "id": cid,
                "source": str(raw.get("source") or "teams"),
                "title": str(raw.get("title") or "Follow-up task"),
                "snippet": str(raw.get("snippet") or "")[:360],
                "url": str(raw.get("url") or ""),
                "site": raw.get("site") or match_site(f"{raw.get('title', '')} {raw.get('snippet', '')}", zone_cfg),
                "urgency": str(raw.get("urgency") or "P1"),
                "seen_at": now_iso,
            }
            counts["comms"] += 1
        st["comms_tasks"] = list(by_id.values())


    if "teams_thread" in payload and isinstance(payload["teams_thread"], dict):
        th = payload["teams_thread"]
        chat_key = re.sub(r"[^a-z0-9]+", "-", str(th.get("chat_title") or "default").lower()).strip("-") or "default"
        sig_blob = json.dumps(
            {"m": th.get("messages") or [], "f": (th.get("fallback_text") or "")[-1200:]},
            sort_keys=True,
        )
        h_now = hashlib.sha256(sig_blob.encode("utf-8", "ignore")).hexdigest()[:16]
        hashes = st.setdefault("teams_thread_hashes", {})
        if hashes.get(chat_key) != h_now:
            adhoc = extract_teams_tasks_local(profile_dir, th, zone_cfg)
            by_id = {str(c.get("id")): c for c in st.get("comms_tasks", []) if c.get("id")}
            for item in adhoc:
                item["seen_at"] = now_iso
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

    st["tabs_health"][tab_id]["item_count"] = sum(counts.values())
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


def build_maps_url(site_names: list[str], zone_cfg: dict[str, Any]) -> str:
    addrs = []
    sites_cfg = zone_cfg.get("sites", {})
    for name in site_names:
        addr = sites_cfg.get(name, {}).get("address", "")
        if addr and addr not in addrs:
            addrs.append(addr)
    if not addrs:
        return ""
    if len(addrs) == 1:
        return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(addrs[0])
    dest = urllib.parse.quote(addrs[-1])
    wps = "|".join(urllib.parse.quote(a) for a in addrs[:-1])
    return f"https://www.google.com/maps/dir/?api=1&destination={dest}&waypoints={wps}&travelmode=driving"


def build_daily_plan(profile_dir: pathlib.Path, safe_screen: bool | None = None) -> dict[str, Any]:
    st = load_state(profile_dir)
    zone_cfg = load_zone_config(profile_dir)
    safe = st.get("safe_screen", True) if safe_screen is None else safe_screen
    checked = set(st.get("checked_ids", []))

    def _clean(v: str) -> str:
        return safe_scrub(v, profile_dir) if safe else v

    tickets = []
    for t in st.get("tickets", []):
        tid = str(t.get("id"))
        tickets.append({
            **t,
            "subject_display": _clean(t.get("subject", "")),
            "snippet_display": _clean(t.get("snippet", "")),
            "checked": f"ticket:{tid}" in checked,
        })

    # Group open (unchecked) & checked tickets by site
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
        gear = list(dict.fromkeys(g for x in open_tix for g in x.get("gear", [])))
        prep = list(dict.fromkeys(p for x in open_tix for p in x.get("prep", [])))
        smeta = sites_cfg.get(sname, {})
        if smeta.get("notes"):
            prep.insert(0, smeta["notes"])
        site_cards.append({
            "site": sname,
            "address": smeta.get("address", ""),
            "cluster_order": int(smeta.get("cluster_order", 99)),
            "open_count": len(open_tix),
            "total_count": len(stix_sorted),
            "p0_count": p0_cnt,
            "p1_count": p1_cnt,
            "max_impact_score": max_score,
            "gear_list": gear,
            "prep_notes": prep,
            "tickets": stix_sorted,
        })

    cur = st.get("current_site", "")
    site_cards.sort(
        key=lambda c: (
            0 if c["open_count"] > 0 else 1,
            0 if (cur and c["site"].lower() == cur.lower() and c["open_count"] > 0) else 1,
            -c["p0_count"],
            -c["max_impact_score"],
            c["cluster_order"],
            c["site"],
        )
    )

    route_sites = [c["site"] for c in site_cards if c["open_count"] > 0 and c["address"]]
    maps_url = build_maps_url(route_sites, zone_cfg)

    comms = []
    for c in st.get("comms_tasks", []):
        cid = str(c.get("id"))
        comms.append({
            **c,
            "title_display": _clean(c.get("title", "")),
            "snippet_display": _clean(c.get("snippet", "")),
            "checked": f"comms:{cid}" in checked,
        })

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

    return {
        "date": st.get("date"),
        "updated_at": st.get("updated_at") or "Not synced yet",
        "zone_name": zone_cfg.get("zone_name", "Field Zone"),
        "dashboard_url": zone_cfg.get("dashboard_url", "http://127.0.0.1:8788"),
        "current_site": cur,
        "safe_screen": safe,
        "outage_alerts": st.get("outage_alerts", []),
        "meetings": st.get("meetings", []),
        "route_order": route_sites,
        "google_maps_url": maps_url,
        "site_cards": site_cards,
        "assigned_to_me": [t for t in tickets if t.get("assigned_to_me")],
        "zone_unassigned": [t for t in tickets if not t.get("assigned_to_me")],
        "ready_to_close": [t for t in tickets if t.get("ready_to_close") and not t["checked"]],
        "comms_tasks": comms,
        "kb_radar": {
            "mirror_stats": km.mirror_stats(profile_dir),
            "renewals_due": km.list_renewals(profile_dir, days_ahead=45),
            "gap_candidates": km.detect_kb_gaps(profile_dir, tickets),
            "second_brain_notes": st.get("second_brain_notes", []),
        },
        "tabs_health": tabs_health,
    }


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
        lines.append("OUTAGE ALERT: " + "; ".join(str(a.get("title") or a) for a in plan["outage_alerts"][:3]))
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
            lines.append(f"- **{a.get('title', a)}** — {a.get('status', '')}")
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
