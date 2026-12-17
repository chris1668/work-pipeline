"""Generic, strictly zero-PII trust-tiered feedback widget and ledger for Work Dispatch.

All text submitted through /api/feedback is scrubbed client-side and server-side
(via core.privacy_gate + deterministic regex redaction) before persistence.
Optional outbound relay uses profile local_override.json `feedback_relay_url`
fail-open with a short timeout so offline field work never stalls.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import pathlib
import re
import threading
import urllib.request
from typing import Any

from core import privacy_gate as pg
from modules.work_dispatch import engine as eng

_WRITE_LOCK = threading.Lock()

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_WIN_USER_RE = re.compile(r"C:\\Users\\[^\s\\]+", re.IGNORECASE)
_REDACT_PLACEHOLDER_RE = re.compile(r"<[A-Z0-9_]+>|\[REDACTED[^\]]*\]")

_TRUSTED_CATEGORIES = frozenset({"ui_copy", "copy", "layout", "workflow", "clarity"})
_TRUSTED_CIRCLES = frozenset({"significant_other", "family", "manager", "teammate_tester", "trusted_circle"})
_QUARANTINED_CIRCLES = frozenset({"friends", "client", "public_turnstile", "casual_or_client"})


def _now_iso() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def scrub_text_zero_pii(raw_text: str, profile_dir: pathlib.Path | None = None) -> dict[str, Any]:
    """Scrub emails, phones, IPv4s, SSNs, profile paths, and privacy_gate entities."""
    txt = str(raw_text or "")
    redactions = 0

    def _sub(pat: re.Pattern[str], label: str, s: str) -> str:
        nonlocal redactions
        out, n = pat.subn(lambda _: label, s)
        redactions += n
        return out

    txt = str(raw_text or "")
    txt = _sub(_EMAIL_RE, "<EMAIL_REDACTED>", txt)
    txt = _sub(_PHONE_RE, "<PHONE_REDACTED>", txt)
    txt = _sub(_IPV4_RE, "<IP_REDACTED>", txt)
    txt = _sub(_SSN_RE, "<SSN_REDACTED>", txt)
    txt = _sub(_WIN_USER_RE, r"C:\Users\<USER>", txt)

    if profile_dir is not None:
        try:
            rep = pg.scan_and_sanitize(txt, profile_dir, audience="external")
            if rep.redactions_count > 0:
                txt = rep.sanitized_text
                redactions += int(rep.redactions_count)
        except Exception:
            pass

    return {"clean_text": " ".join(txt.split()) if "\n" not in txt else txt.strip(), "redactions_count": redactions}


def _semantic_tokens(clean_text: str) -> list[str]:
    stripped = _REDACT_PLACEHOLDER_RE.sub(" ", str(clean_text or "").lower())
    stop = {"this", "that", "with", "from", "have", "please", "need", "needs", "when", "they", "their", "about"}
    toks = sorted({t for t in re.findall(r"[a-z0-9]{3,}", stripped) if t not in stop})
    return toks[:14]


def _jaccard(a: list[str], b: list[str]) -> tuple[int, float]:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0, 0.0
    inter = len(sa & sb)
    union = len(sa | sb)
    return inter, (inter / union) if union else 0.0


def _score_feedback(clean_text: str, category: str) -> dict[str, Any]:
    toks = _semantic_tokens(clean_text)
    cat = str(category or "workflow").strip().lower()
    if cat not in ("bug", "ui_copy", "workflow", "sis_companion", "idea", "cartridge_request"):
        cat = "workflow"
    score = 52 + min(24, len(toks) * 4)
    if len(clean_text) >= 24:
        score += 10
    if cat in ("bug", "sis_companion"):
        score += 8
    score = max(10, min(99, score))
    fp_basis = f"{cat}|{' '.join(toks[:10]) or hashlib.sha256(clean_text.lower().encode('utf-8')).hexdigest()[:12]}"
    dedupe_fp = hashlib.sha256(fp_basis.encode("utf-8")).hexdigest()[:16]
    return {
        "category": cat,
        "signal_score": score,
        "semantic_tokens": toks,
        "dedupe_fp": dedupe_fp,
        "green_lane_eligible": cat in _TRUSTED_CATEGORIES,
    }


def _ledger_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return eng.dispatch_dir(profile_dir) / "feedback_inbox.json"


def _load_ledger(path: pathlib.Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "updated_at": "", "items": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    except Exception:
        pass
    return {"schema_version": 1, "updated_at": "", "items": []}


def _save_ledger(path: pathlib.Path, ledger: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def resolve_dispatch_trust_tier(
    profile_dir: pathlib.Path,
    *,
    auth_email: str = "",
    claimed_circle: str = "",
    is_loopback: bool = False,
) -> tuple[str, str]:
    """Fail-closed trust tier resolution for Work Dispatch feedback."""
    roster_p = profile_dir / "feedback_roster.json"
    matched_tier = ""
    matched_circle = ""
    email_low = str(auth_email or "").strip().lower()
    if email_low and roster_p.exists():
        try:
            roster = json.loads(roster_p.read_text(encoding="utf-8-sig", errors="replace"))
            circles = (roster.get("circles") or {}) if isinstance(roster, dict) else {}
            for cname, members in circles.items():
                if not isinstance(members, list):
                    continue
                for m in members:
                    if not isinstance(m, dict):
                        continue
                    emails = {str(m.get("email") or "").strip().lower()} | {
                        str(x).strip().lower() for x in (m.get("aliases") or [])
                    }
                    if email_low in emails:
                        matched_circle = str(cname)
                        if cname == "owner_admin":
                            matched_tier = "owner_admin"
                        elif cname in _TRUSTED_CIRCLES:
                            matched_tier = "trusted_circle"
                        else:
                            matched_tier = "casual_or_client"
                        break
                if matched_tier:
                    break
        except Exception:
            pass

    if not matched_tier:
        if is_loopback:
            matched_tier = "owner_admin"
            matched_circle = "owner_admin"
        else:
            matched_tier = "casual_or_client"
            matched_circle = "client"

    # Down-scope only: a caller can test a lower circle, never escalate above resolved auth
    claim = str(claimed_circle or "").strip().lower()
    if claim in _QUARANTINED_CIRCLES:
        return "casual_or_client", claim
    if claim in _TRUSTED_CIRCLES and matched_tier in ("owner_admin", "trusted_circle"):
        return "trusted_circle", claim
    return matched_tier, matched_circle


def _maybe_relay_scrubbed_feedback(profile_dir: pathlib.Path, entry: dict[str, Any]) -> bool:
    try:
        ov = eng.load_local_override(profile_dir)
        relay_url = str((ov or {}).get("feedback_relay_url") or "").strip()
        if not relay_url.startswith(("http://", "https://")):
            return False
        payload = json.dumps(
            {
                "surface": "dispatch",
                "category": entry.get("category", "workflow"),
                "title": entry.get("title", ""),
                "text": entry.get("clean_text", ""),
                "claimed_circle": entry.get("roster_circle", ""),
                "target_pack": "pack-sis-relief" if entry.get("category") == "sis_companion" else "pack-itsm-concierge",
            },
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(
            relay_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return 200 <= int(getattr(resp, "status", 0)) < 300
    except Exception:
        return False


def record_dispatch_feedback(
    profile_dir: pathlib.Path,
    payload: dict[str, Any],
    *,
    auth_email: str = "",
    is_loopback: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Scrub, tier-resolve, deduplicate, and record Work Dispatch feedback without raw PII."""
    if not isinstance(payload, dict):
        return 400, {"ok": False, "error": "Payload must be a JSON object."}
    raw_text = str(payload.get("text") or payload.get("note") or "").strip()
    raw_title = str(payload.get("title") or "").strip()
    category = str(payload.get("category") or "workflow").strip().lower()
    claimed_circle = str(payload.get("claimed_circle") or "").strip()

    if len(raw_text) < 6:
        return 400, {"ok": False, "error": "Feedback text must be at least 6 characters."}

    sc_text = scrub_text_zero_pii(raw_text[:1500], profile_dir)
    sc_title = scrub_text_zero_pii(raw_title[:140], profile_dir)
    clean_text = sc_text["clean_text"]
    clean_title = sc_title["clean_text"] or (clean_text[:72] + ("..." if len(clean_text) > 72 else ""))
    total_redactions = sc_text["redactions_count"] + sc_title["redactions_count"]
    if len(clean_text) < 4:
        return 400, {"ok": False, "error": "Feedback contained no actionable non-PII text after scrubbing."}

    tier, circle = resolve_dispatch_trust_tier(
        profile_dir,
        auth_email=auth_email,
        claimed_circle=claimed_circle,
        is_loopback=is_loopback,
    )
    cls = _score_feedback(clean_text, category)
    if tier == "owner_admin":
        gov_state = "AUTO_ACCEPTED_OWNER"
    elif tier == "trusted_circle":
        gov_state = "STAGED_GREEN_SANDBOX" if cls["green_lane_eligible"] else "TRIAGED_AWAITING_OWNER"
    else:
        gov_state = "QUARANTINED_INBOX"

    now_str = _now_iso()
    lp = _ledger_path(profile_dir)
    with _WRITE_LOCK:
        ledger = _load_ledger(lp)
        items: list[dict[str, Any]] = [it for it in (ledger.get("items") or []) if isinstance(it, dict)]

        if tier == "casual_or_client":
            dup = None
            for it in items:
                if it.get("trust_tier") != "casual_or_client" or it.get("governance_state") != "QUARANTINED_INBOX":
                    continue
                if it.get("dedupe_fp") == cls["dedupe_fp"]:
                    dup = it
                    break
                inter_n, jac = _jaccard(cls["semantic_tokens"], list(it.get("semantic_tokens") or []))
                if inter_n >= 4 or jac >= 0.50:
                    dup = it
                    break
            if dup is not None:
                dup["occurrence_count"] = int(dup.get("occurrence_count") or 1) + 1
                dup["signal_score"] = max(int(dup.get("signal_score") or 50), cls["signal_score"])
                dup["redactions_count"] = int(dup.get("redactions_count") or 0) + total_redactions
                dup["updated_at"] = now_str
                ledger["updated_at"] = now_str
                _save_ledger(lp, ledger)
                return 200, {
                    "ok": True,
                    "deduplicated": True,
                    "feedback_id": dup["id"],
                    "trust_tier": tier,
                    "roster_circle": circle,
                    "governance_state": dup["governance_state"],
                    "occurrence_count": dup["occurrence_count"],
                    "redactions_count": total_redactions,
                    "item": dup,
                }

        seq = len(items) + 1
        fb_id = f"WDFB-{_dt.datetime.now().strftime('%Y%m%d')}-{seq:03d}"
        entry = {
            "id": fb_id,
            "created_at": now_str,
            "updated_at": now_str,
            "surface": "dispatch",
            "trust_tier": tier,
            "roster_circle": circle,
            "governance_state": gov_state,
            "category": cls["category"],
            "signal_score": cls["signal_score"],
            "dedupe_fp": cls["dedupe_fp"],
            "semantic_tokens": cls["semantic_tokens"],
            "title": clean_title,
            "clean_text": clean_text,
            "redactions_count": total_redactions,
            "occurrence_count": 1,
        }
        items.insert(0, entry)
        ledger["items"] = items[:200]
        ledger["updated_at"] = now_str
        _save_ledger(lp, ledger)

    relayed = _maybe_relay_scrubbed_feedback(profile_dir, entry)
    return 200, {
        "ok": True,
        "deduplicated": False,
        "feedback_id": fb_id,
        "trust_tier": tier,
        "roster_circle": circle,
        "governance_state": gov_state,
        "occurrence_count": 1,
        "redactions_count": total_redactions,
        "relayed": relayed,
        "item": entry,
    }


def get_feedback_summary(profile_dir: pathlib.Path, limit: int = 20) -> dict[str, Any]:
    lp = _ledger_path(profile_dir)
    ledger = _load_ledger(lp)
    items = [it for it in (ledger.get("items") or []) if isinstance(it, dict)]
    return {
        "ok": True,
        "surface": "dispatch",
        "counts": {
            "total": len(items),
            "owner_admin": sum(1 for it in items if it.get("trust_tier") == "owner_admin"),
            "trusted_circle": sum(1 for it in items if it.get("trust_tier") == "trusted_circle"),
            "quarantined_inbox": sum(1 for it in items if it.get("governance_state") == "QUARANTINED_INBOX"),
            "redactions_total": sum(int(it.get("redactions_count") or 0) for it in items),
        },
        "items": items[:limit],
    }


_WIDGET_HTML = r"""
<style id="wp-feedback-style">
#wp-feedback-fab{position:fixed;right:18px;bottom:18px;z-index:995;background:#1d4ed8;color:#fff;border:1px solid #60a5fa;border-radius:999px;padding:9px 15px;font:600 13px/1.2 "Segoe UI",system-ui,sans-serif;cursor:pointer;box-shadow:0 8px 24px rgba(2,6,23,.45);}
#wp-feedback-fab:hover{background:#2563eb;}
#wp-feedback-drawer{position:fixed;right:18px;bottom:64px;z-index:996;width:min(400px,calc(100vw - 24px));background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:12px;padding:14px;box-shadow:0 16px 38px rgba(2,6,23,.65);display:none;font:400 13px/1.4 "Segoe UI",system-ui,sans-serif;}
#wp-feedback-drawer.open{display:block;}
#wp-feedback-drawer input,#wp-feedback-drawer select,#wp-feedback-drawer textarea{width:100%;box-sizing:border-box;background:#020617;color:#f8fafc;border:1px solid #334155;border-radius:7px;padding:7px 9px;font-size:13px;margin-top:6px;}
#wp-feedback-drawer .wp-fb-row{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;}
#wp-feedback-drawer .wp-fb-pill{font-size:11px;padding:2px 8px;border-radius:999px;background:#064e3b;color:#a7f3d0;border:1px solid #10b981;}
#wp-feedback-drawer .wp-fb-btn{margin-top:9px;padding:7px 13px;border-radius:7px;border:1px solid #475569;background:#1e293b;color:#f8fafc;cursor:pointer;font-weight:600;}
#wp-feedback-drawer .wp-fb-btn:hover{border-color:#60a5fa;background:#1d4ed8;}
</style>
<button type="button" id="wp-feedback-fab" onclick="wpToggleFeedbackDrawer()" aria-expanded="false">💬 Feedback</button>
<section id="wp-feedback-drawer" aria-label="Zero-PII Work Dispatch Feedback">
  <div class="wp-fb-row">
    <strong>🛡️ Zero-PII Field Feedback</strong>
    <span class="wp-fb-pill" id="wp-fb-scrub-status">Client PII Scrubber Ready</span>
  </div>
  <div style="font-size:11.5px;color:#94a3b8;margin-top:4px">
    Owner actions auto-triage; colleague tweaks stage to Green-Lane preview; client/guest notes quarantine safely.
  </div>
  <select id="wp-fb-category">
    <option value="workflow">Workflow / Route Friction</option>
    <option value="sis_companion">SIS-Companion / Bell &amp; Device Assignment</option>
    <option value="ui_copy">UI / Copy Polish (Green-Lane Safe)</option>
    <option value="bug">Bug / Dispatch Regression</option>
  </select>
  <input type="text" id="wp-fb-title" placeholder="Short summary..." oninput="wpUpdateFeedbackScrubPreview()">
  <textarea id="wp-fb-text" rows="3" placeholder="What should be smoother on route or dispatch? (Emails, phones, IPs scrubbed before send)" oninput="wpUpdateFeedbackScrubPreview()"></textarea>
  <div class="wp-fb-row" style="margin-top:6px">
    <button type="button" class="wp-fb-btn" onclick="wpSubmitFeedback()">Send Scrubbed Feedback</button>
    <button type="button" class="wp-fb-btn" onclick="wpToggleFeedbackDrawer(false)">Close</button>
  </div>
  <div id="wp-fb-result" style="font-size:12px;margin-top:7px;color:#93c5fd"></div>
</section>
<script id="wp-feedback-script">
function wpScrubPii(raw) {
  let s = String(raw || '');
  let count = 0;
  const sub = (re, tok) => { s = s.replace(re, () => { count += 1; return tok; }); };
  sub(/\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g, '<EMAIL_REDACTED>');
  sub(/(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b/g, '<PHONE_REDACTED>');
  sub(/\b(?:\d{1,3}\.){3}\d{1,3}\b/g, '<IP_REDACTED>');
  sub(/\b\d{3}-\d{2}-\d{4}\b/g, '<SSN_REDACTED>');
  sub(/C:\\Users\\[^\s\\]+/gi, 'C:\\Users\\<USER>');
  return { clean: s, count };
}
function wpUpdateFeedbackScrubPreview() {
  const t = wpScrubPii((document.getElementById('wp-fb-title') || {}).value || '');
  const b = wpScrubPii((document.getElementById('wp-fb-text') || {}).value || '');
  const el = document.getElementById('wp-fb-scrub-status');
  if (!el) return;
  const tot = t.count + b.count;
  el.textContent = tot > 0 ? (`Pre-scrubbed ${tot} PII item` + (tot === 1 ? '' : 's')) : 'Client PII Scrubber Ready';
}
function wpToggleFeedbackDrawer(forceOpen) {
  const dr = document.getElementById('wp-feedback-drawer');
  const fab = document.getElementById('wp-feedback-fab');
  if (!dr) return;
  const open = (typeof forceOpen === 'boolean') ? forceOpen : !dr.classList.contains('open');
  dr.classList.toggle('open', open);
  if (fab) fab.setAttribute('aria-expanded', open ? 'true' : 'false');
}
async function wpSubmitFeedback() {
  const cat = (document.getElementById('wp-fb-category') || {}).value || 'workflow';
  const titleRes = wpScrubPii(((document.getElementById('wp-fb-title') || {}).value || '').trim());
  const textRes = wpScrubPii(((document.getElementById('wp-fb-text') || {}).value || '').trim());
  const out = document.getElementById('wp-fb-result');
  if (textRes.clean.length < 6) {
    if (out) out.textContent = 'Please write at least 6 characters.';
    return;
  }
  try {
    const resp = await fetch('/api/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ category: cat, title: titleRes.clean, text: textRes.clean }),
    });
    const obj = await resp.json();
    if (!resp.ok || !obj.ok) {
      if (out) out.textContent = obj.error || 'Submission rejected.';
      return;
    }
    const tEl = document.getElementById('wp-fb-title');
    const bEl = document.getElementById('wp-fb-text');
    if (tEl) tEl.value = '';
    if (bEl) bEl.value = '';
    wpUpdateFeedbackScrubPreview();
    if (out) out.textContent = `Logged ${obj.feedback_id} (${obj.trust_tier} -> ${obj.governance_state})`;
  } catch (err) {
    if (out) out.textContent = 'Feedback error: ' + err;
  }
}
</script>
"""


def inject_feedback_widget(html_doc: str) -> str:
    """Inject zero-PII collapsible feedback widget before </body>."""
    if not html_doc or "wp-feedback-drawer" in html_doc:
        return html_doc
    if "</body>" in html_doc:
        return html_doc.replace("</body>", _WIDGET_HTML + "\n</body>", 1)
    return html_doc + _WIDGET_HTML
