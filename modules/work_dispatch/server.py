"""Loopback-only (127.0.0.1:8788) Work Dispatch Web Dashboard & Chrome Extension Receiver."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import urllib.parse
import pathlib
import re
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from core import knowledge_mirror as km
from modules.work_dispatch import engine as eng
from modules.work_kb import studio as kbs
from modules.work_kb import studio_ui as kbu
from modules.work_dispatch import phase_c as pc
from modules.work_dispatch import phase_c_ui as pcu
from modules.work_dispatch import phase_d as pd
from modules.work_dispatch import phase_d_ui as pdu
from modules.work_dispatch import commitments as cmt
from modules.work_dispatch import field_context as fc
from modules.work_dispatch import feedback_widget as fbw

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8788

FAVICON_SVG = kbu.FIELD_COPILOT_SVG
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CODE_SHA_FILES = (
    _REPO_ROOT / "modules" / "work_dispatch" / "server.py",
    _REPO_ROOT / "modules" / "work_dispatch" / "phase_d_ui.py",
    _REPO_ROOT / "modules" / "work_dispatch" / "phase_d.py",
    _REPO_ROOT / "modules" / "work_dispatch" / "engine.py",
    _REPO_ROOT / "modules" / "work_dispatch" / "commitments.py",
    _REPO_ROOT / "modules" / "work_dispatch" / "phase_c_ui.py",
    _REPO_ROOT / "modules" / "work_dispatch" / "feedback_widget.py",
    _REPO_ROOT / "modules" / "work_kb" / "studio_ui.py",
)


def _compute_dispatch_code_sha() -> str:
    h = hashlib.sha256()
    for p in _CODE_SHA_FILES:
        try:
            h.update(p.name.encode("utf-8"))
            h.update(p.read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:12]


_LIVE_CODE_SHA = _compute_dispatch_code_sha()

_PWA_DIR = pathlib.Path(__file__).resolve().parent / "pwa"
_PWA_STATIC = {
    "/pwa/manifest.json": ("manifest.json", "application/manifest+json; charset=utf-8"),
    "/manifest.json": ("manifest.json", "application/manifest+json; charset=utf-8"),
    "/pwa/icon-192.png": ("icon-192.png", "image/png"),
    "/pwa/icon-512.png": ("icon-512.png", "image/png"),
    "/pwa/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
}

# Minimal network-first service worker: never serves stale API/HTML when online;
# falls back to cache only if the network fails. Non-GET and /api/ are untouched.
SW_JS = """// Dispatch minimal network-first service worker
const CACHE = 'dispatch-shell-v1';
self.addEventListener('install', (e) => { self.skipWaiting(); });
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;
  e.respondWith(
    fetch(req).then((res) => {
      if (res && res.ok && (req.mode === 'navigate' || url.pathname.startsWith('/pwa/'))) {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
      }
      return res;
    }).catch(() => caches.match(req).then((hit) => hit || Response.error()))
  );
});
"""

_PWA_HEAD_TAGS = (
    '<link rel="manifest" href="/pwa/manifest.json" crossorigin="use-credentials">\n'
    '<meta name="theme-color" content="#0f172a">\n'
    '<link rel="apple-touch-icon" href="/pwa/apple-touch-icon.png">\n'
    "<script>if('serviceWorker' in navigator){window.addEventListener('load',function(){"
    "navigator.serviceWorker.register('/sw.js', {scope: '/'}).catch(function(){});});}</script>\n"
)


def inject_pwa_head(html: str) -> str:
    """Swap legacy manifest/theme-color tags for the PWA set and register the service worker."""
    html = re.sub(r'<link rel="manifest"[^>]*>\s*', "", html)
    html = re.sub(r'<meta name="theme-color"[^>]*>\s*', "", html)
    if "</head>" in html:
        return html.replace("</head>", _PWA_HEAD_TAGS + "</head>", 1)
    return html


MANIFEST_JSON = json.dumps(
    {
        "name": "Field Copilot — Work Dispatch",
        "short_name": "Field Copilot",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#0a1224",
        "theme_color": "#0a1224",
        "description": "Moment-actionable mobile field dispatch, route advisor & service outage radar.",
        "icons": [
            {
                "src": "/favicon.svg",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any maskable",
            }
        ],
    },
    indent=2,
)


def get_or_create_token(profile_dir: pathlib.Path) -> str:
    tok_file = eng.dispatch_dir(profile_dir) / ".dispatch_token"
    if tok_file.exists():
        t = tok_file.read_text(encoding="utf-8").strip()
        if len(t) >= 16:
            return t
    t = secrets.token_urlsafe(24)
    tok_file.write_text(t, encoding="utf-8")
    return t


_DASHBOARD_HTML_TMPL = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0a1224">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Field Copilot">
<title>Field Copilot — Work Dispatch</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" type="image/svg+xml" href="__FAVICON_URI__">
<link rel="alternate icon" type="image/svg+xml" href="/favicon.svg">
<style>
:root{--bg:#0a1224;--panel:#121e36;--card:#182746;--border:#243554;--text:#f8fafc;--muted:#94a3b8;--accent:#38bdf8;--accent-2:#2dd4bf;--ok:#3fb950;--warn:#f59e0b;--bad:#f85149}
*{box-sizing:border-box}
html{max-width:100%;overflow-x:clip;-webkit-text-size-adjust:100%;text-size-adjust:100%}
body{max-width:100%;overflow-x:clip;margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;line-height:1.45}
img,video,canvas,iframe,svg{max-width:100%}
header{padding:11px 16px;background:linear-gradient(135deg,#0f1a33 0%,#162647 100%);border-bottom:1px solid var(--border);display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between}
html[data-wp-theme="daylight"] header{background:linear-gradient(135deg,#e0f2fe 0%,#f8fafc 100%);border-bottom-color:#cbd5e1}
.fc-brand-lockup{display:flex;align-items:center;gap:10px;min-width:0}
.fc-emblem{width:34px;height:34px;flex-shrink:0;display:inline-flex;align-items:center;justify-content:center}
.fc-emblem svg{width:34px;height:34px;display:block}
h1{margin:0;font-size:1.08rem;letter-spacing:.1px;display:flex;flex-wrap:wrap;align-items:center;gap:6px}
.fc-zone-pill{font-size:0.78rem;font-weight:700;padding:2px 8px;border-radius:999px;background:rgba(56,189,248,.14);color:#7dd3fc;border:1px solid rgba(56,189,248,.38)}
html[data-wp-theme="daylight"] .fc-zone-pill{color:#0369a1;background:rgba(2,132,199,.1)}
.muted{color:var(--muted);font-size:0.84rem;overflow-wrap:anywhere}
.badge{display:inline-block;padding:2px 8px;border-radius:12px;font-size:0.74rem;font-weight:700;max-width:100%;overflow-wrap:anywhere}
.P0,.bad{background:rgba(248,81,73,.2);color:#ff7b72;border:1px solid var(--bad)}
.P1,.warn{background:rgba(245,158,11,.2);color:#fbbf24;border:1px solid var(--warn)}
.P2{background:rgba(56,189,248,.16);color:#7dd3fc;border:1px solid var(--accent)}
.P3,.ok{background:rgba(63,185,80,.18);color:#56d364;border:1px solid var(--ok)}
.banner{background:rgba(248,81,73,.14);border:1px solid var(--bad);color:#fecaca;padding:10px 14px;margin:10px 16px 0;border-radius:10px;font-weight:500;overflow-wrap:anywhere}
.pd-outage-wrap{display:flex;flex-direction:column;gap:8px;max-width:1180px;margin:10px auto 0;width:calc(100% - 32px)}
.pd-outage-wrap.all-ack{background:rgba(63,185,80,.08);border-color:rgba(63,185,80,.35);color:var(--text)}
html[data-wp-theme="daylight"] .pd-outage-wrap.all-ack{background:#f0fdf4;border-color:#86efac;color:#14532d}
.pd-outage-subcard{background:rgba(10,18,36,.72);border:1px solid rgba(248,81,73,.42);border-radius:9px;padding:10px 12px}
.pd-outage-subcard.degraded{border-color:rgba(245,158,11,.55)}
.pd-outage-subcard.maintenance{border-color:rgba(56,189,248,.5)}
.pd-outage-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:8px;margin-top:8px;font-size:0.83rem}
.pd-outage-cell{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.08);border-radius:7px;padding:7px 9px}
html[data-wp-theme="daylight"] .pd-outage-cell{background:#f8fafc;border-color:#e2e8f0}
.pd-outage-label{font-size:0.71rem;text-transform:uppercase;letter-spacing:.05em;font-weight:700;color:var(--muted);margin-bottom:2px}
nav.tabs{display:flex;flex-wrap:wrap;gap:6px;padding:10px 16px 0;max-width:1180px;margin:0 auto;width:100%}
.tab-btn{background:var(--panel);color:var(--muted);border:1px solid var(--border);padding:7px 13px;border-radius:8px;cursor:pointer;font-weight:600;font-size:0.84rem}
.tab-btn:hover{border-color:var(--accent);color:var(--text)}
.tab-btn.active{background:var(--accent);color:#081020;border-color:var(--accent)}
main{padding:12px 16px 40px;max-width:1180px;margin:0 auto;width:100%}
.pane{display:none}.pane.active{display:block}
.card{background:var(--panel);border:1px solid var(--border);border-radius:11px;padding:13px;margin-bottom:12px;min-width:0}
.site-card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:13px;margin-bottom:12px;min-width:0}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;min-width:0}
.row>*,.ticket-row>*{min-width:0}
.btn{background:#182746;color:var(--text);border:1px solid var(--border);padding:6px 11px;border-radius:7px;cursor:pointer;font-size:0.83rem;text-decoration:none;font-weight:600}
.btn:hover{border-color:var(--accent)}
.btn.primary{background:var(--accent);color:#081020;border-color:var(--accent);font-weight:700}
.btn.danger{border-color:var(--bad);color:#ff7b72}
.ticket-row{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-top:1px solid rgba(255,255,255,.08);overflow-wrap:anywhere}
.ticket-row.done{opacity:.5;text-decoration:line-through}
.ticket-row input[type=checkbox]{width:18px;height:18px;margin-top:3px;cursor:pointer;flex-shrink:0}
a{color:var(--accent);overflow-wrap:anywhere}
code{overflow-wrap:anywhere}
input[type=text],textarea{width:100%;max-width:100%;background:#080e1d;color:var(--text);border:1px solid var(--border);border-radius:7px;padding:8px;font-family:inherit}
pre.box{background:#080e1d;border:1px solid var(--border);border-radius:8px;padding:12px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:0.86rem;overflow:auto;max-width:100%}
.pill-list{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.pill{background:#182746;border:1px solid var(--border);padding:3px 9px;border-radius:14px;font-size:0.79rem;max-width:100%;overflow-wrap:anywhere}
@media(max-width:680px){
  nav.tabs{padding:8px 10px 0}
  .tab-btn{min-height:36px;padding:6px 10px;font-size:0.81rem}
  .pd-outage-wrap{width:calc(100% - 20px)}
  input[type=text],input[type=search],input[type=date],select,textarea{font-size:16px!important;max-width:100%}
}
</style>
</head>
<body>
<div id="pd-season-backdrop" class="pd-season-backdrop" aria-hidden="true"></div>
<header>
  <div class="fc-brand-lockup">
    <span class="fc-emblem" aria-hidden="true">__FIELD_SVG__</span>
    <div>
      <h1><span>Field Copilot</span> <span class="fc-zone-pill" id="zone-name">Field Zone</span> <span class="badge P2" id="header-movement-pill" style="display:none"></span></h1>
      <div class="muted" id="meta-line">Loading...</div>
    </div>
  </div>
  <div class="row">
    <button class="btn" id="season-btn" onclick="if(typeof pdCycleSeason==='function')pdCycleSeason()" title="Dynamic seasonal overlay (cycles Auto / Winter / Spring / Summer / Autumn / Off)">❄️ Season: Auto</button>
    <button class="btn" id="safe-btn" onclick="toggleSafe()">Safe Screen: ON</button>
    <button class="btn" id="summer-btn" onclick="toggleSummerMode()">Summer Mode: OFF</button>
    <a class="btn primary" id="maps-link" href="#" target="_blank" style="display:none">🗺️ Route Maps</a>
    <button class="btn" onclick="loadState()">↻ Refresh</button>
  </div>
</header>

<div id="outage-banner" class="banner pd-outage-wrap" style="display:none"></div>

<nav class="tabs">
  <button class="tab-btn active" onclick="openTab('route',this)">1. Moment &amp; Route Copilot</button>
  <button class="tab-btn" onclick="openTab('queue',this)">2. Action Queue &amp; AI Drafts</button>
  <button class="tab-btn" onclick="openTab('kb',this)">3. KB Mirror &amp; 2nd Brain</button>
  <button class="tab-btn" onclick="openTab('tabs',this)">4. Tab Sync &amp; Controls</button>
</nav>

<main>
  <section id="pane-route" class="pane active">
    <div class="card" id="morning-brief-card" style="border-left:3px solid #38bdf8"><div><strong>6:00 AM Start-of-Day Brief:</strong> <span id="morning-brief-summary" class="muted">Loading...</span></div><div id="phase-a-pills" class="pill-list" style="margin-top:6px"></div></div>
    <div class="card" id="meetings-card"><strong>Today's Meetings:</strong> <span id="meetings-list" class="muted">None synced</span></div>
    <div class="card" id="route-adhoc-card" style="display:none"><strong>Open Team / Coordinator Tasks (Teams &amp; Outlook):</strong><div id="route-adhoc-list"></div></div>
    <div id="site-cards"></div>
  </section>

  <section id="pane-queue" class="pane">
    <div class="card">
      <div class="row"><h3>Teams / Outlook Follow-Up Tasks</h3></div>
      <div id="comms-list" class="muted">None synced yet.</div>
    </div>
    <div class="card">
      <h3>Ready to Close / Stale Waiting</h3>
      <div id="closeable-list" class="muted">None flagged.</div>
    </div>
    <div class="card">
      <h3>Local Ollama Reply Drafter (Audience-Firewalled)</h3>
      <div class="muted" style="margin-bottom:6px">Drafts stay 100% local on Ollama (qwen3.5:9b) and separate Staff-Safe links from Tech-Eyes-Only notes.</div>
      <input type="text" id="draft-target" placeholder="Ticket # or paste quick issue summary..." style="margin-bottom:6px">
      <input type="text" id="draft-note" placeholder="Optional direction (e.g., ask for prep period, confirm fix to close)..." style="margin-bottom:8px">
      <div class="row">
        <button class="btn primary" onclick="runDraft()">Draft Reply Locally</button>
        <button class="btn" onclick="copyDraft()">Copy Staff Draft</button>
      </div>
      <div id="draft-warn" class="muted" style="margin-top:8px"></div>
      <h4>Staff-Safe Draft</h4>
      <pre class="box" id="draft-out">Click "Draft Reply Locally" or any ticket's Draft button.</pre>
      <h4>Tech Eyes Only (Internal KB &amp; 2nd Brain Matches)</h4>
      <pre class="box" id="tech-refs">Matches appear here and are NEVER pasted into staff replies.</pre>
    </div>
  </section>

  <section id="pane-kb" class="pane">
    <div class="card">
      <div class="row">
        <h3>Local KB Mirror Search (Internal + External + 2nd Brain + Software + Catalog)</h3>
        <span id="kb-stats" class="muted"></span>
      </div>
      <div class="row" style="margin:8px 0">
        <input type="text" id="kb-q" placeholder="Search Jamf, Miracast, PaperCut, approved apps, catalog..." style="flex:1" onkeydown="if(event.key==='Enter')searchKb()">
        <button class="btn primary" onclick="searchKb()">Search</button>
      </div>
      <div id="kb-results" class="muted">Enter a search term above.</div>
    </div>
    <div class="card">
      <h3>KB Articles Due for Renewal</h3>
      <div id="renewals-list" class="muted">None due.</div>
      <pre class="box" id="renewal-brief" style="display:none;margin-top:10px"></pre>
    </div>
    <div class="card">
      <h3>KB Gap Candidates (Matched to Org Templates)</h3>
      <div id="gaps-list" class="muted">No gaps detected yet.</div>
    </div>
  </section>

  <section id="pane-tabs" class="pane">
    <div class="card">
      <div class="row">
        <h3>7 Pinned Chrome Work Profile Tabs</h3>
        <div class="row">
          <button class="btn" onclick="exportDrive()">Export Scrubbed Drive Plan</button>
          <button class="btn danger" onclick="clearCache()">Clear Daily Cache</button>
        </div>
      </div>
      <div id="tabs-health"></div>
      <div id="ctrl-msg" class="muted" style="margin-top:8px"></div>
    </div>
  </section>
</main>

<script>
let STATE = null;
let SAFE = true;

function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function openTab(id, btn){
  document.querySelectorAll('.pane').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.getElementById('pane-'+id).classList.add('active');
  btn.classList.add('active');
}
async function api(url, body){
  const opt = body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {};
  const r = await fetch(url, opt);
  return await r.json();
}
function toggleSafe(){
  SAFE = !SAFE;
  document.getElementById('safe-btn').textContent = 'Safe Screen: ' + (SAFE ? 'ON' : 'OFF');
  loadState();
}
async function toggleItem(id, checked){
  await api('/api/toggle', {item_id:id, done:checked});
  await loadState();
}
function jumpDraft(tid){
  document.getElementById('draft-target').value = tid;
  openTab('queue', document.querySelectorAll('.tab-btn')[1]);
  runDraft();
}
async function runDraft(){
  const target = document.getElementById('draft-target').value.trim();
  if(!target) return;
  document.getElementById('draft-out').textContent = 'Drafting locally via Ollama...';
  const res = await api('/api/draft', {target, instruction:document.getElementById('draft-note').value.trim()});
  document.getElementById('draft-out').textContent = res.draft || '(empty)';
  document.getElementById('draft-warn').textContent = (res.privacy_warnings||[]).length ? 'Guardrail Notice: ' + res.privacy_warnings.join(' | ') : 'Audience Firewall: Clean (staff-safe)';
  document.getElementById('tech-refs').textContent = (res.tech_eyes_only_refs||[]).map(r=>`[${r.source_type}] ${r.title}\n${r.url||''}\n${r.summary}`).join('\n\n') || 'No internal/2nd-brain matches yet.';
}
function copyDraft(){
  navigator.clipboard.writeText(document.getElementById('draft-out').textContent || '');
  document.getElementById('draft-warn').textContent = 'Copied staff-safe draft to clipboard.';
}
async function searchKb(){
  const q = document.getElementById('kb-q').value.trim();
  if(!q) return;
  const res = await api('/api/kb/search', {query:q});
  const el = document.getElementById('kb-results');
  if(!res.results || !res.results.length){ el.innerHTML = 'No matches in local mirror.'; return; }
  el.innerHTML = res.results.map(r=>`
    <div class="ticket-row">
      <div style="flex:1">
        <span class="badge ${r.audience==='external'?'ok':'P1'}">${esc(r.source_type)}</span>
        <strong>${r.url ? `<a href="${esc(r.url)}" target="_blank">${esc(r.title)}</a>` : esc(r.title)}</strong>
        <div class="muted">${esc(r.summary)}</div>
      </div>
    </div>`).join('');
}
async function reviewRenewal(docId){
  const box = document.getElementById('renewal-brief');
  box.style.display = 'block';
  box.textContent = 'Running local Ollama Renewal Brief against 2nd Brain, Software List & Service Catalog...';
  const res = await api('/api/kb/review', {doc_id:docId});
  box.textContent = res.brief || res.error || 'No output.';
}
async function exportDrive(){
  const res = await api('/api/export-drive', {});
  document.getElementById('ctrl-msg').textContent = 'Exported scrubbed game plan: ' + (res.paths||[]).join(' | ');
}
async function clearCache(){
  if(!confirm('Clear today\'s ephemeral ticket/comms cache? (Local KB mirror stays intact)')) return;
  await api('/api/clear', {});
  await loadState();
  document.getElementById('ctrl-msg').textContent = 'Daily cache cleared.';
}

function applyStatePayload(payload){
  if(!payload || typeof payload !== 'object' || payload.unchanged) return;
  STATE = payload;
  if(payload.state_version) window.__pdLastStateVersion = String(payload.state_version);
  document.getElementById('zone-name').textContent = STATE.zone_name;
  document.getElementById('meta-line').textContent = `${STATE.date} • Synced: ${STATE.updated_at} • Assigned: ${(STATE.assigned_to_me||[]).length} • Zone Queue: ${(STATE.zone_unassigned||[]).length}`;

  const ml = document.getElementById('maps-link');
  if(STATE.google_maps_url){ ml.href = STATE.google_maps_url; ml.style.display='inline-block'; } else { ml.style.display='none'; }

  const mp = document.getElementById('header-movement-pill');
  const mc = (STATE.phase_d && STATE.phase_d.moment_cockpit) || {};
  if(mp){
    if(mc.movement_pill){ mp.textContent = mc.movement_pill; mp.style.display='inline-block'; }
    else { mp.style.display='none'; }
  }

  const ob = document.getElementById('outage-banner');
  const alerts = STATE.outage_alerts || [];
  if(alerts.length){
    ob.style.display='flex';
    const activeAlerts = alerts.filter(a => !(a && typeof a === 'object' && a.acknowledged));
    const ackAlerts = alerts.filter(a => a && typeof a === 'object' && a.acknowledged);
    ob.classList.toggle('all-ack', activeAlerts.length === 0 && ackAlerts.length > 0);
    const cardHtml = activeAlerts.map(raw => {
      const a = (raw && typeof raw === 'object') ? raw : { title: String(raw || 'Service Alert') };
      const sevCls = a.severity === 'maintenance' ? 'maintenance' : (a.severity === 'degraded' ? 'degraded' : '');
      const bdgCls = a.severity === 'maintenance' ? 'P2' : (a.severity === 'degraded' ? 'warn' : 'P0');
      const sitesHtml = (a.affected_sites||[]).map(s =>
        `<button type="button" class="pd-mini-btn" data-site="${esc(s)}" onclick="if(typeof pdSelectSite==='function')pdSelectSite(this.dataset.site, true)">🏫 ${esc(s)}</button>`
      ).join('');
      const tixHtml = (a.related_ticket_ids||[]).map(tid => `<span class="badge P2">#${esc(tid)}</span>`).join('');
      return `
        <div class="pd-outage-subcard ${sevCls}">
          <div class="row" style="align-items:flex-start">
            <div>
              <span class="badge ${bdgCls}">${esc(a.severity_label || 'SERVICE ALERT')}</span>
              ${a.service ? `<span class="badge P2">${esc(a.service)}</span>` : ''}
              ${a.status_phase ? `<span class="pill">${esc(a.status_phase)}</span>` : ''}
              ${a.updated_at ? `<span class="muted" style="font-size:0.76rem">Updated ${esc(a.updated_at)}</span>` : ''}
              <div style="font-weight:700;font-size:0.96rem;margin-top:4px">${esc(a.title || 'Active Service Incident')}</div>
            </div>
            <div class="row" style="gap:6px">
              ${a.url ? `<a class="btn" style="padding:4px 9px;font-size:0.78rem" href="${esc(a.url)}" target="_blank" rel="noopener">Open Status ↗</a>` : ''}
              ${a.id ? `<button type="button" class="btn" style="padding:4px 9px;font-size:0.78rem" data-outage-id="${esc(a.id)}" onclick="if(typeof pdRouteAction==='function')pdRouteAction('ack_outage','',{outage_id:this.dataset.outageId})">✓ Ack</button>` : ''}
            </div>
          </div>
          <div class="pd-outage-grid">
            <div class="pd-outage-cell">
              <div class="pd-outage-label">What's Going On</div>
              <div>${esc(a.what_happening || a.summary || a.title || 'Active service disruption.')}</div>
            </div>
            <div class="pd-outage-cell">
              <div class="pd-outage-label">Who &amp; What's Affected</div>
              <div>${esc(a.who_affected || 'Confirm affected users/sites via status page.')}</div>
              ${(sitesHtml || tixHtml) ? `<div class="pill-list" style="margin:5px 0 0">${sitesHtml} ${tixHtml}</div>` : ''}
            </div>
            <div class="pd-outage-cell">
              <div class="pd-outage-label">How It Affects Work &amp; Next Step</div>
              <div>${esc(a.how_affected || '')}</div>
              ${a.recommended_action ? `<div class="muted" style="margin-top:3px"><strong>Action:</strong> ${esc(a.recommended_action)}</div>` : ''}
            </div>
          </div>
        </div>`;
    }).join('');
    const ackHtml = ackAlerts.length ? `
      <div class="row" style="font-size:0.8rem">
        <span class="muted">✓ ${ackAlerts.length} acknowledged service alert(s): ${ackAlerts.map(x=>esc(x.service||x.title||'Alert')).join(', ')}</span>
        <div class="row" style="gap:5px">${ackAlerts.map(x => `<button type="button" class="btn" style="padding:3px 8px;font-size:0.75rem" data-outage-id="${esc(x.id||'')}" onclick="if(typeof pdRouteAction==='function')pdRouteAction('unack_outage','',{outage_id:this.dataset.outageId})">Show ${esc(x.service||'Details')}</button>`).join('')}</div>
      </div>` : '';
    ob.innerHTML = cardHtml + ackHtml;
  } else { ob.style.display='none'; ob.classList.remove('all-ack'); ob.innerHTML=''; }

  document.getElementById('meetings-list').innerHTML = (STATE.meetings||[]).length
    ? STATE.meetings.map(m=>`<span class="pill">${esc(m.time)} ${esc(m.title)}</span>`).join(' ')
    : 'No meetings synced.';

  const sc = document.getElementById('site-cards');
  if(!(STATE.site_cards||[]).length){
    sc.innerHTML = '<div class="card muted">No zone tickets synced yet. Once the Chrome Work Profile extension syncs (or you run a local test), ordered site cards appear here.</div>';
  } else {
    sc.innerHTML = STATE.site_cards.map((c,i)=>`
      <div class="site-card">
        <div class="row">
          <div>
            <strong>#${i+1} ${esc(c.site)}</strong>
            ${c.p0_count?`<span class="badge P0">P0: ${c.p0_count}</span>`:''}
            ${c.p1_count?`<span class="badge P1">P1: ${c.p1_count}</span>`:''}
            <span class="muted">(${c.open_count}/${c.total_count} open)</span>
            <div class="muted">${esc(c.address||'')}</div>
          </div>
        </div>
        ${(c.gear_list||[]).length?`<div class="pill-list"><strong>Pack:</strong> ${c.gear_list.map(g=>`<span class="pill">${esc(g)}</span>`).join('')}</div>`:''}
        ${(c.prep_notes||[]).length?`<div class="muted" style="margin:4px 0 8px"><strong>Prep:</strong> ${esc(c.prep_notes.join(' • '))}</div>`:''}
        ${c.tickets.map(t=>`
          <div class="ticket-row ${t.checked?'done':''}">
            <input type="checkbox" ${t.checked?'checked':''} onchange="toggleItem('ticket:${esc(t.id)}', this.checked)">
            <div style="flex:1">
              <span class="badge ${esc(t.impact_tier)}">${esc(t.impact_tier)}</span>
              ${t.url ? `<a href="${esc(t.url)}" target="_blank"><strong>#${esc(t.id)}</strong></a>` : `<strong>#${esc(t.id)}</strong>`}
              <span>${esc(t.subject_display)}</span>
              <div class="muted">${esc(t.status)} • ${esc(t.assignee)} • ${esc((t.impact_reasons||[]).join(', '))}</div>
            </div>
            <button class="btn" onclick="jumpDraft('${esc(t.id)}')">Draft</button>
          </div>`).join('')}
      </div>`).join('');
  }

  const renderCommsRow = (c) => `
      <div class="ticket-row ${c.checked?'done':''}">
        <input type="checkbox" ${c.checked?'checked':''} onchange="toggleItem('comms:${esc(c.id)}', this.checked)">
        <div style="flex:1">
          <span class="badge ${esc(c.urgency||'P1')}">${esc(c.source)}</span>
          ${c.url ? `<a href="${esc(c.url)}" target="_blank"><strong>${esc(c.title_display)}</strong></a>` : `<strong>${esc(c.title_display)}</strong>`}
          <div class="muted">${esc(c.site||'')} ? ${esc(c.snippet_display)}</div>
          ${(c.links||[]).length ? `<div class="pill-list">${c.links.map((l,idx)=>`<a class="pill" href="${esc(l.href)}" target="_blank">Link ${idx+1}: ${esc(l.text||'Open')}</a>`).join('')}</div>` : ''}
        </div>
      </div>`;
  document.getElementById('comms-list').innerHTML = (STATE.comms_tasks||[]).length
    ? STATE.comms_tasks.map(renderCommsRow).join('')
    : 'No Teams or Outlook follow-up tasks synced yet.';
  const openComms = (STATE.comms_tasks||[]).filter(c => !c.checked);
  const adhocCard = document.getElementById('route-adhoc-card');
  if (openComms.length) {
    adhocCard.style.display = 'block';
    document.getElementById('route-adhoc-list').innerHTML = openComms.map(renderCommsRow).join('');
  } else {
    adhocCard.style.display = 'none';
  }

  document.getElementById('closeable-list').innerHTML = (STATE.ready_to_close||[]).length
    ? STATE.ready_to_close.map(t=>`
      <div class="ticket-row">
        <div style="flex:1">
          <span class="badge P3">CLOSEABLE</span>
          ${t.url ? `<a href="${esc(t.url)}" target="_blank">#${esc(t.id)}</a>` : `#${esc(t.id)}`}
          ${esc(t.subject_display)} <span class="muted">(${esc(t.site)} • ${esc((t.impact_reasons||[]).join(', '))})</span>
        </div>
        <button class="btn" onclick="jumpDraft('${esc(t.id)}')">Draft Close</button>
      </div>`).join('')
    : 'No stale or ready-to-close tickets flagged.';

  const st = STATE.kb_radar.mirror_stats || {};
  document.getElementById('kb-stats').textContent = `Internal: ${st.freshservice_internal||0} | External: ${st.freshservice_external||0} | 2nd Brain: ${st.second_brain_onenote||0} | Apps: ${st.approved_software||0} | Catalog: ${st.service_catalog||0}`;

  document.getElementById('renewals-list').innerHTML = (STATE.kb_radar.renewals_due||[]).length
    ? STATE.kb_radar.renewals_due.map(r=>`
      <div class="ticket-row">
        <div style="flex:1">
          <span class="badge warn">DUE ${esc(r.review_due)}</span>
          ${r.url ? `<a href="${esc(r.url)}" target="_blank"><strong>${esc(r.title)}</strong></a>` : `<strong>${esc(r.title)}</strong>`}
          <span class="muted">(${esc(r.audience)})</span>
        </div>
        <button class="btn primary" onclick="reviewRenewal('${esc(r.doc_id)}')">AI Renewal Brief</button>
      </div>`).join('')
    : 'No mirrored KB articles due for renewal yet.';

  document.getElementById('gaps-list').innerHTML = (STATE.kb_radar.gap_candidates||[]).length
    ? STATE.kb_radar.gap_candidates.map(g=>`
      <div class="ticket-row">
        <div style="flex:1">
          <span class="badge P2">${g.ticket_count} ticket(s)</span>
          <strong>${esc(g.topic)}</strong> — missing <code>${esc(g.missing_audience)}</code> KB
          <div class="muted">Recommended template: <code>${esc(g.recommended_template)}</code></div>
        </div>
      </div>`).join('')
    : 'No KB gaps detected from current tickets.';

  document.getElementById('tabs-health').innerHTML = (STATE.tabs_health||[]).map(t=>`
    <div class="ticket-row">
      <div style="flex:1">
        <span class="badge ${t.needs_login?'bad':(t.status==='ok'?'ok':'P2')}">${esc(t.status)}</span>
        <strong>${esc(t.name)}</strong> <span class="muted">(${esc(t.lane)} • every ${t.interval_min}m)</span>
        <div class="muted">Last sync: ${esc(t.last_sync)} • Items: ${t.item_count}</div>
      </div>
    </div>`).join('');
  if (typeof refreshPhaseA === 'function') { try { refreshPhaseA(STATE); } catch (e) {} }
  if (typeof renderPhaseD === 'function') { try { renderPhaseD(STATE); } catch (e) { console.error('Phase D render error:', e); } }
}
async function loadState(useDelta){
  const sinceQ = (useDelta && window.__pdLastStateVersion) ? ('&since=' + encodeURIComponent(window.__pdLastStateVersion)) : '';
  const payload = await api('/api/state?safe=' + (SAFE ? '1' : '0') + sinceQ);
  if(payload && payload.unchanged) return STATE;
  applyStatePayload(payload);
  return payload;
}
loadState();
</script>

<script>
async function refreshPhaseA(dataOpt) {
  try {
    const d = dataOpt || (typeof STATE !== 'undefined' && STATE) || await (await fetch('/api/state' + (typeof SAFE !== 'undefined' && !SAFE ? '?safe=0' : ''))).json();
    const sbtn = document.getElementById('summer-btn');
    if (sbtn) {
      const on = !!d.summer_project_mode;
      sbtn.textContent = 'Summer Mode: ' + (on ? 'ON' : 'OFF');
      sbtn.style.borderColor = on ? '#f59e0b' : '';
      sbtn.style.color = on ? '#fbbf24' : '';
    }
    const mb = d.morning_brief || {};
    const mEl = document.getElementById('morning-brief-summary');
    if (mEl && mb.first_stop) {
      mEl.textContent = `Leave by ${mb.suggested_leave_time} -> ${mb.first_stop} (target ${mb.target_arrival_time}) — ${mb.decision_reason}`;
      mEl.className = '';
    }
    const pEl = document.getElementById('phase-a-pills');
    const st = d.phase_a_stats || {};
    if (pEl) {
      pEl.innerHTML = [
        `<span class="pill">Outlook Ticket Emails Deduped: ${st.outlook_deduped || 0}</span>`,
        `<span class="pill">Coordinator / Ticket Dupes Collapsed: ${st.coordinator_deduped || 0}</span>`,
        `<span class="pill">Teams Noise Filtered: ${st.teams_filtered || 0}</span>`,
        `<span class="pill">Chromebook Batch Deprioritized: ${st.chromebook_deprioritized || 0}</span>`
      ].join('');
    }
  } catch (e) {}
}
async function toggleSummerMode() {
  const sbtn = document.getElementById('summer-btn');
  const nextOn = !(sbtn && sbtn.textContent.includes('ON'));
  await fetch('/api/mode', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({summer_project_mode: nextOn})
  });
  if (typeof loadState === 'function') await loadState();
}
(function hookPhaseA() {
  setTimeout(function() { if (typeof STATE !== 'undefined' && STATE) refreshPhaseA(STATE); }, 350);
})();
</script>

</body>
</html>
'''

DASHBOARD_HTML = (
    _DASHBOARD_HTML_TMPL
    .replace("__FAVICON_URI__", kbu.FIELD_COPILOT_FAVICON_URI)
    .replace("__FIELD_SVG__", kbu.FIELD_COPILOT_SVG)
)


def make_server(profile_dir: pathlib.Path, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    """Create the Work Dispatch ThreadingHTTPServer (reusable for live serving and ephemeral selftests)."""
    token = get_or_create_token(profile_dir)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _cors(self) -> None:
            origin = self.headers.get("Origin", "")
            if origin.startswith("chrome-extension://") or origin.startswith("http://127.0.0.1") or origin.startswith("http://localhost"):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Dispatch-Token")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        def _send_json(self, code: int, obj: Any) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            route = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if route in ("/favicon.ico", "/favicon.svg"):
                raw = FAVICON_SVG.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "public, max-age=3600")
                self.end_headers()
                self.wfile.write(raw)
                return
            if route == "/manifest.webmanifest":
                raw = MANIFEST_JSON.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "public, max-age=3600")
                self.end_headers()
                self.wfile.write(raw)
                return
            if route in _PWA_STATIC:
                fname, ctype = _PWA_STATIC[route]
                try:
                    raw = (_PWA_DIR / fname).read_bytes()
                except OSError:
                    self._send_json(404, {"ok": False, "error": "not found"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "public, max-age=3600")
                self.end_headers()
                self.wfile.write(raw)
                return
            if route == "/sw.js":
                raw = SW_JS.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Service-Worker-Allowed", "/")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(raw)
                return
            if route == "/":
                raw_html = kbu.inject_unified_nav(pdu.inject_phase_d_dashboard(DASHBOARD_HTML), active="dispatch")
                raw = inject_pwa_head(fbw.inject_feedback_widget(raw_html)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if route in ("/insights", "/insights/", "/metrics", "/pd"):
                raw = inject_pwa_head(pcu.INSIGHTS_HTML).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if route == "/api/insights/overview":
                safe = (qs.get("safe") or ["1"])[0] != "0"
                try:
                    days_w = max(1, min(3650, int((qs.get("days") or ["30"])[0])))
                except ValueError:
                    days_w = 30
                self._send_json(200, pc.build_insights_overview(profile_dir, safe_screen=safe, days_window=days_w))
                return
            if route in ("/kb", "/kb/"):
                raw = kbu.KB_STUDIO_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if route == "/sysadmin" or route == "/sysadmin/":
                self.send_response(302)
                self.send_header("Location", "/sysadmin/dashboard.html")
                self.end_headers()
                return
            if route.startswith("/sysadmin/"):
                site_dir = kbs.get_sysadmin_site_dir(profile_dir)
                if not site_dir:
                    self._send_json(404, {"error": "SysadminKit site directory not configured or not found."})
                    return
                rel = urllib.parse.unquote(route[len("/sysadmin/"):]).lstrip("/") or "dashboard.html"
                root_res = site_dir.resolve()
                target = (root_res / rel).resolve()
                if not target.is_relative_to(root_res) or not target.is_file():
                    self._send_json(404, {"error": f"SysadminKit asset not found: {rel}"})
                    return
                ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                if target.suffix.lower() == ".html":
                    active_tab = "sysadmin" if target.name.lower() == "dashboard.html" else "wiki"
                    raw = kbu.inject_unified_nav(target.read_text(encoding="utf-8-sig", errors="replace"), active=active_tab).encode("utf-8")
                    ctype = "text/html; charset=utf-8"
                else:
                    raw = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if route == "/api/kb-studio/overview":
                self._send_json(200, kbs.studio_overview(profile_dir))
                return
            if route == "/api/kb-studio/article":
                slug = (qs.get("slug") or [""])[0]
                try:
                    self._send_json(200, kbs.get_article_detail(profile_dir, slug))
                except Exception as exc:
                    self._send_json(404, {"ok": False, "error": str(exc)})
                return
            if route == "/api/kb-studio/image":
                name = (qs.get("name") or [""])[0]
                try:
                    img_path, ctype = kbs.resolve_image_file(profile_dir, name)
                    raw = img_path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Cache-Control", "public, max-age=300")
                    self.end_headers()
                    self.wfile.write(raw)
                except Exception as exc:
                    self._send_json(404, {"ok": False, "error": str(exc)})
                return
            if route == "/api/state":
                safe = (qs.get("safe") or ["1"])[0] != "0"
                since_ver = str((qs.get("since") or [""])[0] or "").strip()
                plan_now = eng.build_daily_plan(profile_dir, safe_screen=safe)
                cur_ver = str(plan_now.get("state_version") or "")
                if since_ver and cur_ver and since_ver == cur_ver:
                    self._send_json(200, {"unchanged": True, "state_version": cur_ver})
                    return
                self._send_json(200, plan_now)
                return
            if route == "/api/stream":
                safe = (qs.get("safe") or ["1"])[0] != "0"
                once = (qs.get("once") or ["0"])[0] in ("1", "true", "yes")
                zone_cfg = eng.load_zone_config(profile_dir)
                af_cfg = pd._get_mobility_autofollow_cfg(zone_cfg)
                hb_sec = int(af_cfg.get("sse_heartbeat_sec") or 15)
                last_seq = eng.get_state_change_seq()
                plan_now = eng.build_daily_plan(profile_dir, safe_screen=safe)
                last_ver = str(plan_now.get("state_version") or "")
                frame = f"event: state\ndata: {json.dumps(plan_now)}\n\n".encode("utf-8")
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-transform")
                self.send_header("X-Accel-Buffering", "no")
                if once:
                    self.send_header("Connection", "close")
                    self.send_header("Content-Length", str(len(frame)))
                    self.close_connection = True
                else:
                    self.send_header("Connection", "keep-alive")
                self.end_headers()
                try:
                    self.wfile.write(frame)
                    self.wfile.flush()
                    if once:
                        return
                    while True:
                        new_seq = eng.wait_for_state_change(last_seq, timeout_sec=float(hb_sec))
                        if new_seq != last_seq:
                            last_seq = new_seq
                            plan_now = eng.build_daily_plan(profile_dir, safe_screen=safe)
                            cur_ver = str(plan_now.get("state_version") or "")
                            if cur_ver != last_ver:
                                last_ver = cur_ver
                                frame = f"event: state\ndata: {json.dumps(plan_now)}\n\n".encode("utf-8")
                                self.wfile.write(frame)
                                self.wfile.flush()
                        else:
                            # Also catch out-of-process file edits (e.g. CLI or external sync) on heartbeat tick
                            plan_chk = eng.build_daily_plan(profile_dir, safe_screen=safe)
                            cur_ver = str(plan_chk.get("state_version") or "")
                            if cur_ver != last_ver:
                                last_ver = cur_ver
                                frame = f"event: state\ndata: {json.dumps(plan_chk)}\n\n".encode("utf-8")
                                self.wfile.write(frame)
                                self.wfile.flush()
                            else:
                                self.wfile.write(b": ping\n\n")
                                self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    self.close_connection = True
                    return
                return
            if self.path == "/api/morning-brief":
                brief = eng.build_morning_brief(profile_dir)
                self._send_json(200, {"ok": True, "brief": brief, "text": eng.format_morning_brief_text(brief)})
                return
            if self.path == "/api/commitments":
                self._send_json(200, {"ok": True, "ledger": cmt.load_ledger(profile_dir)})
                return
            if route == "/api/weather":
                force_net = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
                z_cfg = eng.load_zone_config(profile_dir)
                l_ov = eng.load_local_override(profile_dir)
                w_data = fc.get_weather_overlay(profile_dir, z_cfg, l_ov, allow_network=force_net)
                if force_net:
                    eng.notify_state_changed()
                self._send_json(200, {"ok": True, "weather": w_data})
                return
            if self.path == "/api/health":
                self._send_json(200, {"ok": True, "host": host, "port": port, "code_sha": _LIVE_CODE_SHA})
                return
            if route == "/api/feedback":
                self._send_json(200, fbw.get_feedback_summary(profile_dir))
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            parsed_post = urllib.parse.urlsplit(self.path)
            post_route = parsed_post.path
            post_qs = urllib.parse.parse_qs(parsed_post.query)
            # Extension / external origin calls to /api/ingest require the local token
            origin = self.headers.get("Origin", "")
            if post_route == "/api/ingest" and origin.startswith("chrome-extension://"):
                if self.headers.get("X-Dispatch-Token", "") != token:
                    self._send_json(403, {"error": "Invalid X-Dispatch-Token"})
                    return
            body = self._read_json()
            if self.path == "/api/ingest":
                self._send_json(200, eng.ingest_payload(profile_dir, body))
            elif self.path == "/api/toggle":
                self._send_json(200, eng.toggle_checked(profile_dir, str(body.get("item_id", "")), body.get("done")))
            elif self.path == "/api/draft":
                self._send_json(200, eng.draft_reply_local(profile_dir, str(body.get("target", "")), str(body.get("instruction", ""))))
            elif self.path == "/api/kb/search":
                rows = km.search(profile_dir, str(body.get("query", "")), staff_safe_only=bool(body.get("staff_safe_only", False)), limit=10)
                self._send_json(200, {"ok": True, "results": rows})
            elif self.path == "/api/kb/review":
                self._send_json(200, eng.review_renewal_local(profile_dir, str(body.get("doc_id", ""))))
            elif self.path == "/api/export-drive":
                self._send_json(200, {"ok": True, "paths": eng.export_scrubbed_gameplan_md(profile_dir)})
            elif self.path == "/api/mode":
                self._send_json(200, eng.set_summer_project_mode(profile_dir, bool(body.get("summer_project_mode", False))))
            elif self.path == "/api/kb-studio/article/save":
                try:
                    self._send_json(200, kbs.save_article_html(profile_dir, str(body.get("slug", "")), str(body.get("html", ""))))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
            elif self.path == "/api/kb-studio/article/status":
                try:
                    self._send_json(200, kbs.set_publish_status(profile_dir, str(body.get("slug", "")), str(body.get("status", "ready")), str(body.get("freshservice_url", ""))))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
            elif self.path == "/api/kb-studio/image/upload":
                try:
                    self._send_json(200, kbs.save_uploaded_image(profile_dir, str(body.get("filename", "")), str(body.get("data_b64", ""))))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
            elif self.path == "/api/kb-studio/image/alt-text":
                try:
                    self._send_json(200, kbs.generate_vision_alt_text(profile_dir, str(body.get("name", "")), str(body.get("context_hint", ""))))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
            elif self.path == "/api/kb-studio/image/insert":
                try:
                    self._send_json(200, kbs.insert_image_into_article(
                        profile_dir,
                        str(body.get("slug", "")),
                        str(body.get("name", "")),
                        str(body.get("alt_text", "")),
                        str(body.get("caption", "")),
                        bool(body.get("embed_inline", False)),
                    ))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
            elif self.path == "/api/kb-studio/review/queue":
                self._send_json(200, kbs.queue_refresh_idea(profile_dir, str(body.get("doc_id", ""))))
            elif self.path == "/api/kb-studio/sync-drive":
                self._send_json(200, kbs.trigger_drive_sync(profile_dir))
            elif post_route == "/api/metrics/import-csv":
                self._send_json(200, pc.import_metrics_csv(profile_dir, str(body.get("csv_text", ""))))
            elif post_route == "/api/pd/goal/add":
                try:
                    self._send_json(200, pc.add_pd_goal(
                        profile_dir,
                        str(body.get("title", "")),
                        str(body.get("category", "technical")),
                        str(body.get("target_date", "")),
                        str(body.get("description", "")),
                    ))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
            elif post_route == "/api/pd/goal/update":
                try:
                    self._send_json(200, pc.update_pd_goal(
                        profile_dir,
                        int(body.get("goal_id", 0)),
                        body.get("progress"),
                        body.get("status"),
                        body.get("evidence_note"),
                        str(body.get("evidence_source", "manual")),
                    ))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
            elif post_route == "/api/pd/goal/delete":
                self._send_json(200, pc.delete_pd_goal(profile_dir, int(body.get("goal_id", 0))))
            elif post_route == "/api/pd/import-docx":
                try:
                    self._send_json(200, pc.import_pd_docx_bytes(profile_dir, str(body.get("filename", "")), str(body.get("data_b64", ""))))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
            elif post_route == "/api/location/geofence":
                supplied = self.headers.get("X-Geo-Token", "") or (post_qs.get("token") or [""])[0]
                auth_hdr = self.headers.get("Authorization", "")
                if not pc.verify_geo_token(profile_dir, supplied, auth_hdr):
                    self._send_json(403, {"ok": False, "error": "Invalid or missing X-Geo-Token"})
                    return
                res = pc.handle_geofence_event(profile_dir, body)
                is_owntracks = (isinstance(body, dict) and "_type" in body) or ("owntracks" in (self.headers.get("User-Agent") or "").lower())
                self._send_json(200, [] if is_owntracks else res)
            elif post_route == "/api/location/simulate":
                self._send_json(200, pc.handle_geofence_event(profile_dir, body))
            elif post_route == "/api/route/override":
                self._send_json(200, pd.apply_route_override(profile_dir, body))
            elif post_route == "/api/route/site-done":
                self._send_json(200, pd.apply_route_override(profile_dir, {**body, "action": "site_done"}))
            elif post_route == "/api/route/add-site":
                self._send_json(200, pd.apply_route_override(profile_dir, {**body, "action": "add_site"}))
            elif post_route == "/api/route/room-done":
                self._send_json(200, pd.record_room_done(profile_dir, body))
            elif post_route == "/api/route/room-draft":
                self._send_json(200, pd.draft_room_notes_local(profile_dir, str(body.get("ticket_id", "")), str(body.get("shorthand", ""))))
            elif post_route == "/api/route/room-logged":
                self._send_json(200, pd.mark_room_logged(profile_dir, str(body.get("ticket_id", "")), bool(body.get("logged", True))))
            elif post_route == "/api/route/voice-style":
                self._send_json(200, pd.save_voice_profile(profile_dir, str(body.get("voice_style", "")), str(body.get("closing_signature", ""))))
            elif post_route == "/api/route/tomorrow":
                self._send_json(200, pd.manage_tomorrow_plan(profile_dir, body))
            elif post_route == "/api/route/phone-support":
                self._send_json(200, fc.manage_phone_support(profile_dir, body))
            elif post_route == "/api/route/meeting":
                self._send_json(200, fc.manage_upcoming_meeting(profile_dir, body))
            elif post_route == "/api/route/refresh-context":
                z_cfg = eng.load_zone_config(profile_dir)
                l_ov = eng.load_local_override(profile_dir)
                w_data = fc.get_weather_overlay(profile_dir, z_cfg, l_ov, allow_network=True)
                eng.notify_state_changed()
                self._send_json(200, {"ok": True, "weather": w_data})
            elif post_route == "/api/commitments":
                self._send_json(200, cmt.manage_commitment(profile_dir, body))
            elif post_route == "/api/feedback":
                auth_email = str(
                    self.headers.get("Cf-Access-Authenticated-User-Email")
                    or self.headers.get("X-Authenticated-User-Email")
                    or ""
                ).strip()
                client_ip = str((getattr(self, "client_address", ("", 0)) or ("", 0))[0]).strip()
                is_proxied = bool(self.headers.get("Cf-Connecting-Ip") or self.headers.get("X-Forwarded-For"))
                is_loopback = (client_ip in ("127.0.0.1", "::1")) and (not is_proxied)
                fb_code, fb_res = fbw.record_dispatch_feedback(
                    profile_dir,
                    body,
                    auth_email=auth_email,
                    is_loopback=is_loopback,
                )
                self._send_json(fb_code, fb_res)
            elif post_route == "/api/route/reset":
                self._send_json(200, pd.apply_route_override(profile_dir, {"action": "reset"}))
            elif post_route == "/api/clear":
                eng.clear_daily_session(profile_dir)
                self._send_json(200, {"ok": True})
            else:
                self._send_json(404, {"error": "Not found"})

    return ThreadingHTTPServer((host, port), Handler)


def serve(profile_dir: pathlib.Path, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    if sys.stdout is None or sys.stderr is None:
        log_dir = pathlib.Path(__file__).resolve().parents[2] / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        lf = open(log_dir / "dispatch.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = lf
        if sys.stderr is None:
            sys.stderr = lf
    srv = make_server(profile_dir, host=host, port=port)
    print(f"[OK] Work Dispatch Hub listening on http://{host}:{port} (loopback only)", flush=True)

    def _bg_context_refresh() -> None:
        import time as _t
        while True:
            try:
                z_cfg = eng.load_zone_config(profile_dir)
                l_ov = eng.load_local_override(profile_dir)
                fc.get_weather_overlay(profile_dir, z_cfg, l_ov, allow_network=True)
            except Exception:
                pass
            _t.sleep(1500)

    import threading as _th
    _th.Thread(target=_bg_context_refresh, daemon=True).start()
    srv.serve_forever()
