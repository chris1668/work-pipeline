"""Phase D.2 Zero-Scroll Field-Flow Dispatch UI:
Four clean operational views:
  1. Vehicle / Next Stop (Before-You-Leave check, Next Stop hero, 7-4 Timeline with Lunch/Breaks, Corridor Radar)
  2. On-Site (Room-by-Room) (Prime Drivers first, Room # & Affected Staff, 1-tap Room Done + Shorthand)
  3. Desk / Sit-Down (Pending Room Notes Queue with Local AI Dual Draft + Copy buttons, Follow-Ups & Aging)
  4. End of Day / Tomorrow (Completed Today, Unlogged Notes Check, Overflow/Didn't Get To, Pin for Tomorrow)
100% generic public engine UI (zero org/school/personal strings).
"""
from __future__ import annotations

import re

PHASE_D_CSS = r"""
/* Phase D.2 Zero-Scroll Field-Flow Layout + Moment-Actionable Cockpit */
.pd-moment-hero{background:linear-gradient(135deg,rgba(18,30,54,.96) 0%,rgba(24,39,70,.92) 100%);border:1px solid var(--border);border-left:4px solid var(--accent);border-radius:12px;padding:11px 13px;margin-bottom:10px;min-width:0;max-width:100%;overflow-wrap:anywhere}
.pd-moment-hero.phase-onsite_execution{border-left-color:var(--ok)}
.pd-moment-hero.phase-in_transit_corridor{border-left-color:#38bdf8}
.pd-moment-hero.phase-between_stops_move_vs_stay{border-left-color:var(--warn)}
.pd-moment-hero.phase-desk_sweep{border-left-color:#818cf8}
.pd-moment-hero.phase-eod_tomorrow_lock{border-left-color:#a78bfa}
html[data-wp-theme="daylight"] .pd-moment-hero{background:#ffffff;border-color:#cbd5e1}
.pd-cta-row{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;align-items:center}
.pd-right-now-strip{display:flex;flex-wrap:wrap;gap:6px;margin-top:7px}
.pd-now-pill{display:inline-flex;align-items:center;gap:5px;background:rgba(56,189,248,.11);border:1px solid rgba(56,189,248,.3);border-radius:8px;padding:3px 9px;font-size:0.78rem;color:var(--text)}
.pd-now-pill.kind-prime{background:rgba(248,81,73,.12);border-color:rgba(248,81,73,.38)}
.pd-now-pill.kind-promise{background:rgba(63,185,80,.12);border-color:rgba(63,185,80,.36)}
.pd-now-pill.kind-delivery{background:rgba(245,158,11,.12);border-color:rgba(245,158,11,.36)}
.pd-now-pill.kind-phone{background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.45)}
.pd-now-pill.kind-weather{background:rgba(56,189,248,.16);border-color:rgba(56,189,248,.45)}
.pd-now-pill.kind-meeting{background:rgba(167,139,250,.18);border-color:rgba(167,139,250,.48)}
/* Dynamic 4-Season Overlay + Weather Strip + Mandatory/Potluck Spotlight + Phone Duty */
.pd-season-backdrop{position:fixed;inset:0;pointer-events:none;z-index:0;overflow:hidden}
header,nav.tabs,main,.pd-outage-wrap{position:relative;z-index:1}
.pd-season-particle{position:absolute;top:-24px;opacity:.26;font-size:15px;user-select:none;animation:pdSeasonFall linear infinite}
@keyframes pdSeasonFall{0%{transform:translateY(-20px) rotate(0deg);opacity:0}15%{opacity:.28}85%{opacity:.22}100%{transform:translateY(105vh) rotate(240deg);opacity:0}}
@media(prefers-reduced-motion:reduce){.pd-season-particle{animation:none;display:none}}
html[data-season="winter"] header{border-bottom-color:rgba(125,211,252,.45);box-shadow:0 4px 20px rgba(56,189,248,.09)}
html[data-season="spring"] header{border-bottom-color:rgba(110,231,183,.45);box-shadow:0 4px 20px rgba(16,185,129,.08)}
html[data-season="summer"] header{border-bottom-color:rgba(251,191,36,.45);box-shadow:0 4px 20px rgba(245,158,11,.08)}
html[data-season="autumn"] header{border-bottom-color:rgba(251,146,60,.45);box-shadow:0 4px 20px rgba(249,115,22,.09)}
.pd-weather-strip{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;background:linear-gradient(135deg,rgba(14,28,54,.92),rgba(20,42,74,.88));border:1px solid rgba(56,189,248,.32);border-radius:10px;padding:8px 12px;margin-bottom:10px;font-size:0.83rem;min-width:0;max-width:100%;overflow-wrap:anywhere}
.pd-weather-strip.jacket-urgent{border-color:rgba(245,158,11,.55);background:linear-gradient(135deg,rgba(28,32,54,.94),rgba(42,36,24,.88))}
.pd-weather-win{display:inline-flex;align-items:center;gap:5px;padding:3px 8px;border-radius:8px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.1);font-size:0.76rem}
.pd-weather-win.rain{border-color:rgba(56,189,248,.5);background:rgba(56,189,248,.13)}
.pd-potluck-card{position:relative;overflow:hidden;border-radius:12px;padding:13px 15px;margin-bottom:12px;border:1px solid rgba(125,211,252,.45);background:linear-gradient(135deg,#0f203d 0%,#182d4f 52%,#1d2542 100%);box-shadow:0 6px 24px rgba(15,32,61,.35)}
.pd-potluck-card.autumn_harvest{border-color:rgba(251,146,60,.5);background:linear-gradient(135deg,#2b1710 0%,#3a1f14 55%,#261a14 100%)}
.pd-potluck-card.spring_gathering{border-color:rgba(110,231,183,.5);background:linear-gradient(135deg,#0f2922 0%,#173930 55%,#142a2e 100%)}
.pd-potluck-card.summer_social{border-color:rgba(251,191,36,.5);background:linear-gradient(135deg,#2b210e 0%,#3b2d12 55%,#1c2438 100%)}
.pd-potluck-card.mandatory_all_hands{border-color:rgba(167,139,250,.55);background:linear-gradient(135deg,#171936 0%,#22254d 100%)}
.pd-potluck-art{width:76px;height:76px;flex-shrink:0;border-radius:10px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.12);display:flex;align-items:center;justify-content:center}
.pd-phone-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin-top:8px}
@media(max-width:640px){.pd-phone-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
.pd-phone-day{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:6px 7px;text-align:center;cursor:pointer;font-size:0.77rem;min-width:0}
.pd-phone-day.today{border-color:var(--accent);box-shadow:0 0 0 1px rgba(56,189,248,.35)}
.pd-phone-day.status-me{background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.55)}
.pd-phone-day.status-up_in_air{border-style:dashed;border-color:rgba(248,81,73,.48);background:rgba(248,81,73,.07)}
.pd-phone-day.status-teammate,.pd-phone-day.status-volunteered{background:rgba(63,185,80,.10);border-color:rgba(63,185,80,.4)}
.pd-traffic-pill{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:0.74rem;font-weight:700;background:rgba(63,185,80,.14);color:#86efac;border:1px solid rgba(63,185,80,.35)}
.pd-traffic-pill.moderate{background:rgba(245,158,11,.15);color:#fcd34d;border-color:rgba(245,158,11,.45)}
.pd-traffic-pill.heavy{background:rgba(248,81,73,.16);color:#fca5a5;border-color:rgba(248,81,73,.45)}
.pd-chip-bar{display:flex;flex-wrap:wrap;gap:4px;margin-top:4px;padding-left:28px}
.pd-chip-btn{background:rgba(56,189,248,.09);color:var(--text);border:1px solid rgba(56,189,248,.28);border-radius:999px;padding:2px 8px;font-size:0.72rem;cursor:pointer}
.pd-chip-btn:hover{border-color:var(--accent);background:rgba(56,189,248,.2)}
.pd-mode-bar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;justify-content:space-between;background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:8px 10px;margin-bottom:10px;min-width:0;max-width:100%}
.pd-mode-tabs{display:flex;flex-wrap:wrap;gap:6px;min-width:0}
.pd-mode-btn{background:var(--card);color:var(--text);border:1px solid var(--border);padding:7px 12px;border-radius:8px;cursor:pointer;font-weight:700;font-size:0.84rem;display:inline-flex;align-items:center;gap:6px}
.pd-mode-btn:hover{border-color:var(--accent)}
.pd-mode-btn.active{background:var(--accent);color:#081020;border-color:var(--accent)}
.pd-count-pill{background:rgba(0,0,0,.28);padding:1px 6px;border-radius:10px;font-size:0.74rem}
.pd-mode-btn.active .pd-count-pill{background:rgba(13,17,23,.22);color:#081020}
.pd-break-strip{display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-width:0}
.pd-view{display:none}.pd-view.active{display:block}
.pd-brief-compact{background:var(--panel);border:1px solid var(--border);border-left:3px solid #38bdf8;border-radius:10px;padding:8px 12px;margin-bottom:10px;font-size:0.85rem;min-width:0;max-width:100%;overflow-wrap:anywhere}
.pd-provenance-strip{background:rgba(88,166,255,.08);border:1px solid rgba(88,166,255,.34);border-radius:10px;padding:8px 11px;margin-bottom:10px;font-size:0.84rem;display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;min-width:0;max-width:100%;overflow-wrap:anywhere}
.pd-provenance-strip.geofence{background:rgba(63,185,80,.09);border-color:rgba(63,185,80,.42)}
.pd-provenance-strip.forecast{background:rgba(163,113,247,.09);border-color:rgba(163,113,247,.42)}
.pd-pin-btn.pinned{background:rgba(210,153,34,.22);border-color:var(--warn);color:#f2cc60;font-weight:700}
.pd-picker-row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px;padding-top:8px;border-top:1px solid #262c36;min-width:0}
.pd-picker-row input[type=text]{flex:1;min-width:min(100%,160px);max-width:100%;padding:5px 8px;font-size:0.83rem}
.pd-alert-banner{background:rgba(248,81,73,.14);border:1px solid var(--bad);border-radius:10px;padding:9px 12px;margin-bottom:10px;min-width:0;max-width:100%;overflow-wrap:anywhere}
.pd-alert-banner.tight{background:rgba(210,153,34,.14);border-color:var(--warn)}
.pd-alert-banner.info{background:rgba(88,166,255,.11);border-color:var(--accent)}
.pd-timeline-wrap{display:flex;gap:7px;overflow-x:auto;padding:4px 2px 6px;align-items:stretch;max-width:100%;-webkit-overflow-scrolling:touch}
.pd-tl-step{min-width:168px;max-width:215px;background:var(--card);border:1px solid var(--border);border-radius:10px;padding:8px 10px;cursor:pointer;flex-shrink:0;transition:border-color .15s}
.pd-tl-step:hover{border-color:var(--accent)}
.pd-tl-step.selected{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.pd-tl-step.onsite{border-color:var(--ok);background:rgba(63,185,80,.08)}
.pd-tl-step.security{border-color:var(--bad);background:rgba(248,81,73,.09)}
.pd-tl-step.lunch{border-style:dashed;border-color:#a371f7;background:rgba(163,113,247,.08);min-width:140px;max-width:165px;cursor:default}
.pd-tl-step.at_risk{border-color:var(--bad)}
.pd-tl-step.tight{border-color:var(--warn)}
.pd-tl-arrow{display:flex;flex-direction:column;justify-content:center;align-items:center;color:var(--muted);font-size:0.72rem;min-width:46px;flex-shrink:0;text-align:center}
.pd-grid-2{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(min(100%,290px),1fr);gap:12px;align-items:start}
.pd-grid-2>*{min-width:0}
@media(max-width:920px){.pd-grid-2{grid-template-columns:minmax(0,1fr)}}
.pd-cockpit{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:13px;margin-bottom:12px;min-width:0;max-width:100%;overflow-wrap:anywhere}
.pd-cockpit.onsite{border-color:var(--ok);box-shadow:0 0 0 1px rgba(63,185,80,.3)}
.pd-prime-box{background:rgba(248,81,73,.08);border:1px solid rgba(248,81,73,.42);border-radius:10px;padding:10px 12px;margin:10px 0}
.pd-sec-badge{background:rgba(248,81,73,.28);color:#ff9492;border:1px solid var(--bad);font-weight:800}
.pd-prime-badge{background:rgba(210,153,34,.22);color:#f2cc60;border:1px solid var(--warn);font-weight:700}
.pd-room-badge{background:rgba(88,166,255,.22);color:#a5d6ff;border:1px solid var(--accent);font-weight:700;padding:2px 8px;border-radius:12px;font-size:0.78rem}
.pd-staff-badge{background:rgba(163,113,247,.18);color:#d2a8ff;border:1px solid #a371f7;padding:2px 8px;border-radius:12px;font-size:0.76rem}
.pd-section-title{font-size:0.79rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);margin:10px 0 6px;font-weight:700}
.pd-quick-close{background:rgba(63,185,80,.08);border:1px solid rgba(63,185,80,.35);border-radius:8px;padding:8px 10px;margin:8px 0}
.pd-meetup-box{background:rgba(88,166,255,.10);border:1px solid rgba(88,166,255,.38);border-radius:8px;padding:8px 10px;margin:8px 0}
.pd-stop-item{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:8px 10px;margin-bottom:7px;cursor:pointer}
.pd-stop-item:hover{border-color:var(--accent)}
.pd-stop-item.selected{border-color:var(--accent);background:rgba(88,166,255,.08)}
.pd-stop-item.onsite{border-left:3px solid var(--ok)}
.pd-stop-item.security{border-left:3px solid var(--bad)}
.pd-radar-item{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:8px 10px;margin-bottom:7px}
.pd-radar-item.emerging{border-left:3px solid var(--bad)}
.pd-radar-item.corridor{border-left:3px solid var(--accent)}
.pd-radar-item.unassigned_zone{border-left:3px solid var(--warn)}
.pd-mini-btn{background:#21262d;color:var(--text);border:1px solid var(--border);padding:3px 8px;border-radius:5px;cursor:pointer;font-size:0.76rem}
.pd-mini-btn:hover{border-color:var(--accent)}
.pd-mini-btn.ok{border-color:var(--ok);color:#56d364}
.pd-mini-btn.warn{border-color:var(--warn);color:#e3b341}
.pd-mini-btn.bad{border-color:var(--bad);color:#ff7b72}
.pd-mini-btn.active{background:var(--accent);color:#0d1117;border-color:var(--accent);font-weight:700}
.pd-room-done-bar{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px;align-items:center;min-width:0;max-width:100%}
.pd-room-done-bar input{flex:1;min-width:130px;max-width:100%;padding:4px 8px;font-size:0.8rem}
.pd-draft-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:10px;margin-top:8px}
.pd-draft-grid>*{min-width:0}
@media(max-width:780px){.pd-draft-grid{grid-template-columns:minmax(0,1fr)}}
.pd-draft-box{background:#0d1117;border:1px solid var(--border);border-radius:8px;padding:8px;min-width:0}
.pd-draft-box textarea{min-height:92px;font-size:0.82rem;border:none;padding:4px 0;resize:vertical}
.pd-chip-strip{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.pd-chip{display:inline-flex;align-items:center;gap:6px;background:var(--card);border:1px solid var(--border);border-radius:14px;padding:3px 9px;font-size:0.78rem;max-width:100%;overflow-wrap:anywhere}
.pd-status-on_track{background:rgba(63,185,80,.18);color:#56d364;border:1px solid var(--ok)}
.pd-status-tight{background:rgba(210,153,34,.2);color:#e3b341;border:1px solid var(--warn)}
.pd-status-at_risk{background:rgba(248,81,73,.2);color:#ff7b72;border:1px solid var(--bad)}
.pd-status-flexible{background:#21262d;color:var(--muted);border:1px solid var(--border)}
/* Phase D.2 Mobile Touch Polish */
.pd-live-dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--ok);margin-right:4px;vertical-align:middle}
.pd-live-dot.paused{background:var(--warn)}
@media(max-width:640px){
  header{padding:10px 12px}
  main{padding:10px 10px 44px}
  .pd-mode-bar{position:static;top:auto;padding:6px 8px}
  .pd-mode-btn{padding:8px 10px;font-size:0.8rem;min-height:36px}
  .pd-mini-btn{padding:6px 10px;font-size:0.78rem;min-height:34px}
  .pd-tl-step{min-width:154px}
  .pd-room-done-bar,.pd-chip-bar{padding-left:0!important}
  input[type=text],input[type=search],select,textarea{font-size:16px!important;max-width:100%}
}

"""

PHASE_D_PANE_HTML = r"""
  <section id="pane-route" class="pane active">
    <!-- Phase E + HOT-20261215-011: Moment-Adaptive Action Cockpit -->
    <div id="pd-temporal-hero" class="pd-moment-hero">
      <div class="row" style="align-items:flex-start">
        <div style="flex:1;min-width:min(100%,240px)">
          <div>
            <span id="pd-temporal-badge" class="badge ok">🚀 FIELD COPILOT</span>
            <span id="pd-temporal-summary" style="margin-left:8px;font-size:0.88rem">Adaptive field assistant ready.</span>
          </div>
          <div id="pd-moment-ctas" class="pd-cta-row"></div>
          <div id="pd-right-now-strip" class="pd-right-now-strip"></div>
        </div>
        <div class="row" style="gap:6px">
          <span id="pd-commitments-pill" class="pill" style="cursor:pointer" onclick="pdSwitchMode('desk', true)">🤝 0 promises</span>
          <button class="pd-mini-btn ok" id="pd-autofollow-jump" style="display:none" onclick="pdJumpToLiveSite()" title="Jump immediately to your live arrival / active building">📍 Jump to Live Site</button>
          <button class="pd-mini-btn pd-pin-btn" id="pd-pin-view-btn" aria-pressed="false" onclick="pdTogglePinView()" title="Pin Current View so live arrivals won't switch tabs while you intentionally browse another site">📌 Pin Current View</button>
        </div>
      </div>
    </div>

    <div id="pd-weather-strip" class="pd-weather-strip" style="display:none"></div>

    <!-- 1. Zero-Scroll Field Mode Switcher + Breaks/Lunch Strip -->
    <div class="pd-mode-bar">
      <div class="pd-mode-tabs">
        <button class="pd-mode-btn active" id="pd-btn-vehicle" onclick="pdSwitchMode('vehicle')">🚗 Vehicle / Next <span class="pd-count-pill" id="pd-cnt-today">0</span></button>
        <button class="pd-mode-btn" id="pd-btn-onsite" onclick="pdSwitchMode('onsite')">🏫 On-Site (Rooms)</button>
        <button class="pd-mode-btn" id="pd-btn-desk" onclick="pdSwitchMode('desk')">💻 Desk / Notes <span class="pd-count-pill" id="pd-cnt-notes">0</span></button>
        <button class="pd-mode-btn" id="pd-btn-eod" onclick="pdSwitchMode('eod')">🌅 End of Day <span class="pd-count-pill" id="pd-cnt-overflow">0</span></button>
      </div>
      <div class="pd-break-strip">
        <span id="pd-sched-badge" class="badge pd-status-on_track">ON TRACK</span>
        <button class="pd-mini-btn" id="pd-brk-1" onclick="pdRouteAction('toggle_break','',{break_num:1})">☕ Brk 1</button>
        <button class="pd-mini-btn" id="pd-brk-2" onclick="pdRouteAction('toggle_break','',{break_num:2})">☕ Brk 2</button>
        <button class="pd-mini-btn" id="pd-lunch-btn" onclick="pdLunchPrompt()">🍽️ Lunch</button>
        <button class="pd-mini-btn" onclick="pdOpenSiteSwitchDrawer()" title="Quickly check in or switch to any of your 70 campuses">📍 Where Am I?</button>
        <button class="pd-mini-btn" id="pd-live-toggle" onclick="pdToggleAutoRefresh()" title="Live SSE auto-follow push (auto-pauses while typing or scrolling)"><span class="pd-live-dot" id="pd-live-dot"></span>Live SSE</button>
        <button class="pd-mini-btn" onclick="pdRouteAction('reset','')">Reset</button>
      </div>
    </div>

    <!-- Compact Route Brief & 70-Site Check-In Drawer -->
    <div class="pd-brief-compact" id="morning-brief-card">
      <div class="row">
        <div>
          <strong>7–4 Brief:</strong>
          <span id="morning-brief-summary" class="muted">Loading...</span>
        </div>
        <button class="pd-mini-btn" onclick="document.getElementById('pd-tools-drawer').open = !document.getElementById('pd-tools-drawer').open">+ Switch / Check-In Site (70)</button>
      </div>
      <details id="pd-tools-drawer" style="margin-top:4px">
        <summary class="muted" style="cursor:pointer;display:none">Tools</summary>
        <div id="phase-a-pills" class="pill-list" style="margin-top:6px"></div>
        <div class="pd-picker-row">
          <input type="text" id="pd-site-input" list="pd-all-sites-list" placeholder="Type any of your 70 campuses/facilities...">
          <datalist id="pd-all-sites-list"></datalist>
          <button class="pd-mini-btn" onclick="pdJumpPicker('inspect')">Open On-Site</button>
          <button class="pd-mini-btn ok" onclick="pdJumpPicker('set_current')">📍 Check In Here</button>
          <button class="pd-mini-btn" onclick="pdJumpPicker('heading_to')">🚗 Rolling Here</button>
          <button class="pd-mini-btn" onclick="pdJumpPicker('add_site')">+ Add Today</button>
          <button class="pd-mini-btn warn" onclick="pdJumpPicker('set_start')">Set Start #1</button>
        </div>
      </details>
    </div>

    <div id="pd-start-conflict-banner"></div>
    <div id="pd-start-provenance"></div>
    <div id="pd-tomorrow-banner"></div>
    <div id="pd-schedule-alerts"></div>
    <div id="pd-directive-banner"></div>

    <!-- MODE 1: VEHICLE / NEXT STOP -->
    <div id="pd-view-vehicle" class="pd-view active">
      <div id="pd-move-vs-stay-vehicle"></div>
      <div id="pd-before-leave"></div>
      <div id="pd-meetings-spotlight"></div>

      <div class="card" style="padding:10px 13px">
        <div class="row" style="margin-bottom:5px">
          <div>
            <strong>Today's Realistic Route (7:00 AM – 4:00 PM)</strong>
            <span id="pd-timeline-meta" class="muted" style="margin-left:8px"></span>
          </div>
          <div id="meetings-inline" class="pill-list" style="margin:0"></div>
        </div>
        <div id="pd-timeline" class="pd-timeline-wrap">
          <span class="muted">Loading timeline...</span>
        </div>
      </div>

      <div class="pd-grid-2">
        <div>
          <div id="pd-next-hero" class="pd-cockpit">
            <div class="muted">Loading next stop overview...</div>
          </div>
          <div class="card">
            <div class="row" style="margin-bottom:6px">
              <strong>Ordered Today Stops</strong>
              <span id="pd-planned-count" class="muted"></span>
            </div>
            <div id="pd-planned-list" class="muted">No active stops planned.</div>
          </div>
        </div>
        <div>
          <div class="card" id="pd-phone-support-card" style="display:none">
            <div class="row" style="margin-bottom:4px">
              <div>
                <strong>📞 Phone Support Rotation</strong>
                <span id="pd-phone-week-badge" class="badge P2" style="margin-left:4px"></span>
              </div>
              <div class="row" style="gap:4px">
                <select id="pd-phone-zone-select" style="font-size:0.75rem;padding:2px 6px;border-radius:6px;background:var(--card);color:var(--text);border:1px solid var(--border)" onchange="pdPhoneSetWeek(this.value)"></select>
              </div>
            </div>
            <div id="pd-phone-summary" class="muted" style="font-size:0.81rem"></div>
            <div id="pd-phone-grid" class="pd-phone-grid"></div>
            <div id="pd-phone-actions" class="row" style="margin-top:8px;gap:5px;justify-content:flex-start"></div>
          </div>
          <div class="card" id="pd-corridor-check-card" style="display:none">
            <div class="row" style="margin-bottom:4px">
              <strong>🧭 Corridor Morning Check &amp; Coverage</strong>
              <span id="pd-corridor-lead" class="badge P2" style="display:none"></span>
            </div>
            <div id="pd-corridor-summary" class="muted" style="font-size:0.83rem"></div>
            <div id="pd-teammate-cov" class="pill-list" style="margin-top:6px"></div>
          </div>
          <div class="card" id="pd-deliveries-card" style="display:none">
            <div class="row" style="margin-bottom:6px">
              <strong>📦 Staged Hub / SDS Deliveries</strong>
              <span id="pd-deliveries-count" class="muted"></span>
            </div>
            <div id="pd-deliveries-list"></div>
          </div>
          <div class="card">
            <div class="row" style="margin-bottom:6px">
              <strong>Corridor &amp; Emerging Radar</strong>
              <span id="pd-radar-count" class="muted"></span>
            </div>
            <div id="pd-radar-list" class="muted">All nearby corridor sites look covered.</div>
          </div>
          <div class="card" id="pd-general-comms-card" style="display:none">
            <details>
              <summary style="cursor:pointer;font-weight:700">
                General Team / Coordinator Asks (<span id="pd-general-comms-count">0</span>)
              </summary>
              <div id="pd-general-comms-list" style="margin-top:8px"></div>
            </details>
          </div>
        </div>
      </div>
    </div>

    <!-- MODE 2: ON-SITE (ROOM-BY-ROOM COCKPIT) -->
    <div id="pd-view-onsite" class="pd-view">
      <div class="card" style="padding:8px 12px;margin-bottom:10px">
        <div class="row">
          <div id="pd-onsite-switcher" class="pill-list" style="margin:0"></div>
          <span class="muted">Tap any building pill to switch cockpit</span>
        </div>
        <div id="pd-browsing-other-banner"></div>
      </div>
      <div id="pd-cockpit" class="pd-cockpit">
        <div class="muted">Loading On-Site Cockpit...</div>
      </div>
    </div>

    <!-- MODE 3: DESK / SIT-DOWN (PENDING NOTES QUEUE & FOLLOW-UPS) -->
    <div id="pd-view-desk" class="pd-view">
      <div class="card">
        <div class="row" style="margin-bottom:8px">
          <div>
            <strong>Pending Ticket Notes &amp; Closing Queue</strong>
            <span class="muted" style="margin-left:8px">Rooms marked done on-site or via Signal (<code>wd room-done &lt;id&gt; &lt;notes&gt;</code>)</span>
          </div>
          <div class="row" style="gap:6px">
            <span id="pd-desk-queue-meta" class="muted"></span>
            <button class="pd-mini-btn ok" id="pd-draft-all-btn" onclick="pdDraftAllPending(this)">✨ Draft All Pending</button>
          </div>
        </div>
        <details id="pd-voice-drawer" style="margin-bottom:10px;background:#0d1117;border:1px solid var(--border);border-radius:8px;padding:7px 10px">
          <summary style="cursor:pointer;font-size:0.84rem;font-weight:700">✍️ My Drafting Style &amp; Sign-Off <span class="muted" style="font-weight:400">(saved strictly locally in gitignored local_override.json)</span></summary>
          <div style="margin-top:8px;display:flex;flex-direction:column;gap:6px">
            <input type="text" id="pd-voice-style" placeholder="Style hint (e.g. concise, friendly, casual IT tech voice, bullet internal notes, ask for prep period if needed)...">
            <div class="row" style="gap:6px">
              <input type="text" id="pd-voice-sig" style="flex:1" placeholder="Optional staff reply sign-off (e.g. Thanks, Alex)">
              <button class="pd-mini-btn ok" onclick="pdSaveVoiceProfile(this)">Save Style Locally</button>
            </div>
          </div>
        </details>
        <div id="pd-desk-notes-list" class="muted">No rooms waiting for ticket notes right now.</div>
      </div>

      <div class="card">
        <div class="row" style="margin-bottom:8px">
          <div>
            <strong>🤝 Commitments &amp; Follow-Ups Ledger</strong>
            <span class="muted" style="margin-left:8px">Survives 7:00 PM daily wipe (<code>commitments_ledger.json</code>)</span>
          </div>
          <span id="pd-desk-commitments-meta" class="muted"></span>
        </div>
        <div class="pd-room-done-bar" style="margin-bottom:8px">
          <input type="text" id="pd-desk-promise-text" placeholder="Capture verbal/chat promise or follow-up (e.g. Bring spare USB-C dock next visit)...">
          <input type="text" id="pd-desk-promise-site" list="pd-all-sites-list" style="max-width:190px" placeholder="Site (optional)">
          <button class="pd-mini-btn ok" onclick="pdAddPromise('desk')">+ Add Promise</button>
        </div>
        <div id="pd-desk-promises-list" class="muted">No open verbal/chat promises recorded.</div>
      </div>

      <div class="pd-grid-2">
        <div class="card">
          <div class="row" style="margin-bottom:6px">
            <strong>⚡ Easy-Close &amp; Waiting-on-User Cadence</strong>
            <span id="pd-aging-count" class="muted"></span>
          </div>
          <div id="pd-aging-list" class="muted">No aging or ready-to-close tickets flagged.</div>
        </div>
        <div class="card">
          <div class="row" style="margin-bottom:6px">
            <strong>Open Teams / Coordinator Asks</strong>
            <span class="muted">Quick desk triage</span>
          </div>
          <div id="pd-desk-comms-list" class="muted">None open.</div>
        </div>
      </div>
    </div>

    <!-- MODE 4: END OF DAY / PLAN TOMORROW -->
    <div id="pd-view-eod" class="pd-view">
      <div id="pd-eod-reminders"></div>
      <div class="pd-grid-2">
        <div>
          <div class="card">
            <div class="row" style="margin-bottom:6px">
              <strong>Didn't Get To / Overflow Past 4:00 PM</strong>
              <span id="pd-overflow-meta" class="muted"></span>
            </div>
            <div id="pd-overflow-list" class="muted">Everything fits inside today's 7–4 schedule!</div>
          </div>
          <div class="card">
            <div class="row" style="margin-bottom:6px">
              <strong>Completed &amp; Skipped Today</strong>
              <span id="pd-completed-meta" class="muted"></span>
            </div>
            <div id="pd-completed-strip" class="pd-chip-strip"></div>
            <div id="pd-skipped-strip" class="pd-chip-strip"></div>
          </div>
        </div>
        <div>
          <div class="card" style="border-left:3px solid var(--ok)">
            <div class="row" style="margin-bottom:6px">
              <strong>Tomorrow's Pinned Plan</strong>
              <button class="pd-mini-btn bad" onclick="pdTomorrowAction('clear','')">Clear</button>
            </div>
            <div class="muted" style="margin-bottom:8px">Survives the 7:00 PM nightly wipe and seeds tomorrow's 6:00 AM brief &amp; Stop #1.</div>
            <div id="pd-tomorrow-plan" class="muted">No sites pinned for tomorrow yet.</div>
          </div>
          <div class="card">
            <div class="row" style="margin-bottom:6px">
              <strong>Missed / Unassigned Check Before Signing Off</strong>
            </div>
            <div id="pd-eod-radar-list" class="muted">None flagged.</div>
          </div>
        </div>
      </div>
    </div>

    <!-- Hidden backward-compat containers -->
    <div id="meetings-card" style="display:none"><span id="meetings-list"></span></div>
    <div id="route-adhoc-card" style="display:none"><div id="route-adhoc-list"></div></div>
    <div id="site-cards" style="display:none"></div>
  </section>
"""

PHASE_D_JS = r"""
<script>
window.__pdSelectedSite = '';
window.__pdMode = 'vehicle';
window.__pdModeUserPicked = false;
window.__pdViewPinned = (function() {
  try { return sessionStorage.getItem('pd_view_pinned') === '1'; } catch (e) { return false; }
})();
window.__pdLastMobilityKey = '';
window.__pdLastStateVersion = '';
window.__pdSse = null;
window.__pdSseConnected = false;
window.__pdLastInteractAt = 0;
window.__pdPendingPayload = null;
window.__pdPendingFlushTimer = null;
window.__pdPhoneSelectedDay = '';

function pdResolveSeasonSlug(serverSeason) {
  let ov = '';
  try { ov = localStorage.getItem('wp_season_override') || ''; } catch (e) {}
  if (ov === 'off') return 'off';
  if (['winter', 'spring', 'summer', 'autumn'].includes(ov)) return ov;
  if (serverSeason && ['winter', 'spring', 'summer', 'autumn'].includes(serverSeason)) return serverSeason;
  const m = new Date().getMonth() + 1;
  if (m === 12 || m <= 2) return 'winter';
  if (m <= 5) return 'spring';
  if (m <= 8) return 'summer';
  return 'autumn';
}

function pdApplySeasonOverlay(serverSeason) {
  let ov = '';
  try { ov = localStorage.getItem('wp_season_override') || ''; } catch (e) {}
  const slug = pdResolveSeasonSlug(serverSeason);
  const icons = { winter: '❄️', spring: '🌸', summer: '☀️', autumn: '🍂', off: '🚫' };
  const labels = { winter: 'Winter', spring: 'Spring', summer: 'Summer', autumn: 'Autumn', off: 'Off' };
  if (slug === 'off') {
    delete document.documentElement.dataset.season;
  } else {
    document.documentElement.dataset.season = slug;
  }
  const btn = document.getElementById('season-btn');
  if (btn) {
    const modeTag = ov ? (ov === 'off' ? 'Off' : labels[slug]) : ('Auto (' + labels[slug] + ')');
    btn.textContent = (icons[slug] || '❄️') + ' Season: ' + modeTag;
  }
  const bd = document.getElementById('pd-season-backdrop');
  if (bd && bd.dataset.renderedSeason !== slug) {
    bd.dataset.renderedSeason = slug;
    if (slug === 'off' || slug === 'summer') {
      bd.innerHTML = '';
    } else {
      const glyph = slug === 'winter' ? '❄' : (slug === 'spring' ? '🌸' : '🍂');
      const parts = [];
      for (let i = 0; i < 12; i++) {
        const left = ((i * 8.3 + (i % 3) * 2.5) % 96).toFixed(1);
        const dur = (14 + (i % 5) * 3.5).toFixed(1);
        const delay = (-(i * 1.9)).toFixed(1);
        parts.push(`<span class="pd-season-particle" style="left:${left}%;animation-duration:${dur}s;animation-delay:${delay}s">${glyph}</span>`);
      }
      bd.innerHTML = parts.join('');
    }
  }
}

function pdCycleSeason() {
  const order = ['', 'winter', 'spring', 'summer', 'autumn', 'off'];
  let cur = '';
  try { cur = localStorage.getItem('wp_season_override') || ''; } catch (e) {}
  const nxt = order[(order.indexOf(cur) + 1) % order.length];
  try { localStorage.setItem('wp_season_override', nxt); } catch (e) {}
  const srvSeason = (typeof STATE !== 'undefined' && STATE && STATE.phase_d && STATE.phase_d.season_info) ? STATE.phase_d.season_info.season : '';
  pdApplySeasonOverlay(srvSeason);
}

async function pdRefreshWeather() {
  try {
    await fetch('/api/weather?refresh=1');
    await loadState();
  } catch (e) {}
}

async function pdPhoneSetWeek(zoneName) {
  if (!zoneName) return;
  const res = await pdPostJson('/api/route/phone-support', { action: 'set_week', active_zone: zoneName });
  if (res && res.ok === false && res.error) { alert(res.error); return; }
  await loadState();
}

async function pdPhoneSetDay(dayKey, status, promptTeammate) {
  let assignee = '';
  if (promptTeammate) {
    const who = prompt('Who is covering phones on ' + dayKey + '? (Leave blank to mark Up in the Air):', '');
    if (who === null) return;
    assignee = who.trim();
    if (!assignee) status = 'up_in_air';
  }
  const res = await pdPostJson('/api/route/phone-support', { action: 'set_day', day: dayKey, status: status, assignee: assignee });
  if (res && res.ok === false && res.error) { alert(res.error); return; }
  await loadState();
}

async function pdAddMeetingPrompt() {
  const title = prompt('Meeting title (e.g., Team Potluck, All-Hands):', 'Team All-Hands');
  if (!title || !title.trim()) return;
  const timeStr = prompt('Start time (e.g., 9:00 AM):', '9:00 AM');
  if (timeStr === null) return;
  const when = prompt('Date (YYYY-MM-DD, or leave blank for today):', '');
  if (when === null) return;
  const loc = prompt('Campus / Location (e.g., Main Office, North High School):', 'Main Office - Tech Center');
  if (loc === null) return;
  const notes = prompt('Notes / What to bring (optional):', '');
  if (notes === null) return;
  const res = await pdPostJson('/api/route/meeting', {
    action: 'add',
    title: title.trim(),
    time: (timeStr || '9:00 AM').trim(),
    date: (when || '').trim(),
    location: (loc || '').trim(),
    notes: (notes || '').trim(),
    mandatory: true
  });
  if (res && res.ok === false && res.error) { alert(res.error); return; }
  await loadState();
}

async function pdDeleteMeeting(id) {
  await pdPostJson('/api/route/meeting', { action: 'delete', id: id });
  await loadState();
}

function pdAttr(s) {
  return String(s || '').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

function pdUpdatePinButton() {
  const btn = document.getElementById('pd-pin-view-btn');
  if (!btn) return;
  if (window.__pdViewPinned) {
    btn.className = 'pd-mini-btn pd-pin-btn pinned';
    btn.setAttribute('aria-pressed', 'true');
    btn.textContent = '📌 Current View Pinned';
  } else {
    btn.className = 'pd-mini-btn pd-pin-btn';
    btn.setAttribute('aria-pressed', 'false');
    btn.textContent = '📌 Pin Current View';
  }
}

function pdTogglePinView() {
  window.__pdViewPinned = !window.__pdViewPinned;
  try { sessionStorage.setItem('pd_view_pinned', window.__pdViewPinned ? '1' : '0'); } catch (e) {}
  pdUpdatePinButton();
  if (!window.__pdViewPinned) {
    window.__pdModeUserPicked = false;
    window.__pdLastMobilityKey = '';
    const jb = document.getElementById('pd-autofollow-jump');
    if (jb) jb.style.display = 'none';
  }
  if (typeof STATE !== 'undefined' && STATE) renderPhaseD(STATE);
}

function pdJumpToLiveSite() {
  window.__pdViewPinned = false;
  try { sessionStorage.setItem('pd_view_pinned', '0'); } catch (e) {}
  window.__pdModeUserPicked = false;
  window.__pdLastMobilityKey = '';
  pdUpdatePinButton();
  const jb = document.getElementById('pd-autofollow-jump');
  if (jb) jb.style.display = 'none';
  if (typeof STATE !== 'undefined' && STATE) renderPhaseD(STATE);
}

function pdOpenSiteSwitchDrawer() {
  const dr = document.getElementById('pd-tools-drawer');
  if (dr) dr.open = true;
  const inp = document.getElementById('pd-site-input');
  if (inp) { inp.focus(); inp.select(); }
}

function pdSwitchMode(mode, userClick) {
  window.__pdMode = mode || 'vehicle';
  if (userClick !== false) window.__pdModeUserPicked = true;
  ['vehicle', 'onsite', 'desk', 'eod'].forEach(m => {
    const v = document.getElementById('pd-view-' + m);
    const b = document.getElementById('pd-btn-' + m);
    if (v) v.className = 'pd-view' + (m === window.__pdMode ? ' active' : '');
    if (b) b.className = 'pd-mode-btn' + (m === window.__pdMode ? ' active' : '');
  });
}

function pdSelectSite(siteName, jumpToOnsite) {
  window.__pdSelectedSite = siteName || '';
  if (jumpToOnsite) pdSwitchMode('onsite', true);
  if (typeof STATE !== 'undefined' && STATE) renderPhaseD(STATE);
}

async function pdPostJson(url, payload) {
  const resp = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {})
  });
  return await resp.json();
}

async function pdRouteAction(action, site, extra) {
  const payload = Object.assign({ action: action, site: site || '' }, extra || {});
  const res = await pdPostJson('/api/route/override', payload);
  if (res && res.ok === false && res.error) { alert(res.error); return; }
  if (action === 'site_done' || action === 'skip' || action === 'reset') {
    window.__pdSelectedSite = '';
  } else if (action === 'set_start' || action === 'set_current' || action === 'add_site') {
    window.__pdSelectedSite = site || '';
  }
  await loadState();
}

async function pdTomorrowAction(action, site) {
  const res = await pdPostJson('/api/route/tomorrow', { action: action, site: site || '' });
  if (res && res.ok === false && res.error) { alert(res.error); return; }
  await loadState();
}

async function pdRoomDone(ticketId, site, room) {
  const inp = document.getElementById('pd-short-' + ticketId);
  const shorthand = inp ? inp.value.trim() : '';
  const res = await pdPostJson('/api/route/room-done', {
    ticket_id: ticketId,
    site: site || '',
    room: room || '',
    shorthand: shorthand,
    source: 'dashboard'
  });
  if (res && res.ok === false && res.error) { alert(res.error); return; }
  await loadState();
}

async function pdDraftRoomNotes(ticketId, btnEl) {
  const inp = document.getElementById('pd-desk-short-' + ticketId);
  const shorthand = inp ? inp.value.trim() : '';
  const orig = btnEl ? btnEl.textContent : '';
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = 'Drafting locally...'; }
  try {
    const res = await pdPostJson('/api/route/room-draft', { ticket_id: ticketId, shorthand: shorthand });
    if (res && res.ok === false) alert(res.error || 'Draft failed');
    await loadState();
  } finally {
    if (btnEl) { btnEl.disabled = false; btnEl.textContent = orig; }
  }
}

async function pdSaveVoiceProfile(btnEl) {
  const vs = (document.getElementById('pd-voice-style') || {}).value || '';
  const sg = (document.getElementById('pd-voice-sig') || {}).value || '';
  const orig = btnEl ? btnEl.textContent : '';
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = 'Saving...'; }
  try {
    await pdPostJson('/api/route/voice-style', { voice_style: vs.trim(), closing_signature: sg.trim() });
    if (btnEl) { btnEl.textContent = 'Saved!'; setTimeout(() => { btnEl.textContent = orig; }, 1200); }
    await loadState();
  } finally {
    if (btnEl) btnEl.disabled = false;
  }
}

async function pdDraftAllPending(btnEl) {
  const list = (STATE && STATE.phase_d && STATE.phase_d.pending_room_notes) || [];
  const need = list.filter(n => !n.internal_draft || !n.staff_draft);
  const targets = need.length ? need : list;
  if (!targets.length) { alert('No pending room notes to draft.'); return; }
  const orig = btnEl ? btnEl.textContent : '';
  if (btnEl) btnEl.disabled = true;
  try {
    for (let i = 0; i < targets.length; i++) {
      const n = targets[i];
      if (btnEl) btnEl.textContent = `Drafting ${i + 1}/${targets.length}...`;
      const inp = document.getElementById('pd-desk-short-' + n.ticket_id);
      const shorthand = inp ? inp.value.trim() : (n.shorthand || '');
      await pdPostJson('/api/route/room-draft', { ticket_id: n.ticket_id, shorthand: shorthand });
    }
    await loadState();
  } finally {
    if (btnEl) { btnEl.disabled = false; btnEl.textContent = orig; }
  }
}

window.__pdAutoRefreshOn = true;
function pdUpdateLiveStatusBadge() {
  const btn = document.getElementById('pd-live-toggle');
  if (!btn) return;
  if (!window.__pdAutoRefreshOn) {
    btn.innerHTML = '<span class="pd-live-dot paused" id="pd-live-dot"></span>Paused';
  } else if (window.__pdSseConnected) {
    btn.innerHTML = '<span class="pd-live-dot" id="pd-live-dot"></span>Live SSE';
  } else {
    btn.innerHTML = '<span class="pd-live-dot paused" id="pd-live-dot"></span>Poll 12s';
  }
}
function pdToggleAutoRefresh() {
  window.__pdAutoRefreshOn = !window.__pdAutoRefreshOn;
  if (window.__pdAutoRefreshOn) {
    pdConnectStream();
  } else if (window.__pdSse) {
    try { window.__pdSse.close(); } catch (e) {}
    window.__pdSse = null;
    window.__pdSseConnected = false;
  }
  pdUpdateLiveStatusBadge();
}

function pdHasUnsavedEdits() {
  const ae = document.activeElement;
  if (ae && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA' || ae.tagName === 'SELECT')) return true;
  const dirty = Array.from(document.querySelectorAll('#pane-route input[type="text"], #pane-route textarea'))
    .some(el => el.id !== 'pd-site-input' && el.value !== el.defaultValue);
  return dirty;
}

async function pdMarkRoomLogged(ticketId) {
  await pdPostJson('/api/route/room-logged', { ticket_id: ticketId, logged: true });
  await loadState();
}

async function pdCopyText(elId, btnEl) {
  const el = document.getElementById(elId);
  if (!el) return;
  try {
    await navigator.clipboard.writeText(el.value || el.textContent || '');
    if (btnEl) {
      const old = btnEl.textContent;
      btnEl.textContent = 'Copied!';
      setTimeout(() => { btnEl.textContent = old; }, 1200);
    }
  } catch (e) {
    el.select && el.select();
    document.execCommand('copy');
  }
}

async function pdPinPrompt(site, currentVal) {
  const t = prompt('Pin arrival / meetup time for ' + site + ' (e.g. 10:30 AM, blank to unpin):', currentVal || '10:00 AM');
  if (t === null) return;
  if (!t.trim()) await pdRouteAction('unpin_time', site);
  else await pdRouteAction('pin_time', site, { time: t.trim() });
}

async function pdLunchPrompt() {
  const wd = (STATE && STATE.phase_d && STATE.phase_d.workday) || {};
  const choice = prompt(
    'Lunch (1 hr, flexible 11:00 AM - 1:00 PM):\nType "done" to mark taken, "auto" for auto-slot, or a start time (e.g. 11:30 AM, 12:00 PM, 1:00 PM):',
    wd.lunch_taken ? 'auto' : (wd.lunch_start || '12:00 PM')
  );
  if (choice === null) return;
  const v = choice.trim().toLowerCase();
  if (v === 'done' || v === 'taken') {
    await pdRouteAction('set_lunch', '', { lunch_taken: true });
  } else if (v === 'auto' || !v) {
    await pdRouteAction('set_lunch', '', { lunch_start: 'auto', lunch_taken: false });
  } else {
    await pdRouteAction('set_lunch', '', { lunch_start: choice.trim(), lunch_taken: false });
  }
}

async function pdSaveNote(site) {
  const inp = document.getElementById('pd-checkin-note-input');
  if (!inp) return;
  await pdRouteAction('save_note', site, { note: inp.value.trim() });
}

async function pdAddPromise(origin, explicitSite) {
  const txtEl = document.getElementById(origin === 'onsite' ? 'pd-onsite-promise-input' : 'pd-desk-promise-text');
  const rmEl = document.getElementById('pd-onsite-promise-room');
  const trigEl = document.getElementById('pd-onsite-promise-trig');
  const siteEl = document.getElementById('pd-desk-promise-site');
  const summary = (txtEl && txtEl.value || '').trim();
  if (!summary) { alert('Enter a short hallway or follow-up promise first.'); return; }
  const site = explicitSite || (siteEl && siteEl.value.trim()) || '';
  const room = (origin === 'onsite' && rmEl) ? rmEl.value.trim() : '';
  const trigger = (origin === 'onsite' && trigEl) ? trigEl.value : 'desk_followup';
  const res = await pdPostJson('/api/commitments', {
    action: 'add',
    summary: summary,
    site: site,
    room: room,
    trigger: trigger,
    source: origin
  });
  if (res && res.ok === false && res.error) { alert(res.error); return; }
  if (txtEl) txtEl.value = '';
  if (rmEl) rmEl.value = '';
  await loadState();
}

async function pdCommitmentAction(action, id) {
  const res = await pdPostJson('/api/commitments', { action: action, id: id });
  if (res && res.ok === false && res.error) { alert(res.error); return; }
  await loadState();
}

async function pdJumpPicker(mode) {
  const inp = document.getElementById('pd-site-input');
  const site = (inp && inp.value || '').trim();
  if (!site) { alert('Select or type a school/facility first.'); return; }
  if (mode === 'inspect') {
    const exists = ((STATE && STATE.site_cards) || []).some(c => c.site.toLowerCase() === site.toLowerCase());
    if (!exists) await pdRouteAction('add_site', site);
    pdSelectSite(site, true);
    return;
  }
  await pdRouteAction(mode, site);
  if (mode === 'set_current') pdSwitchMode('onsite', true);
  else if (mode === 'heading_to') pdSwitchMode('vehicle', true);
  if (inp) inp.value = '';
}

function pdApplyShorthandChip(ticketId, label) {
  const inp = document.getElementById('pd-short-' + ticketId);
  if (!inp) return;
  const cur = (inp.value || '').trim();
  if (!cur) {
    inp.value = label;
  } else if (!cur.toLowerCase().includes(label.toLowerCase())) {
    inp.value = cur + ', ' + label.toLowerCase();
  }
  inp.focus();
}

async function pdRunMomentCta(action, site, url) {
  if (action === 'open_url' && url) {
    window.open(url, '_blank', 'noopener');
    return;
  }
  if (action === 'open_onsite') {
    pdSelectSite(site, true);
    return;
  }
  if (action === 'mode_desk') {
    pdSwitchMode('desk', true);
    return;
  }
  if (action === 'mode_eod') {
    pdSwitchMode('eod', true);
    return;
  }
  if (action === 'draft_all_pending') {
    pdSwitchMode('desk', true);
    const btn = document.getElementById('pd-draft-all-btn');
    if (btn) await pdDraftAllPending(btn);
    return;
  }
  if (action === 'set_current' || action === 'heading_to' || action === 'site_done' || action === 'clear_current') {
    await pdRouteAction(action, site || '');
    if (action === 'set_current') pdSwitchMode('onsite', false);
    else if (action === 'heading_to' || action === 'site_done' || action === 'clear_current') pdSwitchMode('vehicle', false);
  }
}

function pdRenderPrimeBadges(badges) {
  return (badges || []).map(b => {
    const isSec = b.indexOf('SECURITY') >= 0 || b.indexOf('MALWARE') >= 0;
    return `<span class="badge ${isSec ? 'pd-sec-badge' : 'pd-prime-badge'}">${isSec ? '🛡️ ' : '🎯 '}${esc(b)}</span>`;
  }).join(' ');
}

function pdRenderTicketRow(t, siteName) {
  const doneBadge = t.room_done
    ? '<span class="badge warn">ROOM DONE • NOTES QUEUED</span>'
    : (t.room_done_logged ? '<span class="badge ok">LOGGED</span>' : '');
  const primeBadge = t.prime_driver
    ? `<span class="badge ${t.prime_kind === 'security' ? 'pd-sec-badge' : 'pd-prime-badge'}">${t.prime_kind === 'security' ? '🛡️ ' : '🎯 '}${esc(t.prime_label)}</span>`
    : '';
  return `
    <div class="ticket-row ${t.checked ? 'done' : ''}" style="flex-direction:column;gap:4px">
      <div class="row" style="width:100%;align-items:flex-start;flex-wrap:nowrap">
        <input type="checkbox" ${t.checked ? 'checked' : ''} onchange="toggleItem('ticket:${pdAttr(t.id)}', this.checked)">
        <div style="flex:1;min-width:0">
          <div class="pill-list" style="margin:0 0 3px">
            <span class="badge ${esc(t.impact_tier)}">${esc(t.impact_tier)}</span>
            ${primeBadge}
            ${t.room_display ? `<span class="pd-room-badge">🚪 Rm ${esc(t.room_display)}</span>` : ''}
            ${t.affected_staff_display ? `<span class="pd-staff-badge">👤 ${esc(t.affected_staff_display)}</span>` : ''}
            ${t.outlook_reply_ping ? '<span class="badge P1">REPLY</span>' : ''}
            ${t.deprioritized ? '<span class="badge pd-status-flexible">BATCH CB</span>' : ''}
            ${doneBadge}
          </div>
          <div>
            ${t.url ? `<a href="${esc(t.url)}" target="_blank"><strong>#${esc(t.id)}</strong></a>` : `<strong>#${esc(t.id)}</strong>`}
            <span>${esc(t.subject_display)}</span>
          </div>
          <div class="muted">${esc(t.status)} • ${esc(t.assignee)}${t.days_waiting ? ' • ' + t.days_waiting + 'd waiting' : ''} • ${esc((t.impact_reasons || []).join(', '))}</div>
        </div>
        <button class="btn" style="flex-shrink:0" onclick="jumpDraft('${pdAttr(t.id)}')">Draft</button>
      </div>
      ${!t.checked ? `
      <div class="pd-room-done-bar" style="padding-left:28px">
        <input type="text" id="pd-short-${pdAttr(t.id)}" value="${pdAttr(t.room_shorthand || '')}" placeholder="Quick hallway shorthand (e.g. swapped HDMI, tested cast, all set)...">
        <button class="pd-mini-btn ok" data-tid="${pdAttr(t.id)}" data-site="${pdAttr(siteName)}" data-room="${pdAttr(t.room_display || '')}" onclick="pdRoomDone(this.dataset.tid, this.dataset.site, this.dataset.room)">${t.room_done ? 'Update Shorthand' : '✓ Room Done (Queue Notes)'}</button>
      </div>
      <div class="pd-chip-bar">
        ${['Tested & working', 'Replaced cable/dock', 'Rebooted/reconnected', 'Swapped loaner', 'User confirmed — close'].map(lbl =>
          `<button type="button" class="pd-chip-btn" data-tid="${pdAttr(t.id)}" data-lbl="${pdAttr(lbl)}" onclick="pdApplyShorthandChip(this.dataset.tid, this.dataset.lbl)">+ ${esc(lbl)}</button>`
        ).join('')}
      </div>` : ''}
    </div>`;
}

function renderPhaseD(data) {
  const pd = (data && data.phase_d) || {};
  const cards = (data && data.site_cards) || [];
  const todayCards = cards.filter(c => c.has_active_work && !c.overflow_tomorrow);
  const bySite = {};
  cards.forEach(c => { bySite[c.site] = c; });

  // Adaptive Temporal Copilot Auto-Follow & Moment-Actionable Hero (Approved Option A + Milestone L + HOT-20261215-011)
  const tc = pd.temporal_copilot || {};
  const mc = pd.moment_cockpit || {};
  const cmt = pd.commitments || {};
  const mvs = pd.move_vs_stay || {};
  const ltMob = pd.live_teams_location || {};
  const heroBox = document.getElementById('pd-temporal-hero');
  if (heroBox) {
    heroBox.className = 'pd-moment-hero' + (tc.phase ? ' phase-' + tc.phase : '');
  }
  const tBadge = document.getElementById('pd-temporal-badge');
  const tSum = document.getElementById('pd-temporal-summary');
  const cPill = document.getElementById('pd-commitments-pill');
  const mCtas = document.getElementById('pd-moment-ctas');
  const rNow = document.getElementById('pd-right-now-strip');
  const seaInf = pd.season_info || {};
  pdApplySeasonOverlay(seaInf.season || '');

  // Weather & Rain-Jacket Advisory Strip
  const wBox = document.getElementById('pd-weather-strip');
  const wObj = pd.weather_overlay || {};
  if (wBox) {
    if (wObj.available) {
      const needJacket = ['start_of_day', 'later_on', 'all_day'].includes(wObj.rain_jacket_timing);
      wBox.style.display = 'flex';
      wBox.className = 'pd-weather-strip' + (needJacket ? ' jacket-urgent' : '');
      const winsHtml = (wObj.windows || []).map(w =>
        `<span class="pd-weather-win ${w.rain_likely ? 'rain' : ''}">${esc(w.icon || '🌤️')} <strong>${esc((w.label || '').split(' ')[0])}:</strong> ${esc(w.temp_range)} (${w.max_prob || 0}%)</span>`
      ).join('');
      wBox.innerHTML = `
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center">
          <span class="badge ${needJacket ? 'warn' : 'ok'}">${esc(wObj.current_icon || '🌤️')} ${wObj.current_temp_f ?? '--'}°F ${esc(wObj.current_condition || '')} (H:${wObj.high_f ?? '--'}° / L:${wObj.low_f ?? '--'}°)</span>
          <strong>${esc(wObj.jacket_summary || '')}</strong>
          ${wObj.layer_advisory ? `<span class="muted">${esc(wObj.layer_advisory)}</span>` : ''}
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:5px;align-items:center">
          ${winsHtml}
          <button type="button" class="pd-mini-btn" onclick="pdRefreshWeather()" title="Refresh hourly forecast">↻</button>
        </div>`;
    } else {
      wBox.style.display = 'flex';
      wBox.className = 'pd-weather-strip';
      wBox.innerHTML = `
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center">
          <span class="badge P2">${esc(seaInf.icon || '🌤️')} ${esc(seaInf.label || 'Seasonal Mode')}</span>
          <span class="muted">${esc(wObj.jacket_summary || 'Forecast not fetched yet — tap Sync Weather for rain-jacket & hourly planning.')}</span>
        </div>
        <button type="button" class="pd-mini-btn" onclick="pdRefreshWeather()">🌤️ Sync Weather</button>`;
    }
  }
  if (tBadge && tc.label) tBadge.textContent = tc.label;
  if (tSum && tc.summary) tSum.textContent = tc.summary;
  if (mCtas) {
    const ctas = mc.ctas || [];
    mCtas.innerHTML = ctas.map(btn => {
      const cls = btn.style === 'primary' ? 'btn primary' : (btn.style === 'ok' ? 'pd-mini-btn ok' : (btn.style === 'warn' ? 'pd-mini-btn warn' : 'pd-mini-btn'));
      return `<button type="button" class="${cls}" style="padding:5px 10px;font-size:0.8rem" data-act="${pdAttr(btn.action||'')}" data-site="${pdAttr(btn.site||'')}" data-url="${pdAttr(btn.url||'')}" onclick="pdRunMomentCta(this.dataset.act, this.dataset.site, this.dataset.url)">${esc(btn.label)}</button>`;
    }).join('');
  }
  if (rNow) {
    const nowItems = mc.right_now || [];
    rNow.innerHTML = nowItems.map(it =>
      `<span class="pd-now-pill kind-${esc(it.kind || 'info')}">${esc(it.text)}</span>`
    ).join('');
  }
  if (cPill) {
    const pCnt = cmt.open_count || 0;
    const ecCnt = (cmt.easy_close || []).length;
    cPill.textContent = `🤝 ${pCnt} promise(s) • ⚡ ${ecCnt} easy-close`;
  }
  pdUpdatePinButton();

  // Dynamic Mobility Auto-Follow: automatically track geofence arrivals, departures & live Teams pivots unless view is pinned
  const mobKey = [
    pd.current_site || '',
    tc.phase || '',
    pd.active_site || '',
    ltMob.site || '',
    ltMob.mobility_kind || ''
  ].join('|');
  const mobChanged = (window.__pdLastMobilityKey !== '' && mobKey !== window.__pdLastMobilityKey);
  const firstMobilityInit = (window.__pdLastMobilityKey === '');
  const jumpBtn = document.getElementById('pd-autofollow-jump');

  if ((firstMobilityInit || mobChanged) && !window.__pdViewPinned) {
    if (pd.active_site && bySite[pd.active_site]) {
      window.__pdSelectedSite = pd.active_site;
    }
    if (tc.recommended_mode && (firstMobilityInit || mobChanged || !window.__pdModeUserPicked)) {
      pdSwitchMode(tc.recommended_mode, false);
      window.__pdModeUserPicked = false;
    }
    if (jumpBtn) jumpBtn.style.display = 'none';
  } else if (mobChanged && window.__pdViewPinned && jumpBtn && pd.active_site) {
    jumpBtn.textContent = `📍 Live @ ${pd.active_site} — Jump`;
    jumpBtn.style.display = 'inline-block';
  } else if (!window.__pdModeUserPicked && !window.__pdViewPinned && tc.recommended_mode) {
    pdSwitchMode(tc.recommended_mode, false);
  }
  window.__pdLastMobilityKey = mobKey;

  // Mode tab badges & Breaks/Lunch status
  const cntToday = document.getElementById('pd-cnt-today');
  const cntNotes = document.getElementById('pd-cnt-notes');
  const cntOver = document.getElementById('pd-cnt-overflow');
  if (cntToday) cntToday.textContent = String(todayCards.length);
  if (cntNotes) cntNotes.textContent = String((pd.pending_room_notes || []).length);
  if (cntOver) cntOver.textContent = String((pd.overflow_sites || []).length);

  const wd = pd.workday || {};
  const brks = wd.breaks_taken || [];
  const b1 = document.getElementById('pd-brk-1');
  const b2 = document.getElementById('pd-brk-2');
  const lb = document.getElementById('pd-lunch-btn');
  if (b1) { b1.className = 'pd-mini-btn' + (brks.includes(1) ? ' ok' : ''); b1.textContent = brks.includes(1) ? '✓ Brk 1' : '☕ Brk 1'; }
  if (b2) { b2.className = 'pd-mini-btn' + (brks.includes(2) ? ' ok' : ''); b2.textContent = brks.includes(2) ? '✓ Brk 2' : '☕ Brk 2'; }
  if (lb) {
    lb.className = 'pd-mini-btn' + (wd.lunch_taken ? ' ok' : '');
    const slotTxt = wd.lunch_slot ? wd.lunch_slot.eta_arrive_label : (wd.lunch_start !== 'auto' ? wd.lunch_start : '11–1');
    lb.textContent = wd.lunch_taken ? '✓ Lunch Taken' : ('🍽️ Lunch ' + slotTxt);
  }

  // 70-site picker datalist
  const dl = document.getElementById('pd-all-sites-list');
  if (dl && (pd.all_sites_picker || []).length) {
    dl.innerHTML = pd.all_sites_picker.map(s =>
      `<option value="${pdAttr(s.site)}">${esc(s.zone || '')}${s.open_count ? ' (' + s.open_count + ' open)' : ''}</option>`
    ).join('');
  }

  // Schedule health badge & inline meetups
  const schedStatus = pd.overall_schedule_status || 'on_track';
  const sBadge = document.getElementById('pd-sched-badge');
  if (sBadge) {
    const labels = { on_track: 'ON TRACK', tight: 'TIGHT', at_risk: 'AT RISK' };
    sBadge.className = 'badge pd-status-' + schedStatus;
    sBadge.textContent = labels[schedStatus] || 'ON TRACK';
  }
  const mInline = document.getElementById('meetings-inline');
  if (mInline) {
    const mList = pd.meetups || [];
    mInline.innerHTML = mList.length
      ? mList.map(m => `<span class="pill" style="cursor:pointer" data-site="${pdAttr(m.site)}" onclick="pdSelectSite(this.dataset.site, true)">🕒 ${esc(m.time_label)} @ ${esc(m.site)}</span>`).join('')
      : '<span class="muted">No timed campus meetups</span>';
  }

  // Start-Location Obligation Conflict Alert (ONLY shown when actual arrival conflicts with a meeting, directive, or planned meetup!)
  const confBox = document.getElementById('pd-start-conflict-banner');
  if (confBox) {
    const sc = pd.start_location_conflict;
    if (sc && sc.active) {
      confBox.innerHTML = `
        <div class="pd-alert-banner" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between">
          <div>
            <span class="badge P0">${esc(sc.badge || '⚠️ START CONFLICT')}</span>
            <strong style="margin-left:6px">${esc(sc.message || '')}</strong>
          </div>
          <div class="row" style="gap:6px">
            ${sc.maps_url ? `<a class="pd-mini-btn warn" href="${esc(sc.maps_url)}" target="_blank">🗺️ Navigate to ${esc(sc.expected_site)}</a>` : ''}
            <button class="pd-mini-btn" data-site="${pdAttr(sc.expected_site)}" onclick="pdRouteAction('set_start', this.dataset.site)">Switch to ${esc(sc.expected_site)}</button>
            <button class="pd-mini-btn ok" data-ckey="${pdAttr(sc.conflict_key || '')}" onclick="pdRouteAction('dismiss_start_conflict', '', {conflict_key: this.dataset.ckey})">✓ Staying Here</button>
          </div>
        </div>`;
    } else {
      confBox.innerHTML = '';
    }
  }

  // Plain-English "Why This Start" Provenance Strip + Travel & Traffic Analysis
  const provBox = document.getElementById('pd-start-provenance');
  if (provBox) {
    const sp = pd.start_provenance || {};
    const tb = pd.start_travel_brief || {};
    const patProf = (pd.likely_start_forecast && pd.likely_start_forecast.pattern_profile) || {};
    if (sp && sp.site && sp.detail) {
      const stripCls = sp.source_kind === 'geofence_arrival' ? 'geofence' : (sp.source_kind === 'ticket_implied' ? 'forecast' : '');
      const badgeCls = sp.source_kind === 'geofence_arrival' ? 'ok' : (sp.source_kind === 'geofence_conflict' ? 'P0' : 'P2');
      const altPills = (sp.alternates || []).slice(0, 2).map(alt =>
        `<button class="pd-mini-btn" data-site="${pdAttr(alt)}" onclick="pdRouteAction('set_start', this.dataset.site)" title="Switch start site to ${pdAttr(alt)}">↳ ${esc(alt)}</button>`
      ).join('');
      const trafficHtml = (tb && tb.site) ? `
        <div style="margin-top:4px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:0.8rem">
          <span class="pd-traffic-pill ${esc(tb.traffic_level || 'light')}">🚗 ${esc(tb.summary_text || '')}</span>
          <span class="muted">${esc(tb.traffic_note || '')}${patProf.plan_accuracy_pct != null ? ' • Plan-to-actual match: ' + patProf.plan_accuracy_pct + '%' : ''}</span>
        </div>` : '';
      provBox.innerHTML = `
        <div class="pd-provenance-strip ${stripCls}">
          <div style="flex:1;min-width:220px">
            <div>
              <strong>Why This Start:</strong>
              <span class="badge ${badgeCls}" style="margin-left:6px">${esc(sp.badge || 'START')}</span>
              <span style="margin-left:6px">${esc(sp.detail)}</span>
            </div>
            ${trafficHtml}
          </div>
          <div class="row" style="gap:6px">
            ${sp.source_kind === 'ticket_implied' ? `<button class="pd-mini-btn ok" data-site="${pdAttr(sp.site)}" onclick="pdRouteAction('confirm_likely_start', this.dataset.site)">✓ Confirm</button>` : ''}
            ${altPills}
            <button class="pd-mini-btn" onclick="pdOpenSiteSwitchDrawer()">Switch Site</button>
          </div>
        </div>`;
    } else {
      provBox.innerHTML = '';
    }
  }

  // Persistent Tomorrow Start Banner (surfaces "start at X tomorrow" right on Overview)
  const tmwBox = document.getElementById('pd-tomorrow-banner');
  if (tmwBox) {
    const tp = pd.tomorrow_plan || {};
    if (tp.start_site) {
      const srcTxt = tp.start_source === 'teams_tomorrow' ? 'from your Teams chat' : 'pinned plan';
      tmwBox.innerHTML = `
        <div class="pd-alert-banner info" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;padding:7px 12px">
          <div>
            <span class="badge P2">🌅 TOMORROW (${esc(tp.target_date || '')})</span>
            <strong style="margin-left:6px">Planned Start: ${esc(tp.start_site)}</strong>
            <span class="muted" style="margin-left:6px">(${esc(srcTxt)})${tp.start_note ? ' — ' + esc(tp.start_note) : ''}</span>
          </div>
          <div class="row" style="gap:5px">
            <button class="pd-mini-btn" onclick="pdSwitchMode('eod', true)">Edit Tomorrow Plan</button>
          </div>
        </div>`;
    } else {
      tmwBox.innerHTML = '';
    }
  }

  // Schedule risk alert banner
  const alertBox = document.getElementById('pd-schedule-alerts');
  if (alertBox) {
    const alerts = pd.schedule_alerts || [];
    alertBox.innerHTML = alerts.map(a => `
      <div class="pd-alert-banner ${a.status === 'tight' ? 'tight' : ''}">
        <div class="row">
          <div><strong>${a.status === 'at_risk' ? '⚠️ ' : '⏱️ '}${esc(a.message)}</strong></div>
          <div class="row" style="gap:6px">
            <button class="pd-mini-btn warn" data-site="${pdAttr(a.site)}" onclick="pdRouteAction('bump_next', this.dataset.site)">Move Next</button>
            <button class="pd-mini-btn" data-site="${pdAttr(a.site)}" onclick="pdSelectSite(this.dataset.site, true)">Open On-Site</button>
          </div>
        </div>
      </div>`).join('');
  }

  // Group / Relayed Directive Start Provenance Confirm/Override Banner
  const dirBox = document.getElementById('pd-directive-banner');
  if (dirBox) {
    const sa = pd.start_anchor;
    if (sa && sa.intent === 'group_or_relayed_directive' && sa.needs_confirmation) {
      dirBox.innerHTML = `
        <div class="pd-alert-banner info" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between">
          <div>
            <span class="badge P2">${esc(sa.provenance_badge || 'Group / Coordinator Directive')}</span>
            <strong style="margin-left:6px">Start @ ${esc(sa.site)}?</strong>
            <span class="muted" style="margin-left:6px">${esc(sa.reason || '')}</span>
          </div>
          <div class="row" style="gap:6px">
            <button class="pd-mini-btn ok" data-site="${pdAttr(sa.site)}" onclick="pdRouteAction('confirm_directive_start', this.dataset.site)">✓ Confirm Start</button>
            <button class="pd-mini-btn warn" data-site="${pdAttr(sa.site)}" onclick="pdRouteAction('dismiss_directive_start', this.dataset.site)">✕ Override</button>
          </div>
        </div>`;
    } else {
      dirBox.innerHTML = '';
    }
  }

  // Selected site for On-Site cockpit
  let selSite = window.__pdSelectedSite;
  if (!selSite || !bySite[selSite]) {
    selSite = pd.active_site || (todayCards[0] ? todayCards[0].site : (cards[0] ? cards[0].site : ''));
    window.__pdSelectedSite = selSite;
  }

  // ===== MODE 1: VEHICLE / NEXT =====
  const mvsVehBox = document.getElementById('pd-move-vs-stay-vehicle');
  if (mvsVehBox) {
    if (mvs && mvs.decision && mvs.decision !== 'idle' && (tc.phase === 'between_stops_move_vs_stay' || pd.on_site_geofence)) {
      const mvsCls = (mvs.decision === 'roll_now' && String(mvs.badge || '').indexOf('🔴') >= 0) ? '' : (mvs.decision === 'finish_one_then_roll' ? 'tight' : 'info');
      const mvsBdg = mvs.decision === 'stay_and_clear' ? 'ok' : (mvs.decision === 'finish_one_then_roll' ? 'warn' : 'P2');
      mvsVehBox.innerHTML = `
        <div class="pd-alert-banner ${mvsCls}">
          <div class="row">
            <div><span class="badge ${mvsBdg}">${esc(mvs.badge)}</span> <span style="margin-left:6px;font-size:0.86rem">${esc(mvs.headline)}</span></div>
            ${mvs.next_site ? `<button class="pd-mini-btn" data-site="${pdAttr(mvs.next_site)}" onclick="pdSelectSite(this.dataset.site, true)">Open ${esc(mvs.next_site)} →</button>` : ''}
          </div>
        </div>`;
    } else {
      mvsVehBox.innerHTML = '';
    }
  }

  const blBox = document.getElementById('pd-before-leave');
  if (blBox) {
    const bl = pd.before_leave_alerts || [];
    blBox.innerHTML = bl.length ? `
      <div class="pd-alert-banner info">
        <strong>Before You Roll Out:</strong>
        ${bl.map(x => `<div style="margin-top:3px;font-size:0.86rem">• ${esc(x.message)}</div>`).join('')}
      </div>` : '';
  }

  // Mandatory & Featured Seasonal Meetings Spotlight (WOW / Winter Potluck / All-Hands)
  const spotBox = document.getElementById('pd-meetings-spotlight');
  if (spotBox) {
    const emList = pd.enriched_meetings || [];
    const featured = emList.filter(m => m.is_mandatory || m.is_potluck);
    const winterPotluckSvg = `<svg viewBox="0 0 80 80" width="68" height="68" aria-hidden="true">
      <circle cx="40" cy="40" r="36" fill="rgba(56,189,248,0.12)" stroke="rgba(125,211,252,0.35)" stroke-width="1.5"/>
      <polygon points="22,48 31,26 40,48" fill="#10b981" opacity="0.85"/>
      <polygon points="40,50 51,22 62,50" fill="#059669" opacity="0.9"/>
      <rect x="24" y="47" width="32" height="16" rx="5" fill="#d97706" stroke="#fde68a" stroke-width="1.5"/>
      <path d="M22 47 H58" stroke="#fef3c7" stroke-width="2.5" stroke-linecap="round"/>
      <path d="M33 40 Q35 35 33 31 M41 39 Q43 34 41 30 M48 40 Q50 35 48 31" fill="none" stroke="#bae6fd" stroke-width="1.8" stroke-linecap="round"/>
      <text x="14" y="22" fill="#e0f2fe" font-size="11">❄</text>
      <text x="58" y="20" fill="#e0f2fe" font-size="10">❄</text>
    </svg>`;
    const mandatorySvg = `<svg viewBox="0 0 80 80" width="68" height="68" aria-hidden="true">
      <circle cx="40" cy="40" r="36" fill="rgba(167,139,250,0.14)" stroke="rgba(167,139,250,0.45)" stroke-width="1.5"/>
      <rect x="18" y="24" width="44" height="36" rx="6" fill="#1e293b" stroke="#a78bfa" stroke-width="2"/>
      <path d="M18 34 H62 M30 19 V27 M50 19 V27" stroke="#c4b5fd" stroke-width="2.5" stroke-linecap="round"/>
      <circle cx="40" cy="47" r="7" fill="#f59e0b"/>
    </svg>`;
    if (featured.length) {
      spotBox.innerHTML = featured.map(m => {
        const svgArt = m.is_potluck ? winterPotluckSvg : mandatorySvg;
        const travelTxt = m.drive_from_start_mins === 0
          ? `📍 Right at your start (${m.start_site})`
          : (m.drive_from_start_mins != null
            ? `🚗 ~${m.drive_from_start_mins}m from ${m.start_site}${m.leave_start_by_label ? ' • Leave by ' + m.leave_start_by_label : ''}`
            : '');
        return `
          <div class="pd-potluck-card ${esc(m.theme_kind || '')}">
            <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">
              <div class="pd-potluck-art">${svgArt}</div>
              <div style="flex:1;min-width:220px">
                <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px">
                  <span class="badge ${m.is_potluck ? 'P2' : 'warn'}">${esc(m.theme_badge || 'MANDATORY')}</span>
                  ${m.countdown ? `<span class="badge ok">${esc(m.countdown)}</span>` : ''}
                  <span class="pill">🕒 ${esc(m.time || '')}${m.site ? ' @ ' + esc(m.site) : (m.location ? ' @ ' + esc(m.location) : '')}</span>
                </div>
                <div style="font-size:1.03rem;font-weight:800">${esc(m.title)}</div>
                <div class="muted" style="margin-top:3px">
                  ${travelTxt ? `<span>${esc(travelTxt)}</span>` : ''}
                  ${m.notes ? ` • 🍲 <strong>Note:</strong> ${esc(m.notes)}` : ''}
                </div>
              </div>
              <div class="row" style="gap:5px">
                ${m.site ? `<button type="button" class="pd-mini-btn" data-site="${pdAttr(m.site)}" onclick="pdSelectSite(this.dataset.site, true)">Open Site</button>` : ''}
                ${String(m.id || '').startsWith('upm-') ? `<button type="button" class="pd-mini-btn bad" data-mid="${pdAttr(m.id)}" onclick="pdDeleteMeeting(this.dataset.mid)">×</button>` : ''}
              </div>
            </div>
          </div>`;
      }).join('') + `<div style="text-align:right;margin:-6px 0 8px"><button type="button" class="pd-mini-btn" onclick="pdAddMeetingPrompt()">+ Pin Upcoming Meeting / Potluck</button></div>`;
    } else {
      spotBox.innerHTML = `<div style="display:flex;justify-content:flex-end;margin-bottom:6px"><button type="button" class="pd-mini-btn" onclick="pdAddMeetingPrompt()">+ Pin WOW / Mandatory Meeting</button></div>`;
    }
  }

  const tlEl = document.getElementById('pd-timeline');
  const tlMeta = document.getElementById('pd-timeline-meta');
  const tl = pd.timeline || [];
  const stopItems = tl.filter(x => x.kind !== 'lunch');
  if (tlMeta) {
    const totalStay = stopItems.reduce((a, s) => a + (s.stay_mins || 0), 0);
    const totalDrive = stopItems.reduce((a, s) => a + (s.drive_from_prev_mins || 0), 0);
    const ovCnt = (pd.overflow_sites || []).length;
    tlMeta.textContent = `${stopItems.length} stop(s) today • ~${totalStay}m site • ~${totalDrive}m drive${ovCnt ? ' • ' + ovCnt + ' deferred past 4 PM' : ''}`;
  }
  if (tlEl) {
    if (!tl.length) {
      tlEl.innerHTML = '<div class="muted">No active stops queued.</div>';
    } else {
      tlEl.innerHTML = tl.map((s, idx) => {
        if (s.kind === 'lunch') {
          return `<div class="pd-tl-arrow">→</div>
            <div class="pd-tl-step lunch" onclick="pdLunchPrompt()">
              <span class="badge" style="background:rgba(163,113,247,.2);color:#d2a8ff;border:1px solid #a371f7">🍽️ LUNCH</span>
              <div style="font-weight:700;margin-top:4px;font-size:0.86rem">${esc(s.eta_arrive_label)} – ${esc(s.eta_depart_label)}</div>
              <div class="muted">1 hr flexible (11–1)</div>
            </div>`;
        }
        const arrow = idx > 0
          ? `<div class="pd-tl-arrow" title="${pdAttr(s.traffic_note || '')}"><div>🚗 ${s.drive_from_prev_mins}m${s.traffic_delay_mins ? ' (+' + s.traffic_delay_mins + 'm)' : ''}</div><div>${s.distance_from_prev_mi != null ? s.distance_from_prev_mi + ' mi' : ''}</div><div>→</div></div>`
          : '';
        const cls = [
          'pd-tl-step',
          s.site === selSite ? 'selected' : '',
          s.is_current_site ? 'onsite' : '',
          s.security_count ? 'security' : '',
          s.schedule_status === 'at_risk' ? 'at_risk' : (s.schedule_status === 'tight' ? 'tight' : '')
        ].filter(Boolean).join(' ');
        const tag = s.is_current_site
          ? '<span class="badge ok">ON SITE</span>'
          : (s.is_start_anchor ? '<span class="badge P2">START</span>' : `<span class="badge pd-status-flexible">#${s.stop_number}</span>`);
        const wChip = s.weather_icon ? `<span class="muted" style="font-size:0.74rem;margin-left:auto">${esc(s.weather_icon)} ${s.weather_rain_prob != null ? s.weather_rain_prob + '%' : ''}</span>` : '';
        const primeHtml = (s.prime_badges || []).length ? `<div style="margin-top:4px">${pdRenderPrimeBadges(s.prime_badges.slice(0,2))}</div>` : '';
        return `${arrow}
          <div class="${cls}" data-site="${pdAttr(s.site)}" onclick="pdSelectSite(this.dataset.site, true)">
            <div class="row" style="gap:4px">${tag}<span class="muted">${esc(s.eta_arrive_label)}–${esc(s.eta_depart_label)}</span>${wChip}</div>
            <div style="font-weight:700;margin-top:4px;font-size:0.88rem">${esc(s.site)}</div>
            <div class="muted" style="margin-top:2px">~${s.stay_mins}m • ${s.open_count} open</div>
            ${primeHtml}
          </div>`;
      }).join('');
    }
  }

  // Heading Next Hero Card
  const hero = document.getElementById('pd-next-hero');
  const nextSiteName = pd.next_site || (todayCards[0] ? todayCards[0].site : '');
  const nextCard = nextSiteName ? bySite[nextSiteName] : null;
  if (hero) {
    if (!nextCard) {
      hero.innerHTML = '<div class="muted">No remaining stops queued for today. Check End of Day tab to plan tomorrow.</div>';
    } else {
      const primeTix = (nextCard.tickets || []).filter(t => !t.checked && t.prime_driver);
      hero.innerHTML = `
        <div class="row" style="align-items:flex-start">
          <div>
            <span class="badge P2">${pd.on_site_geofence ? 'HEADING NEXT' : 'STOP #1 TARGET'}</span>
            ${nextCard.drive_from_prev_mins ? `<span class="pill">🚗 ~${nextCard.drive_from_prev_mins}m (${nextCard.distance_from_prev_mi ?? '?'} mi)</span>` : ''}
            <span class="pill">ETA ${esc(nextCard.eta_arrive_label || 'Now')} (~${nextCard.stay_mins}m)</span>
            <h2 style="margin:6px 0 2px;font-size:1.18rem">${esc(nextCard.site)}</h2>
            <div class="muted">${esc(nextCard.address || '')} • ${nextCard.open_count} open ticket(s)</div>
          </div>
          <div class="row" style="gap:6px">
            ${nextCard.site_maps_url ? `<a class="btn primary" href="${esc(nextCard.site_maps_url)}" target="_blank">Navigate</a>` : ''}
            <button class="btn" data-site="${pdAttr(nextCard.site)}" onclick="pdSelectSite(this.dataset.site, true)">Open Rooms →</button>
          </div>
        </div>
        ${(nextCard.prime_badges || []).length ? `<div class="pill-list" style="margin-top:8px">${pdRenderPrimeBadges(nextCard.prime_badges)}</div>` : ''}
        ${primeTix.length ? `
          <div class="pd-prime-box" style="margin-top:8px">
            <strong>🎯 Why You're Targeting ${esc(nextCard.site)} (${primeTix.length} Prime Driver${primeTix.length>1?'s':''})</strong>
            ${primeTix.slice(0,4).map(t => `
              <div style="margin-top:4px;font-size:0.86rem">
                <span class="badge ${t.prime_kind==='security'?'pd-sec-badge':'P0'}">${esc(t.prime_label)}</span>
                ${t.room_display ? `<span class="pd-room-badge">Rm ${esc(t.room_display)}</span>` : ''}
                <strong>#${esc(t.id)}</strong> ${esc(t.subject_display)}
              </div>`).join('')}
          </div>` : ''}
        ${(nextCard.gear_list || []).length ? `<div class="pill-list"><strong>Grab from Trunk:</strong> ${nextCard.gear_list.map(g => `<span class="pill">${esc(g)}</span>`).join('')}</div>` : ''}
      `;
    }
  }

  // Ordered Today Stops list
  const plEl = document.getElementById('pd-planned-list');
  const plCnt = document.getElementById('pd-planned-count');
  if (plCnt) plCnt.textContent = `${todayCards.length} today`;
  if (plEl) {
    plEl.innerHTML = todayCards.length ? todayCards.map((c, idx) => `
      <div class="pd-stop-item ${c.site === selSite ? 'selected' : ''} ${c.is_current_site ? 'onsite' : ''} ${c.security_count ? 'security' : ''}" data-site="${pdAttr(c.site)}" onclick="pdSelectSite(this.dataset.site, true)">
        <div class="row">
          <div>
            <strong>#${idx + 1} ${esc(c.site)}</strong>
            ${c.is_current_site ? '<span class="badge ok">ON SITE</span>' : ''}
            ${pdRenderPrimeBadges(c.prime_badges.slice(0,2))}
          </div>
          <span class="muted">${esc(c.eta_arrive_label)} (~${c.stay_mins}m)</span>
        </div>
        <div class="muted" style="margin-top:2px">${c.open_count} open (${c.prime_ticket_count} prime) ${idx>0 && c.drive_from_prev_mins ? '• +' + c.drive_from_prev_mins + 'm drive' : ''}</div>
        <div class="row" style="margin-top:5px;gap:4px;justify-content:flex-start" onclick="event.stopPropagation()">
          <button class="pd-mini-btn" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('move_up', this.dataset.site)">↑</button>
          <button class="pd-mini-btn" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('move_down', this.dataset.site)">↓</button>
          <button class="pd-mini-btn" data-site="${pdAttr(c.site)}" data-pin="${pdAttr(c.pinned_time || '')}" onclick="pdPinPrompt(this.dataset.site, this.dataset.pin)">Pin</button>
          <button class="pd-mini-btn ok" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('site_done', this.dataset.site)">Done</button>
          <button class="pd-mini-btn bad" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('skip', this.dataset.site)">Skip</button>
        </div>
      </div>`).join('') : '<div class="muted">No stops remaining today.</div>';
  }

  // Phone Support Weekly Rotation & Daily Coverage Card
  const psCard = document.getElementById('pd-phone-support-card');
  const ps = pd.phone_support || {};
  if (psCard && ps.enabled) {
    psCard.style.display = 'block';
    const wBadge = document.getElementById('pd-phone-week-badge');
    const zSel = document.getElementById('pd-phone-zone-select');
    const pSum = document.getElementById('pd-phone-summary');
    const pGrid = document.getElementById('pd-phone-grid');
    const pAct = document.getElementById('pd-phone-actions');
    if (wBadge) {
      wBadge.className = 'badge ' + (ps.is_our_week ? 'warn' : 'pd-status-flexible');
      wBadge.textContent = ps.is_our_week ? ('OUR WEEK • ' + (ps.active_zone || '')) : (ps.active_zone || 'Other Zone');
    }
    if (zSel) {
      const zOpts = ps.team_zones || [ps.active_zone || 'Primary Zone'];
      zSel.innerHTML = zOpts.map(z => `<option value="${pdAttr(z)}" ${z === ps.active_zone ? 'selected' : ''}>${esc(z)}</option>`).join('');
    }
    const selDay = window.__pdPhoneSelectedDay || ps.today_key || 'Mon';
    if (pSum) {
      const unres = (ps.unresolved_days || []).length;
      pSum.textContent = ps.is_our_week
        ? `Week of ${ps.week_start || ''} • Today (${ps.today_key}): ${ps.today_assignee || (ps.today_status === 'up_in_air' ? 'Up in the air' : ps.today_status)}` + (unres ? ` • ${unres} day(s) open` : '')
        : `Another zone (${ps.active_zone}) has phone duty this week.`;
    }
    if (pGrid) {
      pGrid.innerHTML = (ps.days || []).map(d => {
        const icon = d.status === 'me' ? '🙋' : (d.status === 'volunteered' ? '🎲' : (d.status === 'teammate' ? '👤' : '❓'));
        const who = d.status === 'me' ? 'Me' : (d.assignee || 'Up in air');
        return `
          <div class="pd-phone-day ${d.is_today ? 'today' : ''} status-${esc(d.status)}" style="${d.day === selDay ? 'outline:2px solid var(--accent)' : ''}" data-day="${pdAttr(d.day)}" onclick="window.__pdPhoneSelectedDay=this.dataset.day;renderPhaseD(STATE)">
            <div style="font-weight:700">${esc(d.day)}${d.is_today ? ' •' : ''}</div>
            <div style="margin-top:2px">${icon} ${esc(who)}</div>
          </div>`;
      }).join('');
    }
    if (pAct) {
      pAct.innerHTML = `
        <span class="muted" style="font-size:0.75rem">${esc(selDay)}:</span>
        <button type="button" class="pd-mini-btn ok" data-day="${pdAttr(selDay)}" onclick="pdPhoneSetDay(this.dataset.day, 'me', false)">🙋 I'll Take</button>
        <button type="button" class="pd-mini-btn" data-day="${pdAttr(selDay)}" onclick="pdPhoneSetDay(this.dataset.day, 'volunteered', true)">👤 Teammate / Volunteered</button>
        <button type="button" class="pd-mini-btn warn" data-day="${pdAttr(selDay)}" onclick="pdPhoneSetDay(this.dataset.day, 'up_in_air', false)">❓ Up in Air</button>`;
    }
  } else if (psCard) {
    psCard.style.display = 'none';
  }

  // Corridor Morning Check & Teammate Site Coverage
  const corrCard = document.getElementById('pd-corridor-check-card');
  const corrSum = document.getElementById('pd-corridor-summary');
  const corrLead = document.getElementById('pd-corridor-lead');
  const tmCovEl = document.getElementById('pd-teammate-cov');
  const corr = pd.corridor_morning_check || {};
  const tmCov = pd.teammate_site_coverage || [];
  if (corrCard && corrSum) {
    if (corr.enabled || tmCov.length) {
      corrCard.style.display = 'block';
      corrSum.textContent = corr.summary_line || 'No outward corridor stops flagged.';
      if (corrLead) {
        if (corr.recommended_corridor_start) {
          corrLead.style.display = 'inline-block';
          corrLead.textContent = 'Start: ' + corr.recommended_corridor_start;
        } else {
          corrLead.style.display = 'none';
        }
      }
      if (tmCovEl) {
        tmCovEl.innerHTML = tmCov.length
          ? tmCov.map(tc => `<span class="pill" title="${pdAttr(tc.note || '')}">👥 ${esc(tc.teammate)} @ ${esc(tc.site)}${tc.time_label ? ' (' + esc(tc.time_label) + ')' : ''}</span>`).join('')
          : '';
      }
    } else {
      corrCard.style.display = 'none';
    }
  }

  // Staged Hub / SDS Deliveries Planner
  const delCard = document.getElementById('pd-deliveries-card');
  const delList = document.getElementById('pd-deliveries-list');
  const delCnt = document.getElementById('pd-deliveries-count');
  const deliveries = pd.staged_deliveries || [];
  if (delCard && delList && delCnt) {
    if (deliveries.length) {
      delCard.style.display = 'block';
      delCnt.textContent = `${deliveries.length} staged`;
      delList.innerHTML = deliveries.map(d => {
        const pill = d.status_pill || '';
        const recCls = d.recommendation_code === 'pick_up_today' ? 'ok' : (d.recommendation_code === 'later_today' ? 'P2' : 'pd-status-flexible');
        const sigs = (d.signals_matched || []).join('+');
        return `
          <div class="pd-radar-item corridor" style="margin-bottom:7px">
            <div class="row">
              <div>
                <span class="badge ${recCls}">${esc(d.recommendation)}</span>
                <strong style="margin-left:4px">${esc(d.destination_site)}</strong>
                ${d.ticket_id ? `<span class="muted"> #${esc(d.ticket_id)}</span>` : ''}
              </div>
              <span class="muted" style="font-size:0.74rem">[${esc(sigs)}]</span>
            </div>
            <div style="font-size:0.83rem;margin-top:3px">${esc(d.item_summary)}</div>
            <div class="muted" style="font-size:0.78rem;margin-top:2px">${esc(d.recommendation_reason)}</div>
            ${d.teammate_hint ? `<div style="font-size:0.78rem;color:#a5d6ff;margin-top:2px">👥 ${esc(d.teammate_hint)}</div>` : ''}
            <div class="row" style="margin-top:6px;gap:4px;justify-content:flex-start">
              <button class="pd-mini-btn ${pill === 'grab_today' ? 'active' : 'ok'}" data-did="${pdAttr(d.delivery_id)}" onclick="pdRouteAction('set_delivery_status','',{delivery_id:this.dataset.did,status:'grab_today'})">Grab Today</button>
              <button class="pd-mini-btn ${pill === 'later_or_another_day' ? 'active' : 'warn'}" data-did="${pdAttr(d.delivery_id)}" onclick="pdRouteAction('set_delivery_status','',{delivery_id:this.dataset.did,status:'later_or_another_day'})">Later/Another Day</button>
              <button class="pd-mini-btn ${pill === 'teammate_grabbing' ? 'active' : ''}" data-did="${pdAttr(d.delivery_id)}" onclick="pdRouteAction('set_delivery_status','',{delivery_id:this.dataset.did,status:'teammate_grabbing'})">Teammate Grabbing</button>
            </div>
          </div>`;
      }).join('');
    } else {
      delCard.style.display = 'none';
    }
  }

  // Corridor & Emerging Radar
  const renderRadarCard = (r) => `
    <div class="pd-radar-item ${esc(r.category)}">
      <div class="row">
        <div>
          <span class="badge ${r.category === 'emerging' ? 'P0' : (r.category === 'corridor' ? 'P2' : 'P1')}">${esc(r.badge)}</span>
          <strong style="margin-left:4px">${esc(r.site)}</strong>
        </div>
        <div class="row" style="gap:4px">
          <button class="pd-mini-btn ok" data-site="${pdAttr(r.site)}" onclick="pdRouteAction('${r.already_in_route ? 'bump_next' : 'add_site'}', this.dataset.site)">${r.already_in_route ? 'Next' : '+ Add'}</button>
          <button class="pd-mini-btn" data-site="${pdAttr(r.site)}" onclick="pdSelectSite(this.dataset.site, true)">Rooms</button>
        </div>
      </div>
      <div class="muted" style="margin-top:2px">${esc(r.reason)} (${r.open_count} open)</div>
    </div>`;
  const radEl = document.getElementById('pd-radar-list');
  const radCnt = document.getElementById('pd-radar-count');
  const radar = pd.radar || [];
  if (radCnt) radCnt.textContent = `${radar.length} flagged`;
  if (radEl) radEl.innerHTML = radar.length ? radar.slice(0, 6).map(renderRadarCard).join('') : '<div class="muted">No overlooked corridor or emerging sites.</div>';

  const gcCard = document.getElementById('pd-general-comms-card');
  const gcList = document.getElementById('pd-general-comms-list');
  const gcCnt = document.getElementById('pd-general-comms-count');
  const genComms = pd.general_comms || [];
  if (gcCard && gcList && gcCnt) {
    if (genComms.length) {
      gcCard.style.display = 'block';
      gcCnt.textContent = String(genComms.length);
      gcList.innerHTML = genComms.map(c => `
        <div class="ticket-row ${c.checked ? 'done' : ''}">
          <input type="checkbox" ${c.checked ? 'checked' : ''} onchange="toggleItem('comms:${pdAttr(c.id)}', this.checked)">
          <div style="flex:1">
            <span class="badge ${esc(c.urgency || 'P1')}">${esc(c.source)}</span>
            <strong>${esc(c.title_display)}</strong>
            <div class="muted">${esc(c.snippet_display)}</div>
          </div>
        </div>`).join('');
    } else gcCard.style.display = 'none';
  }

  // ===== MODE 2: ON-SITE (ROOM-BY-ROOM COCKPIT) =====
  const swEl = document.getElementById('pd-onsite-switcher');
  if (swEl) {
    swEl.innerHTML = todayCards.map((c, idx) => `
      <button class="pd-mini-btn ${c.site === selSite ? 'active' : (c.is_current_site ? 'ok' : '')}" data-site="${pdAttr(c.site)}" onclick="pdSelectSite(this.dataset.site, false)">
        ${c.is_current_site ? '📍 ' : '#' + (idx + 1) + ' '}${esc(c.site)} (${c.open_count})
      </button>`).join('');
  }
  const browseOtherEl = document.getElementById('pd-browsing-other-banner');
  if (browseOtherEl) {
    if (pd.active_site && selSite && selSite.toLowerCase() !== pd.active_site.toLowerCase()) {
      browseOtherEl.innerHTML = `
        <div class="row" style="margin-top:7px;padding-top:7px;border-top:1px solid #262c36;font-size:0.82rem">
          <span class="muted">Viewing <strong>${esc(selSite)}</strong> while live focus is <strong>${esc(pd.active_site)}</strong></span>
          <div class="row" style="gap:6px">
            <button class="pd-mini-btn ${window.__pdViewPinned ? 'warn' : ''}" onclick="pdTogglePinView()">${window.__pdViewPinned ? '📌 Current View Pinned' : '📌 Pin Current View'}</button>
            <button class="pd-mini-btn ok" onclick="pdJumpToLiveSite()">📍 Back to ${esc(pd.active_site)}</button>
          </div>
        </div>`;
    } else {
      browseOtherEl.innerHTML = '';
    }
  }

  const ck = document.getElementById('pd-cockpit');
  const activeCard = selSite ? bySite[selSite] : null;
  if (ck) {
    if (!activeCard) {
      ck.innerHTML = '<div class="muted">Select a building above to open its room-by-room checklist.</div>';
    } else {
      ck.className = 'pd-cockpit' + (activeCard.is_current_site ? ' onsite' : '');
      const allTix = activeCard.tickets || [];
      const primeTix = allTix.filter(t => !t.checked && t.prime_driver);
      const secondaryTix = allTix.filter(t => !t.checked && !t.prime_driver && !t.deprioritized);
      const batchTix = allTix.filter(t => !t.checked && !t.prime_driver && t.deprioritized);
      const doneTix = allTix.filter(t => t.checked);

      const stayBtns = [15, 30, 45, 60].map(m =>
        `<button class="pd-mini-btn ${activeCard.stay_override_mins === m ? 'active' : ''}" data-site="${pdAttr(activeCard.site)}" onclick="pdRouteAction('set_stay', this.dataset.site, {minutes:${m}})">${m}m</button>`
      ).join('');

      const meetupsHtml = (activeCard.meetups || []).length ? `
        <div class="pd-meetup-box">
          <strong>🕒 Scheduled Meetups / Prep Windows</strong>
          ${activeCard.meetups.map(m => `<div style="margin-top:3px;font-size:0.86rem"><span class="badge pd-status-${esc(activeCard.schedule_status)}">${esc(m.time_label)}</span> <strong>${esc(m.title)}</strong></div>`).join('')}
        </div>` : '';

      const siteComms = (activeCard.comms || []).filter(c => !c.checked);
      const commsHtml = siteComms.length ? `
        <div class="pd-section-title">Building Teams / Outlook Asks (${siteComms.length})</div>
        ${siteComms.map(c => `
          <div class="ticket-row">
            <input type="checkbox" onchange="toggleItem('comms:${pdAttr(c.id)}', this.checked)">
            <div style="flex:1"><span class="badge ${esc(c.urgency||'P1')}">${esc(c.source)}</span> <strong>${esc(c.title_display)}</strong><div class="muted">${esc(c.snippet_display)}</div></div>
          </div>`).join('')}` : '';

      ck.innerHTML = `
        <div class="row" style="align-items:flex-start">
          <div>
            <div class="pill-list" style="margin:0 0 5px">
              ${activeCard.is_current_site ? `<span class="badge ok">📍 ON SITE${activeCard.arrived_label ? ' • ' + esc(activeCard.arrived_label) : ''}</span>` : `<span class="badge P2">STOP #${activeCard.stop_number || '—'} • ETA ${esc(activeCard.eta_arrive_label || '?')}</span>`}
              ${pdRenderPrimeBadges(activeCard.prime_badges)}
            </div>
            <h2 style="margin:0;font-size:1.22rem">${esc(activeCard.site)}</h2>
            <div class="muted">${esc(activeCard.address || '')} • Stay est: ~${activeCard.stay_mins}m • ${activeCard.open_count} open</div>
          </div>
          <div class="row" style="gap:6px">
            ${activeCard.site_maps_url ? `<a class="btn" href="${esc(activeCard.site_maps_url)}" target="_blank">Maps</a>` : ''}
            <button class="btn primary" data-site="${pdAttr(activeCard.site)}" onclick="pdRouteAction('site_done', this.dataset.site)">✓ Site Done &amp; Next</button>
          </div>
        </div>
        <div class="row" style="margin-top:8px;gap:6px;justify-content:space-between">
          <div class="row" style="gap:5px">
            ${activeCard.is_current_site
              ? `<button class="pd-mini-btn" onclick="pdRouteAction('clear_current','')">Leave Site</button>`
              : `<button class="pd-mini-btn ok" data-site="${pdAttr(activeCard.site)}" onclick="pdRouteAction('set_current', this.dataset.site)">📍 I'm Here</button>`}
            <button class="pd-mini-btn" data-site="${pdAttr(activeCard.site)}" data-pin="${pdAttr(activeCard.pinned_time||'')}" onclick="pdPinPrompt(this.dataset.site, this.dataset.pin)">🕒 Pin Time</button>
            <button class="pd-mini-btn bad" data-site="${pdAttr(activeCard.site)}" onclick="pdRouteAction('skip', this.dataset.site)">Skip</button>
          </div>
          <div class="row" style="gap:4px">
            <span class="muted">Est. Stay:</span> ${stayBtns}
          </div>
        </div>
        ${(activeCard.gear_list || []).length ? `<div class="pill-list" style="margin-top:8px"><strong>Pack:</strong> ${activeCard.gear_list.map(g => `<span class="pill">${esc(g)}</span>`).join('')}</div>` : ''}
        ${(activeCard.prep_notes || []).length ? `<div class="muted" style="margin-top:3px"><strong>Notes:</strong> ${esc(activeCard.prep_notes.join(' • '))}</div>` : ''}
        <div class="pd-room-done-bar" style="margin-top:6px">
          <input type="text" id="pd-checkin-note-input" value="${pdAttr(activeCard.check_in_note || '')}" placeholder="Front-office / building note for today...">
          <button class="pd-mini-btn" data-site="${pdAttr(activeCard.site)}" onclick="pdSaveNote(this.dataset.site)">Save Note</button>
        </div>
        ${mvs && mvs.decision && mvs.decision !== 'idle' ? `
          <div class="pd-alert-banner ${mvs.decision === 'roll_now' && mvs.badge.indexOf('🔴') >= 0 ? '' : (mvs.decision === 'finish_one_then_roll' ? 'tight' : 'info')}" style="margin-top:8px;margin-bottom:6px">
            <div class="row">
              <div><span class="badge ${mvs.decision === 'stay_and_clear' ? 'ok' : (mvs.decision === 'finish_one_then_roll' ? 'warn' : 'P0')}">${esc(mvs.badge)}</span> <span style="margin-left:6px;font-size:0.85rem">${esc(mvs.headline)}</span></div>
              ${mvs.next_site ? `<button class="pd-mini-btn" data-site="${pdAttr(mvs.next_site)}" onclick="pdSelectSite(this.dataset.site, false)">Peek ${esc(mvs.next_site)} →</button>` : ''}
            </div>
          </div>` : ''}
        ${(activeCard.teammate_presence || []).length ? `
          <div class="pill-list" style="margin-top:4px">
            ${activeCard.teammate_presence.map(tp => `<span class="pill" style="border-color:var(--ok)">👥 Teammate Here/Inbound: <strong>${esc(tp.teammate)}</strong>${tp.time_label ? ' (' + esc(tp.time_label) + ')' : ''}</span>`).join('')}
          </div>` : ''}
        <div class="pd-quick-close" style="margin-top:8px">
          <div class="row" style="margin-bottom:4px">
            <strong>🤝 Building Promises &amp; Quick Hallway Capture (${(activeCard.site_promises || []).length})</strong>
            <span class="muted" style="font-size:0.76rem">Persists across nightly wipe</span>
          </div>
          ${(activeCard.site_promises || []).map(p => `
            <div class="row" style="padding:3px 0;font-size:0.84rem">
              <div><span class="badge P2">${esc(p.trigger)}</span> ${p.room ? `<span class="pd-room-badge">Rm ${esc(p.room)}</span> ` : ''}${esc(p.summary_display)}</div>
              <button class="pd-mini-btn ok" data-cid="${pdAttr(p.id)}" onclick="pdCommitmentAction('done', this.dataset.cid)">✓ Done</button>
            </div>`).join('')}
          <div class="pd-room-done-bar" style="margin-top:5px">
            <input type="text" id="pd-onsite-promise-input" placeholder="+ Hallway promise (e.g. Drop spare HDMI adapter in library next visit)...">
            <input type="text" id="pd-onsite-promise-room" style="max-width:85px" placeholder="Rm #">
            <select id="pd-onsite-promise-trig" style="background:#0d1117;color:var(--text);border:1px solid var(--border);border-radius:6px;padding:4px 6px;font-size:0.78rem">
              <option value="next_visit">Next Visit</option>
              <option value="today">Today</option>
              <option value="desk_followup">Desk Follow-Up</option>
            </select>
            <button class="pd-mini-btn ok" data-site="${pdAttr(activeCard.site)}" onclick="pdAddPromise('onsite', this.dataset.site)">+ Promise</button>
          </div>
        </div>
        ${meetupsHtml}
        ${commsHtml}

        ${primeTix.length ? `
          <div class="pd-prime-box">
            <strong>🎯 Prime Drivers — Do First (${primeTix.length})</strong>
            ${primeTix.map(t => pdRenderTicketRow(t, activeCard.site)).join('')}
          </div>` : ''}

        <div class="pd-section-title">➕ While You're Here — Secondary (${secondaryTix.length})</div>
        ${secondaryTix.length ? secondaryTix.map(t => pdRenderTicketRow(t, activeCard.site)).join('') : '<div class="muted">No non-batch secondary tickets open at this site.</div>'}

        ${batchTix.length ? `
          <details ${(primeTix.length || secondaryTix.length) ? '' : 'open'} style="margin-top:8px">
            <summary class="pd-section-title" style="cursor:pointer;margin:4px 0">💻 Batch Chromebook Repairs (${batchTix.length})</summary>
            ${batchTix.map(t => pdRenderTicketRow(t, activeCard.site)).join('')}
          </details>` : ''}

        ${doneTix.length ? `
          <details style="margin-top:10px">
            <summary class="muted" style="cursor:pointer">Completed Tickets Here (${doneTix.length})</summary>
            ${doneTix.map(t => pdRenderTicketRow(t, activeCard.site)).join('')}
          </details>` : ''}
      `;
    }
  }

  // ===== MODE 3: DESK / SIT-DOWN (PENDING NOTES & FOLLOW-UPS) =====
  const notesList = pd.pending_room_notes || [];
  const vp = pd.voice_profile || {};
  const vsEl = document.getElementById('pd-voice-style');
  const sgEl = document.getElementById('pd-voice-sig');
  if (vsEl && document.activeElement !== vsEl && vsEl.value === vsEl.defaultValue) {
    vsEl.value = vp.voice_style || '';
    vsEl.defaultValue = vsEl.value;
  }
  if (sgEl && document.activeElement !== sgEl && sgEl.value === sgEl.defaultValue) {
    sgEl.value = vp.closing_signature || '';
    sgEl.defaultValue = sgEl.value;
  }
  const dqMeta = document.getElementById('pd-desk-queue-meta');
  const dqEl = document.getElementById('pd-desk-notes-list');
  if (dqMeta) dqMeta.textContent = `${notesList.length} pending Freshservice update(s)`;
  if (dqEl) {
    if (!notesList.length) {
      dqEl.innerHTML = '<div class="muted">All caught up! Mark any room done from the On-Site view (or text <code>wd room-done &lt;ticket#&gt; &lt;shorthand&gt;</code> on Signal) and it will queue right here for 1-click AI note drafting.</div>';
    } else {
      dqEl.innerHTML = notesList.map(n => `
        <div class="site-card" style="margin-bottom:10px">
          <div class="row">
            <div>
              <span class="badge warn">PENDING LOG</span>
              ${n.room ? `<span class="pd-room-badge">Rm ${esc(n.room)}</span>` : ''}
              ${n.url ? `<a href="${esc(n.url)}" target="_blank"><strong>#${esc(n.ticket_id)}</strong></a>` : `<strong>#${esc(n.ticket_id)}</strong>`}
              <strong>${esc(n.site)}</strong> — ${esc(n.subject)}
              <span class="muted">(${esc(n.source)} @ ${esc(n.done_label || 'today')})</span>
            </div>
            <div class="row" style="gap:6px">
              <button class="btn primary" onclick="pdDraftRoomNotes('${pdAttr(n.ticket_id)}', this)">✨ Draft Notes (Local AI)</button>
              <button class="btn" style="border-color:var(--ok);color:#56d364" onclick="pdMarkRoomLogged('${pdAttr(n.ticket_id)}')">✓ Logged in Freshservice</button>
            </div>
          </div>
          <div class="pd-room-done-bar" style="margin-top:6px">
            <span class="muted">Shorthand:</span>
            <input type="text" id="pd-desk-short-${pdAttr(n.ticket_id)}" value="${pdAttr(n.shorthand || '')}" placeholder="Add/edit hallway shorthand before drafting...">
          </div>
          ${(n.internal_draft || n.staff_draft) ? `
          <div class="pd-draft-grid">
            <div class="pd-draft-box">
              <div class="row" style="margin-bottom:4px">
                <strong style="font-size:0.82rem">Internal Tech Note</strong>
                <button class="pd-mini-btn ok" onclick="pdCopyText('pd-int-${pdAttr(n.ticket_id)}', this)">Copy Tech Note</button>
              </div>
              <textarea id="pd-int-${pdAttr(n.ticket_id)}">${esc(n.internal_draft || '')}</textarea>
            </div>
            <div class="pd-draft-box">
              <div class="row" style="margin-bottom:4px">
                <strong style="font-size:0.82rem">Staff-Safe Closing / Follow-Up</strong>
                <button class="pd-mini-btn ok" onclick="pdCopyText('pd-stf-${pdAttr(n.ticket_id)}', this)">Copy Staff Reply</button>
              </div>
              <textarea id="pd-stf-${pdAttr(n.ticket_id)}">${esc(n.staff_draft || '')}</textarea>
            </div>
          </div>` : ''}
        </div>`).join('');
    }
  }

  // Desk Commitments Ledger + Easy-Close & Waiting-on-User Cadence Nudges
  const dpMeta = document.getElementById('pd-desk-commitments-meta');
  const dpList = document.getElementById('pd-desk-promises-list');
  const openPromises = cmt.open_promises || [];
  if (dpMeta) dpMeta.textContent = `${openPromises.length} active promise(s)`;
  if (dpList) {
    dpList.innerHTML = openPromises.length ? openPromises.map(p => `
      <div class="ticket-row">
        <div style="flex:1">
          <span class="badge P2">${esc(p.trigger)}</span>
          ${p.site ? `<strong>${esc(p.site)}</strong> ` : ''}
          ${p.room ? `<span class="pd-room-badge">Rm ${esc(p.room)}</span> ` : ''}
          <span>${esc(p.summary_display)}</span>
        </div>
        <div class="row" style="gap:4px">
          <button class="pd-mini-btn ok" data-cid="${pdAttr(p.id)}" onclick="pdCommitmentAction('done', this.dataset.cid)">✓ Done</button>
          <button class="pd-mini-btn bad" data-cid="${pdAttr(p.id)}" onclick="pdCommitmentAction('delete', this.dataset.cid)">×</button>
        </div>
      </div>`).join('') : '<div class="muted">No open verbal/chat promises recorded yet. Capture them from On-Site Cockpit, here, or via <code>work_cli.py dispatch promise "..."</code>.</div>';
  }

  const easyList = cmt.easy_close || [];
  const waitList = cmt.waiting_nudges || [];
  const agList = pd.aging_tickets || [];
  const agCnt = document.getElementById('pd-aging-count');
  const agEl = document.getElementById('pd-aging-list');
  if (agCnt) agCnt.textContent = `${easyList.length} easy-close • ${waitList.length} waiting nudges`;
  if (agEl) {
    const easyHtml = easyList.map(e => `
      <div class="ticket-row">
        <div style="flex:1">
          <span class="badge ok">⚡ EASY CLOSE</span>
          ${e.url ? `<a href="${esc(e.url)}" target="_blank"><strong>#${esc(e.ticket_id)}</strong></a>` : `<strong>#${esc(e.ticket_id)}</strong>`}
          ${esc(e.subject_display)}
          <div class="muted">${esc(e.site)}${e.room_display ? ' • Rm ' + esc(e.room_display) : ''} • ${esc(e.reason)}</div>
        </div>
        <button class="pd-mini-btn ok" onclick="jumpDraft('${pdAttr(e.ticket_id)}')">Close Draft</button>
      </div>`).join('');
    const waitHtml = waitList.map(w => `
      <div class="ticket-row">
        <div style="flex:1">
          <span class="badge ${w.nudge_stage === 'day5_final_close' ? 'warn' : 'P2'}">${esc(w.nudge_label)}</span>
          ${w.url ? `<a href="${esc(w.url)}" target="_blank"><strong>#${esc(w.ticket_id)}</strong></a>` : `<strong>#${esc(w.ticket_id)}</strong>`}
          ${esc(w.subject_display)}
          <div class="muted">${esc(w.site)}${w.room_display ? ' • Rm ' + esc(w.room_display) : ''}</div>
        </div>
        <button class="pd-mini-btn" onclick="jumpDraft('${pdAttr(w.ticket_id)}')">Nudge</button>
      </div>`).join('');
    const fallbackHtml = (!easyHtml && !waitHtml && agList.length) ? agList.map(t => `
      <div class="ticket-row">
        <div style="flex:1">
          <span class="badge ${t.ready_to_close ? 'P3' : 'P2'}">${t.ready_to_close ? 'CLOSEABLE' : (t.days_waiting + 'd WAITING')}</span>
          <strong>#${esc(t.id)}</strong> ${esc(t.subject_display)}
          <div class="muted">${esc(t.site)} • ${esc(t.status)}</div>
        </div>
        <button class="pd-mini-btn ok" onclick="jumpDraft('${pdAttr(t.id)}')">Draft</button>
      </div>`).join('') : '';
    agEl.innerHTML = (easyHtml + waitHtml + fallbackHtml) || '<div class="muted">No easy-close or waiting-on-user nudges right now.</div>';
  }

  const dcEl = document.getElementById('pd-desk-comms-list');
  if (dcEl) {
    const openC = (data.comms_tasks || []).filter(c => !c.checked).slice(0, 12);
    dcEl.innerHTML = openC.length ? openC.map(c => `
      <div class="ticket-row">
        <input type="checkbox" onchange="toggleItem('comms:${pdAttr(c.id)}', this.checked)">
        <div style="flex:1">
          <span class="badge ${esc(c.urgency||'P1')}">${esc(c.source)}</span>
          <strong>${esc(c.title_display)}</strong>
          <div class="muted">${esc(c.site || '')} • ${esc(c.snippet_display)}</div>
        </div>
      </div>`).join('') : '<div class="muted">No open Teams/Outlook asks.</div>';
  }

  // ===== MODE 4: END OF DAY / PLAN TOMORROW =====
  const eodRem = document.getElementById('pd-eod-reminders');
  if (eodRem) {
    eodRem.innerHTML = notesList.length ? `
      <div class="pd-alert-banner tight">
        <div class="row">
          <strong>📝 Reminder: You still have ${notesList.length} finished room(s) waiting to be pasted into Freshservice.</strong>
          <button class="pd-mini-btn warn" onclick="pdSwitchMode('desk', true)">Open Desk Notes Queue →</button>
        </div>
      </div>` : '';
  }

  const ovList = pd.overflow_sites || [];
  const ovMeta = document.getElementById('pd-overflow-meta');
  const ovEl = document.getElementById('pd-overflow-list');
  if (ovMeta) ovMeta.textContent = `${ovList.length} site(s) past 4:00 PM`;
  if (ovEl) {
    ovEl.innerHTML = ovList.length ? ovList.map(s => `
      <div class="pd-stop-item">
        <div class="row">
          <div>
            <strong>${esc(s.site)}</strong>
            <span class="muted">(${s.open_count} open • ~${s.stay_mins}m)</span>
            ${pdRenderPrimeBadges(s.prime_badges)}
          </div>
          <div class="row" style="gap:4px">
            <button class="pd-mini-btn ${s.pinned_for_tomorrow ? 'ok' : 'warn'}" data-site="${pdAttr(s.site)}" onclick="pdTomorrowAction('set_start', this.dataset.site)">📌 Start Tomorrow</button>
            <button class="pd-mini-btn" data-site="${pdAttr(s.site)}" onclick="pdTomorrowAction('add', this.dataset.site)">+ Pin Tomorrow</button>
          </div>
        </div>
      </div>`).join('') : '<div class="muted">All active stops fit within today\'s 7:00 AM – 4:00 PM schedule!</div>';
  }

  const compList = pd.completed_sites || [];
  const skipList = pd.skipped_sites || [];
  const compMeta = document.getElementById('pd-completed-meta');
  const compStrip = document.getElementById('pd-completed-strip');
  const skipStrip = document.getElementById('pd-skipped-strip');
  if (compMeta) compMeta.textContent = `${compList.length} done • ${skipList.length} skipped`;
  if (compStrip) compStrip.innerHTML = compList.length ? compList.map(c => `
    <span class="pd-chip"><span class="badge ok" style="padding:1px 6px">✓</span> ${esc(c.site)} <span class="muted">${esc(c.completed_label)}</span>
    <button class="pd-mini-btn" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('site_reopen', this.dataset.site)">Reopen</button></span>`).join('') : '<span class="muted">No buildings marked done yet today.</span>';
  if (skipStrip) skipStrip.innerHTML = skipList.map(s => `
    <span class="pd-chip"><span class="badge warn" style="padding:1px 6px">SKIP</span> ${esc(s.site)} (${s.open_count})
    <button class="pd-mini-btn warn" data-site="${pdAttr(s.site)}" onclick="pdTomorrowAction('add', this.dataset.site)">📌 Tomorrow</button>
    <button class="pd-mini-btn" data-site="${pdAttr(s.site)}" onclick="pdRouteAction('unskip', this.dataset.site)">Restore</button></span>`).join('');

  const tp = pd.tomorrow_plan || {};
  const tpEl = document.getElementById('pd-tomorrow-plan');
  if (tpEl) {
    const pinned = tp.pinned_sites || [];
    tpEl.innerHTML = pinned.length ? `
      <div class="muted" style="margin-bottom:6px">Target Date: <strong>${esc(tp.target_date || 'Next Workday')}</strong>${tp.start_site ? ' • Stop #1: <strong>' + esc(tp.start_site) + '</strong>' : ''}</div>
      <div class="pd-chip-strip">
        ${pinned.map(s => `<span class="pd-chip">${tp.start_site === s ? '<span class="badge ok">START #1</span>' : '📌'} ${esc(s)} <button class="pd-mini-btn bad" data-site="${pdAttr(s)}" onclick="pdTomorrowAction('remove', this.dataset.site)">×</button></span>`).join('')}
      </div>` : '<div class="muted">No stops pinned for tomorrow yet. Click <strong>Start Tomorrow</strong> or <strong>+ Pin Tomorrow</strong> on any overflow or skipped school.</div>';
  }

  const eodRad = document.getElementById('pd-eod-radar-list');
  if (eodRad) {
    eodRad.innerHTML = radar.length ? radar.slice(0, 6).map(r => `
      <div class="pd-radar-item ${esc(r.category)}">
        <div class="row">
          <div><span class="badge ${r.category === 'emerging' ? 'P0' : 'P1'}">${esc(r.badge)}</span> <strong>${esc(r.site)}</strong></div>
          <button class="pd-mini-btn warn" data-site="${pdAttr(r.site)}" onclick="pdTomorrowAction('add', this.dataset.site)">📌 Tomorrow</button>
        </div>
        <div class="muted">${esc(r.reason)}</div>
      </div>`).join('') : '<div class="muted">Nothing missed or unassigned flagged.</div>';
  }
}

function pdApplyIncomingState(payload, forceRender) {
  if (!payload || typeof payload !== 'object') return;
  const incomingVer = String(payload.state_version || '');
  if (!forceRender && incomingVer && incomingVer === window.__pdLastStateVersion) {
    return;
  }
  const afCfg = (payload.phase_d && payload.phase_d.mobility_autofollow) || {};
  const holdMs = Number(afCfg.interaction_hold_ms || 4000);
  const nowMs = Date.now();
  const recentlyInteracting = (nowMs - (window.__pdLastInteractAt || 0)) < holdMs;
  if (!forceRender && (pdHasUnsavedEdits() || recentlyInteracting)) {
    window.__pdPendingPayload = payload;
    if (!window.__pdPendingFlushTimer) {
      window.__pdPendingFlushTimer = setTimeout(function() {
        window.__pdPendingFlushTimer = null;
        if (window.__pdPendingPayload) {
          const nextP = window.__pdPendingPayload;
          window.__pdPendingPayload = null;
          pdApplyIncomingState(nextP, false);
        }
      }, Math.max(800, holdMs - (nowMs - (window.__pdLastInteractAt || 0)) + 250));
    }
    return;
  }
  window.__pdPendingPayload = null;
  window.__pdLastStateVersion = incomingVer;
  const savedScrollY = window.scrollY || 0;
  if (typeof window.applyStatePayload === 'function') {
    window.applyStatePayload(payload);
  } else {
    window.STATE = payload;
    renderPhaseD(payload);
  }
  if (Math.abs((window.scrollY || 0) - savedScrollY) > 4) {
    window.scrollTo(0, savedScrollY);
  }
}

function pdConnectStream() {
  if (!window.__pdAutoRefreshOn || typeof EventSource === 'undefined') return;
  if (window.__pdSse) {
    try { window.__pdSse.close(); } catch (e) {}
    window.__pdSse = null;
  }
  const safeParam = (typeof SAFE !== 'undefined' && !SAFE) ? '0' : '1';
  try {
    const es = new EventSource('/api/stream?safe=' + safeParam);
    window.__pdSse = es;
    es.onopen = function() {
      window.__pdSseConnected = true;
      pdUpdateLiveStatusBadge();
    };
    es.addEventListener('state', function(ev) {
      window.__pdSseConnected = true;
      pdUpdateLiveStatusBadge();
      try {
        const data = JSON.parse(ev.data);
        pdApplyIncomingState(data, false);
      } catch (e) {}
    });
    es.onerror = function() {
      window.__pdSseConnected = false;
      pdUpdateLiveStatusBadge();
    };
  } catch (e) {
    window.__pdSseConnected = false;
    pdUpdateLiveStatusBadge();
  }
}

(function hookPhaseD() {
  ['wheel', 'touchmove', 'pointerdown', 'keydown'].forEach(evName => {
    window.addEventListener(evName, function() { window.__pdLastInteractAt = Date.now(); }, { passive: true });
  });
  if (typeof window.toggleSafe === 'function' && !window.__pdSafeHooked) {
    window.__pdSafeHooked = true;
    const origSafe = window.toggleSafe;
    window.toggleSafe = function(...args) {
      const r = origSafe.apply(this, args);
      window.__pdLastStateVersion = '';
      pdConnectStream();
      return r;
    };
  }
  setTimeout(function() {
    if (typeof STATE !== 'undefined' && STATE) {
      window.__pdLastStateVersion = String(STATE.state_version || '');
      try { renderPhaseD(STATE); } catch (e) {}
    }
    pdConnectStream();
  }, 350);
  if (!window.__pdRefreshTimer) {
    window.__pdRefreshTimer = setInterval(async function() {
      const pane = document.getElementById('pane-route');
      if (!window.__pdAutoRefreshOn || document.hidden || !pane || !pane.classList.contains('active')) return;
      if (window.__pdSseConnected) return;
      if (pdHasUnsavedEdits()) return;
      try {
        const safeParam = (typeof SAFE !== 'undefined' && !SAFE) ? '0' : '1';
        const sinceQ = window.__pdLastStateVersion ? ('&since=' + encodeURIComponent(window.__pdLastStateVersion)) : '';
        const r = await fetch('/api/state?safe=' + safeParam + sinceQ);
        const payload = await r.json();
        if (payload && !payload.unchanged) pdApplyIncomingState(payload, false);
      } catch (e) {}
    }, 12000);
  }
})();
</script>
"""


def inject_phase_d_dashboard(html: str) -> str:
    out = html
    if "/* Phase D.2 Zero-Scroll Field-Flow Layout */" not in out:
        out = out.replace("</style>", PHASE_D_CSS + "\n</style>", 1)

    pane_pat = re.compile(r'<section id="pane-route" class="pane active">.*?</section>', re.S)
    if pane_pat.search(out):
        out = pane_pat.sub(lambda _m: PHASE_D_PANE_HTML.strip(), out, count=1)

    if "function renderPhaseD(" not in out:
        out = out.replace("</body>", PHASE_D_JS + "\n</body>", 1)
    return out
