"""Phase D Field-Friendly One-Pane Dispatch UI (Timeline, On-Site Cockpit, Planned Overview & Radar).
100% generic public engine UI (zero org/school/personal strings).
"""
from __future__ import annotations

import re

PHASE_D_CSS = r"""
/* Phase D Field-Friendly One-Pane Layout */
.pd-bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;margin-top:8px}
.pd-picker-row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px;padding-top:8px;border-top:1px solid #262c36}
.pd-picker-row input[type=text]{flex:1;min-width:210px;max-width:340px;padding:6px 9px;font-size:0.84rem}
.pd-alert-banner{background:rgba(248,81,73,.14);border:1px solid var(--bad);border-radius:10px;padding:10px 14px;margin-bottom:12px}
.pd-alert-banner.tight{background:rgba(210,153,34,.14);border-color:var(--warn)}
.pd-timeline-wrap{display:flex;gap:8px;overflow-x:auto;padding:4px 2px 8px;align-items:stretch}
.pd-tl-step{min-width:175px;max-width:225px;background:var(--card);border:1px solid var(--border);border-radius:10px;padding:9px 11px;cursor:pointer;flex-shrink:0;transition:border-color .15s,transform .1s}
.pd-tl-step:hover{border-color:var(--accent);transform:translateY(-1px)}
.pd-tl-step.selected{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.pd-tl-step.onsite{border-color:var(--ok);background:rgba(63,185,80,.08)}
.pd-tl-step.at_risk{border-color:var(--bad)}
.pd-tl-step.tight{border-color:var(--warn)}
.pd-tl-arrow{display:flex;flex-direction:column;justify-content:center;align-items:center;color:var(--muted);font-size:0.74rem;min-width:52px;flex-shrink:0;text-align:center}
.pd-grid{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(300px,1fr);gap:14px;align-items:start}
@media(max-width:960px){.pd-grid{grid-template-columns:1fr}}
.pd-cockpit{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:15px;margin-bottom:14px}
.pd-cockpit.onsite{border-color:var(--ok);box-shadow:0 0 0 1px rgba(63,185,80,.35)}
.pd-section-title{font-size:0.82rem;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin:12px 0 6px;font-weight:700}
.pd-quick-close{background:rgba(63,185,80,.08);border:1px solid rgba(63,185,80,.35);border-radius:8px;padding:8px 10px;margin:8px 0}
.pd-meetup-box{background:rgba(88,166,255,.10);border:1px solid rgba(88,166,255,.38);border-radius:8px;padding:8px 10px;margin:8px 0}
.pd-stop-item{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:9px 10px;margin-bottom:8px;cursor:pointer}
.pd-stop-item:hover{border-color:var(--accent)}
.pd-stop-item.selected{border-color:var(--accent);background:rgba(88,166,255,.08)}
.pd-stop-item.onsite{border-left:3px solid var(--ok)}
.pd-radar-item{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:9px 10px;margin-bottom:8px}
.pd-radar-item.emerging{border-left:3px solid var(--bad)}
.pd-radar-item.corridor{border-left:3px solid var(--accent)}
.pd-radar-item.unassigned_zone{border-left:3px solid var(--warn)}
.pd-mini-btn{background:#21262d;color:var(--text);border:1px solid var(--border);padding:3px 7px;border-radius:5px;cursor:pointer;font-size:0.75rem}
.pd-mini-btn:hover{border-color:var(--accent)}
.pd-mini-btn.ok{border-color:var(--ok);color:#56d364}
.pd-mini-btn.warn{border-color:var(--warn);color:#e3b341}
.pd-mini-btn.bad{border-color:var(--bad);color:#ff7b72}
.pd-note-row{display:flex;gap:6px;margin-top:6px}
.pd-note-row input{flex:1;padding:6px 8px;font-size:0.84rem}
.pd-chip-strip{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.pd-chip{display:inline-flex;align-items:center;gap:6px;background:var(--card);border:1px solid var(--border);border-radius:14px;padding:3px 9px;font-size:0.78rem}
.pd-status-on_track{background:rgba(63,185,80,.18);color:#56d364;border:1px solid var(--ok)}
.pd-status-tight{background:rgba(210,153,34,.2);color:#e3b341;border:1px solid var(--warn)}
.pd-status-at_risk{background:rgba(248,81,73,.2);color:#ff7b72;border:1px solid var(--bad)}
.pd-status-flexible{background:#21262d;color:var(--muted);border:1px solid var(--border)}
"""

PHASE_D_PANE_HTML = r"""
  <section id="pane-route" class="pane active">
    <div class="card" id="morning-brief-card" style="border-left:3px solid #38bdf8">
      <div class="row">
        <div>
          <strong>6:00 AM Start-of-Day Brief:</strong>
          <span id="morning-brief-summary" class="muted">Loading...</span>
        </div>
        <div class="row" style="gap:6px">
          <span id="pd-sched-badge" class="badge pd-status-on_track">ON TRACK</span>
          <button class="pd-mini-btn" onclick="pdRouteAction('reset', '')">Reset Route</button>
        </div>
      </div>
      <div id="phase-a-pills" class="pill-list" style="margin-top:6px"></div>
      <div class="pd-picker-row">
        <span class="muted"><strong>Quick Site Jump / Add (70 Sites):</strong></span>
        <input type="text" id="pd-site-input" list="pd-all-sites-list" placeholder="Type any school or facility...">
        <datalist id="pd-all-sites-list"></datalist>
        <button class="pd-mini-btn" onclick="pdJumpPicker('inspect')">Inspect</button>
        <button class="pd-mini-btn ok" onclick="pdJumpPicker('add_site')">+ Add to Route</button>
        <button class="pd-mini-btn warn" onclick="pdJumpPicker('set_start')">Set Start</button>
        <button class="pd-mini-btn" onclick="pdJumpPicker('set_current')">I'm Here</button>
      </div>
    </div>

    <div id="pd-schedule-alerts"></div>

    <div class="card" style="padding:11px 14px">
      <div class="row" style="margin-bottom:6px">
        <div>
          <strong>Live Route Timeline</strong>
          <span id="pd-timeline-meta" class="muted" style="margin-left:8px"></span>
        </div>
        <div id="meetings-inline" class="pill-list" style="margin:0"></div>
      </div>
      <div id="pd-timeline" class="pd-timeline-wrap">
        <span class="muted">Loading route timeline...</span>
      </div>
    </div>

    <div class="pd-grid">
      <div>
        <div id="pd-cockpit" class="pd-cockpit">
          <div class="muted">Loading active site cockpit...</div>
        </div>
        <div class="card" id="pd-completed-card" style="display:none">
          <div class="row">
            <strong>Completed &amp; Skipped Stops Today</strong>
            <span id="pd-completed-meta" class="muted"></span>
          </div>
          <div id="pd-completed-strip" class="pd-chip-strip"></div>
          <div id="pd-skipped-strip" class="pd-chip-strip"></div>
        </div>
      </div>

      <div>
        <div class="card">
          <div class="row" style="margin-bottom:8px">
            <strong>Planned Route Overview</strong>
            <span id="pd-planned-count" class="muted"></span>
          </div>
          <div id="pd-planned-list" class="muted">No active stops planned.</div>
        </div>

        <div class="card">
          <div class="row" style="margin-bottom:8px">
            <strong>Missed / Emerging Sites Radar</strong>
            <span id="pd-radar-count" class="muted"></span>
          </div>
          <div id="pd-radar-list" class="muted">No overlooked corridor or emerging sites flagged.</div>
        </div>

        <div class="card" id="pd-general-comms-card" style="display:none">
          <details id="pd-general-comms-details">
            <summary style="cursor:pointer;font-weight:700">
              General Team / Coordinator Asks (<span id="pd-general-comms-count">0</span>)
              <span class="muted" style="font-weight:400"> — non-site items (full queue in Tab 2)</span>
            </summary>
            <div id="pd-general-comms-list" style="margin-top:8px"></div>
          </details>
        </div>
      </div>
    </div>

    <!-- Kept hidden for backward-compatibility with existing loadState() selectors -->
    <div id="meetings-card" style="display:none"><span id="meetings-list"></span></div>
    <div id="route-adhoc-card" style="display:none"><div id="route-adhoc-list"></div></div>
    <div id="site-cards" style="display:none"></div>
  </section>
"""

PHASE_D_JS = r"""
<script>
window.__pdSelectedSite = '';

function pdAttr(s) {
  return String(s || '').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

function pdSelectSite(siteName) {
  window.__pdSelectedSite = siteName || '';
  if (typeof STATE !== 'undefined' && STATE) {
    renderPhaseD(STATE);
  }
}

async function pdRouteAction(action, site, extra) {
  const payload = Object.assign({ action: action, site: site || '' }, extra || {});
  const resp = await fetch('/api/route/override', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });
  const res = await resp.json();
  if (res && res.ok === false && res.error) {
    alert(res.error);
    return;
  }
  if (action === 'site_done' || action === 'skip' || action === 'reset') {
    window.__pdSelectedSite = '';
  } else if (action === 'set_start' || action === 'set_current' || action === 'add_site') {
    window.__pdSelectedSite = site || '';
  }
  await loadState();
}

async function pdPinPrompt(site, currentVal) {
  const t = prompt('Pin target arrival / meetup time for ' + site + ' (e.g. 10:30 AM, or leave blank to unpin):', currentVal || '10:00 AM');
  if (t === null) return;
  if (!t.trim()) {
    await pdRouteAction('unpin_time', site);
  } else {
    await pdRouteAction('pin_time', site, { time: t.trim() });
  }
}

async function pdSaveNote(site) {
  const inp = document.getElementById('pd-checkin-note-input');
  if (!inp) return;
  await pdRouteAction('save_note', site, { note: inp.value.trim() });
}

async function pdJumpPicker(mode) {
  const inp = document.getElementById('pd-site-input');
  const site = (inp && inp.value || '').trim();
  if (!site) { alert('Select or type a school/facility first.'); return; }
  if (mode === 'inspect') {
    const exists = ((STATE && STATE.site_cards) || []).some(c => c.site.toLowerCase() === site.toLowerCase());
    if (!exists) {
      await pdRouteAction('add_site', site);
    } else {
      pdSelectSite(site);
    }
    return;
  }
  await pdRouteAction(mode, site);
  if (inp) inp.value = '';
}

function renderPhaseD(data) {
  const pd = (data && data.phase_d) || {};
  const cards = (data && data.site_cards) || [];
  const activeCards = cards.filter(c => c.has_active_work);
  const bySite = {};
  cards.forEach(c => { bySite[c.site] = c; });

  // 1. Populate 70-site datalist
  const dl = document.getElementById('pd-all-sites-list');
  if (dl && (pd.all_sites_picker || []).length) {
    dl.innerHTML = pd.all_sites_picker.map(s =>
      `<option value="${pdAttr(s.site)}">${esc(s.zone || '')}${s.open_count ? ' (' + s.open_count + ' open)' : ''}</option>`
    ).join('');
  }

  // 2. Schedule health badge & meetings strip
  const schedStatus = pd.overall_schedule_status || 'on_track';
  const sBadge = document.getElementById('pd-sched-badge');
  if (sBadge) {
    const labels = { on_track: 'SCHEDULE ON TRACK', tight: 'TIGHT WINDOW', at_risk: 'MEETUP AT RISK' };
    sBadge.className = 'badge pd-status-' + schedStatus;
    sBadge.textContent = labels[schedStatus] || 'ON TRACK';
  }

  const mInline = document.getElementById('meetings-inline');
  if (mInline) {
    const mList = pd.meetups || [];
    const rawMtgs = data.meetings || [];
    if (mList.length) {
      mInline.innerHTML = mList.map(m =>
        `<span class="pill" style="cursor:pointer" data-site="${pdAttr(m.site)}" onclick="pdSelectSite(this.dataset.site)">🕒 ${esc(m.time_label)} @ ${esc(m.site)} (${esc(m.source)})</span>`
      ).join('');
    } else if (rawMtgs.length) {
      mInline.innerHTML = rawMtgs.map(m => `<span class="pill">🕒 ${esc(m.time)} ${esc(m.title)}</span>`).join('');
    } else {
      mInline.innerHTML = '<span class="muted">No timed campus meetups detected</span>';
    }
  }

  // 3. Schedule risk alert banner
  const alertBox = document.getElementById('pd-schedule-alerts');
  if (alertBox) {
    const alerts = pd.schedule_alerts || [];
    if (!alerts.length) {
      alertBox.innerHTML = '';
    } else {
      alertBox.innerHTML = alerts.map(a => `
        <div class="pd-alert-banner ${a.status === 'tight' ? 'tight' : ''}">
          <div class="row">
            <div><strong>${a.status === 'at_risk' ? '⚠️ ' : '⏱️ '}${esc(a.message)}</strong></div>
            <div class="row" style="gap:6px">
              <button class="pd-mini-btn warn" data-site="${pdAttr(a.site)}" onclick="pdRouteAction('bump_next', this.dataset.site)">Move Next</button>
              <button class="pd-mini-btn" data-site="${pdAttr(a.site)}" onclick="pdSelectSite(this.dataset.site)">Inspect</button>
            </div>
          </div>
        </div>`).join('');
    }
  }

  // 4. Determine selected site for Cockpit (live geofence or active_site by default)
  let selSite = window.__pdSelectedSite;
  if (!selSite || !bySite[selSite]) {
    selSite = pd.active_site || (activeCards[0] ? activeCards[0].site : (cards[0] ? cards[0].site : ''));
    window.__pdSelectedSite = selSite;
  }

  // 5. Visual Route Timeline
  const tlEl = document.getElementById('pd-timeline');
  const tlMeta = document.getElementById('pd-timeline-meta');
  const tl = pd.timeline || [];
  if (tlMeta) {
    const totalStay = tl.reduce((acc, s) => acc + (s.stay_mins || 0), 0);
    const totalDrive = tl.reduce((acc, s) => acc + (s.drive_from_prev_mins || 0), 0);
    const startAnchor = pd.start_anchor;
    const anchorTxt = startAnchor ? ` • Start Anchor: ${startAnchor.site} (${startAnchor.source})` : '';
    const geoTxt = pd.current_site ? ` • On-Site: ${pd.current_site}` : '';
    tlMeta.textContent = `${tl.length} stop(s) • ~${totalStay}m work • ~${totalDrive}m drive${geoTxt}${anchorTxt}`;
  }
  if (tlEl) {
    if (!tl.length) {
      tlEl.innerHTML = '<div class="muted">No active stops queued. Pick any of your 70 sites above or sync Freshservice tabs.</div>';
    } else {
      tlEl.innerHTML = tl.map((s, idx) => {
        const arrow = idx > 0
          ? `<div class="pd-tl-arrow"><div>🚗 ${s.drive_from_prev_mins}m</div><div>${s.distance_from_prev_mi != null ? s.distance_from_prev_mi + ' mi' : ''}</div><div>→</div></div>`
          : '';
        const cls = [
          'pd-tl-step',
          s.site === selSite ? 'selected' : '',
          s.is_current_site ? 'onsite' : '',
          s.schedule_status === 'at_risk' ? 'at_risk' : (s.schedule_status === 'tight' ? 'tight' : '')
        ].filter(Boolean).join(' ');
        const tag = s.is_current_site
          ? '<span class="badge ok">ON SITE</span>'
          : (s.is_start_anchor ? '<span class="badge P2">START</span>' : `<span class="badge pd-status-flexible">#${s.stop_number}</span>`);
        const mt = s.meetup_label
          ? `<div style="margin-top:4px"><span class="badge pd-status-${esc(s.schedule_status)}">🕒 ${esc(s.meetup_label)}</span></div>`
          : '';
        return `${arrow}
          <div class="${cls}" data-site="${pdAttr(s.site)}" onclick="pdSelectSite(this.dataset.site)">
            <div class="row" style="gap:4px">
              ${tag}
              <span class="muted">${esc(s.eta_arrive_label)}–${esc(s.eta_depart_label)}</span>
            </div>
            <div style="font-weight:700;margin-top:4px;font-size:0.9rem">${esc(s.site)}</div>
            <div class="muted" style="margin-top:2px">
              ~${s.stay_mins}m • ${s.open_count} open
              ${s.p0_count ? `<span class="badge P0" style="padding:1px 5px">P0:${s.p0_count}</span>` : ''}
              ${s.p1_count ? `<span class="badge P1" style="padding:1px 5px">P1:${s.p1_count}</span>` : ''}
            </div>
            ${mt}
          </div>`;
      }).join('');
    }
  }

  // 6. Focused "Currently On-Site" Cockpit
  const ck = document.getElementById('pd-cockpit');
  const activeCard = selSite ? bySite[selSite] : null;
  if (ck) {
    if (!activeCard) {
      ck.className = 'pd-cockpit';
      ck.innerHTML = '<div class="muted">No active site selected. Use the 70-site picker above or sync Freshservice to start your route.</div>';
    } else {
      ck.className = 'pd-cockpit' + (activeCard.is_current_site ? ' onsite' : '');
      const statusBadges = [];
      if (activeCard.is_current_site) {
        statusBadges.push(`<span class="badge ok">📍 CURRENTLY ON SITE${activeCard.arrived_label ? ' • Arrived ' + esc(activeCard.arrived_label) : ''}</span>`);
      } else if (activeCard.stop_number) {
        statusBadges.push(`<span class="badge P2">STOP #${activeCard.stop_number} • ETA ${esc(activeCard.eta_arrive_label || '?')}</span>`);
      }
      if (activeCard.is_start_anchor) {
        statusBadges.push(`<span class="badge P1">START ANCHOR (${esc(activeCard.start_anchor_source || 'chat')})</span>`);
      }
      if (activeCard.pinned_time) {
        statusBadges.push(`<span class="badge warn">PINNED ${esc(activeCard.pinned_time)}</span>`);
      }
      if (activeCard.p0_count) statusBadges.push(`<span class="badge P0">P0: ${activeCard.p0_count}</span>`);
      if (activeCard.p1_count) statusBadges.push(`<span class="badge P1">P1: ${activeCard.p1_count}</span>`);

      const meetupsHtml = (activeCard.meetups || []).length ? `
        <div class="pd-meetup-box">
          <strong>🕒 Scheduled Meetups / Prep Windows at ${esc(activeCard.site)}</strong>
          ${activeCard.meetups.map(m => `
            <div style="margin-top:4px;font-size:0.86rem">
              <span class="badge pd-status-${esc(activeCard.schedule_status || 'on_track')}">${esc(m.time_label)}</span>
              <strong>${esc(m.title)}</strong> <span class="muted">(${esc(m.source)} • ~${m.duration_mins}m)</span>
            </div>`).join('')}
        </div>` : '';

      const siteComms = activeCard.comms || [];
      const commsHtml = siteComms.length ? `
        <div class="pd-section-title">Teams &amp; Outlook Asks for This Building (${siteComms.filter(c=>!c.checked).length} open)</div>
        ${siteComms.map(c => `
          <div class="ticket-row ${c.checked ? 'done' : ''}">
            <input type="checkbox" ${c.checked ? 'checked' : ''} onchange="toggleItem('comms:${pdAttr(c.id)}', this.checked)">
            <div style="flex:1">
              <span class="badge ${esc(c.urgency || 'P1')}">${esc(c.source)}</span>
              ${c.url ? `<a href="${esc(c.url)}" target="_blank"><strong>${esc(c.title_display)}</strong></a>` : `<strong>${esc(c.title_display)}</strong>`}
              <div class="muted">${esc(c.snippet_display)}</div>
            </div>
          </div>`).join('')}` : '';

      const quickClose = activeCard.ready_to_close_tickets || [];
      const qcHtml = quickClose.length ? `
        <div class="pd-quick-close">
          <strong>⚡ Quick-Close / Waiting Wins While You're Here (${quickClose.length})</strong>
          ${quickClose.map(t => `
            <div class="row" style="margin-top:6px;padding-top:6px;border-top:1px solid rgba(63,185,80,.2)">
              <div style="font-size:0.86rem">
                <span class="badge P3">CLOSEABLE</span>
                ${t.url ? `<a href="${esc(t.url)}" target="_blank"><strong>#${esc(t.id)}</strong></a>` : `<strong>#${esc(t.id)}</strong>`}
                ${esc(t.subject_display)}
                ${t.room ? `<span class="pill">Rm ${esc(t.room)}</span>` : ''}
              </div>
              <button class="pd-mini-btn ok" onclick="jumpDraft('${pdAttr(t.id)}')">Draft Close</button>
            </div>`).join('')}
        </div>` : '';

      const tix = activeCard.tickets || [];
      const tixHtml = tix.length ? tix.map(t => `
        <div class="ticket-row ${t.checked ? 'done' : ''}">
          <input type="checkbox" ${t.checked ? 'checked' : ''} onchange="toggleItem('ticket:${pdAttr(t.id)}', this.checked)">
          <div style="flex:1">
            <span class="badge ${esc(t.impact_tier)}">${esc(t.impact_tier)}</span>
            ${t.room ? `<span class="pill" style="padding:1px 7px">Rm ${esc(t.room)}</span>` : ''}
            ${t.outlook_reply_ping ? `<span class="badge P1">REPLY</span>` : ''}
            ${t.deprioritized ? `<span class="badge pd-status-flexible">BATCH CB</span>` : ''}
            ${t.url ? `<a href="${esc(t.url)}" target="_blank"><strong>#${esc(t.id)}</strong></a>` : `<strong>#${esc(t.id)}</strong>`}
            <span>${esc(t.subject_display)}</span>
            <div class="muted">${esc(t.status)} • ${esc(t.assignee)} • ${esc((t.impact_reasons || []).join(', '))}</div>
          </div>
          <button class="btn" onclick="jumpDraft('${pdAttr(t.id)}')">Draft</button>
        </div>`).join('')
        : '<div class="muted" style="padding:8px 0">No open Freshservice tickets mapped to this building (anchored via meetup, Teams chat, or manual stop).</div>';

      const gearHtml = (activeCard.gear_list || []).length
        ? `<div class="pill-list" style="margin-top:8px"><strong>Pack:</strong> ${activeCard.gear_list.map(g => `<span class="pill">${esc(g)}</span>`).join('')}</div>`
        : '';
      const prepHtml = (activeCard.prep_notes || []).length
        ? `<div class="muted" style="margin-top:4px"><strong>Site Notes &amp; Prep:</strong> ${esc(activeCard.prep_notes.join(' • '))}</div>`
        : '';

      ck.innerHTML = `
        <div class="row" style="align-items:flex-start">
          <div>
            <div class="pill-list" style="margin:0 0 6px">${statusBadges.join('')}</div>
            <h2 style="margin:0;font-size:1.25rem">${esc(activeCard.site)}</h2>
            <div class="muted" style="margin-top:2px">
              ${esc(activeCard.address || 'No street address on file')}
              ${activeCard.zone ? ' • ' + esc(activeCard.zone) + ' Feeder' : ''}
              • Est. Stay: ~${activeCard.stay_mins || 15}m
              (${activeCard.open_count}/${activeCard.total_count} tickets open)
            </div>
          </div>
          <div class="row" style="gap:6px">
            ${activeCard.site_maps_url ? `<a class="btn" href="${esc(activeCard.site_maps_url)}" target="_blank">Navigate</a>` : ''}
            <button class="btn primary" data-site="${pdAttr(activeCard.site)}" onclick="pdRouteAction('site_done', this.dataset.site)">✓ Mark Site Done &amp; Advance</button>
          </div>
        </div>
        <div class="pd-bar">
          <div class="row" style="gap:6px">
            ${activeCard.is_current_site
              ? `<button class="pd-mini-btn" onclick="pdRouteAction('clear_current', '')">Leave Site</button>`
              : `<button class="pd-mini-btn ok" data-site="${pdAttr(activeCard.site)}" onclick="pdRouteAction('set_current', this.dataset.site)">📍 I'm Here Now</button>`}
            <button class="pd-mini-btn warn" data-site="${pdAttr(activeCard.site)}" onclick="pdRouteAction('set_start', this.dataset.site)">Set Start #1</button>
            <button class="pd-mini-btn" data-site="${pdAttr(activeCard.site)}" data-pin="${pdAttr(activeCard.pinned_time || '')}" onclick="pdPinPrompt(this.dataset.site, this.dataset.pin)">🕒 ${activeCard.pinned_time ? 'Edit Pin' : 'Pin Time'}</button>
            <button class="pd-mini-btn bad" data-site="${pdAttr(activeCard.site)}" onclick="pdRouteAction('skip', this.dataset.site)">Skip</button>
          </div>
          <span class="muted">${activeCard.start_anchor_reason ? esc(activeCard.start_anchor_reason) : ''}</span>
        </div>
        ${gearHtml}
        ${prepHtml}
        <div class="pd-note-row">
          <input type="text" id="pd-checkin-note-input" value="${pdAttr(activeCard.check_in_note || '')}" placeholder="Quick check-in / room / front-office note for today...">
          <button class="pd-mini-btn" data-site="${pdAttr(activeCard.site)}" onclick="pdSaveNote(this.dataset.site)">Save Note</button>
        </div>
        ${meetupsHtml}
        ${qcHtml}
        ${commsHtml}
        <div class="pd-section-title">Actionable Tickets at ${esc(activeCard.site)} (${activeCard.open_count} open / ${activeCard.total_count} total)</div>
        ${tixHtml}
      `;
    }
  }

  // 7. Planned Route Overview (Right Rail)
  const plEl = document.getElementById('pd-planned-list');
  const plCnt = document.getElementById('pd-planned-count');
  if (plCnt) plCnt.textContent = `${activeCards.length} active`;
  if (plEl) {
    if (!activeCards.length) {
      plEl.innerHTML = '<div class="muted">All planned stops are complete or none synced yet.</div>';
    } else {
      plEl.innerHTML = activeCards.map((c, idx) => `
        <div class="pd-stop-item ${c.site === selSite ? 'selected' : ''} ${c.is_current_site ? 'onsite' : ''}" data-site="${pdAttr(c.site)}" onclick="pdSelectSite(this.dataset.site)">
          <div class="row">
            <div>
              <strong>#${idx + 1} ${esc(c.site)}</strong>
              ${c.is_current_site ? '<span class="badge ok">ON SITE</span>' : ''}
              ${c.is_start_anchor ? '<span class="badge P2">START</span>' : ''}
              ${c.p0_count ? `<span class="badge P0">P0:${c.p0_count}</span>` : ''}
              ${c.p1_count ? `<span class="badge P1">P1:${c.p1_count}</span>` : ''}
            </div>
            <span class="muted">${esc(c.eta_arrive_label || '')} (~${c.stay_mins || 15}m)</span>
          </div>
          <div class="muted" style="margin-top:3px">
            ${c.open_count} open ticket(s)
            ${c.open_comms_count ? ' • ' + c.open_comms_count + ' ask(s)' : ''}
            ${c.earliest_meetup_label ? ' • 🕒 ' + esc(c.earliest_meetup_label) : ''}
            ${idx > 0 && c.drive_from_prev_mins ? ' • +' + c.drive_from_prev_mins + 'm drive' : ''}
          </div>
          <div class="row" style="margin-top:6px;gap:5px;justify-content:flex-start" onclick="event.stopPropagation()">
            <button class="pd-mini-btn" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('move_up', this.dataset.site)">↑</button>
            <button class="pd-mini-btn" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('move_down', this.dataset.site)">↓</button>
            <button class="pd-mini-btn" data-site="${pdAttr(c.site)}" data-pin="${pdAttr(c.pinned_time || '')}" onclick="pdPinPrompt(this.dataset.site, this.dataset.pin)">Pin</button>
            <button class="pd-mini-btn ok" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('site_done', this.dataset.site)">Done</button>
            <button class="pd-mini-btn bad" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('skip', this.dataset.site)">Skip</button>
          </div>
        </div>`).join('');
    }
  }

  // 8. Missed / Emerging Sites Radar
  const radEl = document.getElementById('pd-radar-list');
  const radCnt = document.getElementById('pd-radar-count');
  const radar = pd.radar || [];
  if (radCnt) radCnt.textContent = `${radar.length} flagged`;
  if (radEl) {
    if (!radar.length) {
      radEl.innerHTML = '<div class="muted">All nearby corridor and primary-zone sites look covered.</div>';
    } else {
      radEl.innerHTML = radar.map(r => `
        <div class="pd-radar-item ${esc(r.category)}">
          <div class="row">
            <div>
              <span class="badge ${r.category === 'emerging' ? 'P0' : (r.category === 'corridor' ? 'P2' : 'P1')}">${esc(r.badge)}</span>
              <strong style="margin-left:4px">${esc(r.site)}</strong>
            </div>
            <div class="row" style="gap:4px">
              <button class="pd-mini-btn ok" data-site="${pdAttr(r.site)}" onclick="pdRouteAction('${r.already_in_route ? 'bump_next' : 'add_site'}', this.dataset.site)">${r.already_in_route ? 'Move Next' : '+ Add'}</button>
              <button class="pd-mini-btn" data-site="${pdAttr(r.site)}" onclick="pdSelectSite(this.dataset.site)">View</button>
            </div>
          </div>
          <div class="muted" style="margin-top:3px">${esc(r.reason)} (${r.open_count} open)</div>
        </div>`).join('');
    }
  }

  // 9. Collapsible General (Non-Site) Comms Drawer (IDEA-030 de-noised Route view)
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
            ${c.url ? `<a href="${esc(c.url)}" target="_blank"><strong>${esc(c.title_display)}</strong></a>` : `<strong>${esc(c.title_display)}</strong>`}
            <div class="muted">${esc(c.snippet_display)}</div>
          </div>
        </div>`).join('');
    } else {
      gcCard.style.display = 'none';
    }
  }

  // 10. Completed & Skipped Strip
  const compCard = document.getElementById('pd-completed-card');
  const compStrip = document.getElementById('pd-completed-strip');
  const skipStrip = document.getElementById('pd-skipped-strip');
  const compMeta = document.getElementById('pd-completed-meta');
  const compList = pd.completed_sites || [];
  const skipList = pd.skipped_sites || [];
  if (compCard && compStrip && skipStrip) {
    if (!compList.length && !skipList.length) {
      compCard.style.display = 'none';
    } else {
      compCard.style.display = 'block';
      if (compMeta) compMeta.textContent = `${compList.length} completed • ${skipList.length} skipped`;
      compStrip.innerHTML = compList.map(c => `
        <span class="pd-chip">
          <span class="badge ok" style="padding:1px 6px">✓</span>
          <span>${esc(c.site)}</span>
          <span class="muted">${esc(c.completed_label)}</span>
          <button class="pd-mini-btn" data-site="${pdAttr(c.site)}" onclick="pdRouteAction('site_reopen', this.dataset.site)">Reopen</button>
        </span>`).join('');
      skipStrip.innerHTML = skipList.map(s => `
        <span class="pd-chip">
          <span class="badge warn" style="padding:1px 6px">SKIP</span>
          <span>${esc(s.site)} (${s.open_count})</span>
          <button class="pd-mini-btn" data-site="${pdAttr(s.site)}" onclick="pdRouteAction('unskip', this.dataset.site)">Restore</button>
        </span>`).join('');
    }
  }
}

(function hookPhaseD() {
  if (typeof window.loadState === 'function' && !window.__phaseDHooked) {
    window.__phaseDHooked = true;
    const orig = window.loadState;
    window.loadState = async function(...args) {
      const res = await orig.apply(this, args);
      if (typeof STATE !== 'undefined' && STATE) {
        try { renderPhaseD(STATE); } catch (e) { console.error('Phase D render error:', e); }
      }
      return res;
    };
  }
  setTimeout(function() {
    if (typeof STATE !== 'undefined' && STATE) {
      try { renderPhaseD(STATE); } catch (e) {}
    }
  }, 450);
})();
</script>
"""


def inject_phase_d_dashboard(html: str) -> str:
    """Inject Phase D CSS, One-Pane Route HTML, and Controller JS into server.py DASHBOARD_HTML."""
    out = html
    if "/* Phase D Field-Friendly One-Pane Layout */" not in out:
        out = out.replace("</style>", PHASE_D_CSS + "\n</style>", 1)

    pane_pat = re.compile(r'<section id="pane-route" class="pane active">.*?</section>', re.S)
    if pane_pat.search(out):
        out = pane_pat.sub(lambda _m: PHASE_D_PANE_HTML.strip(), out, count=1)

    if "function renderPhaseD(" not in out:
        out = out.replace("</body>", PHASE_D_JS + "\n</body>", 1)
    return out
