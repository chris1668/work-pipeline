"""Phase C Web UI: MCS 1 / Zone Ticket Metrics, Personal Development Tracker & Android Geofence Hub."""
from __future__ import annotations

from modules.work_kb.studio_ui import build_unified_nav

INSIGHTS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Metrics, PD &amp; Geofence — WorkPipeline</title>
<style>
:root{--bg:#0d1117;--panel:#161b22;--card:#1c232d;--border:#30363d;--text:#e6edf3;--muted:#8b949e;--accent:#58a6ff;--ok:#3fb950;--warn:#d29922;--bad:#f85149}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;line-height:1.45}
header.subhdr{padding:14px 18px;background:var(--panel);border-bottom:1px solid var(--border);display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between}
h1{margin:0;font-size:1.15rem}
h3{margin:0 0 8px 0;font-size:0.98rem}
.muted{color:var(--muted);font-size:0.84rem}
main{padding:14px 16px 44px;max-width:1360px;margin:0 auto}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between}
.btn{background:#21262d;color:var(--text);border:1px solid var(--border);padding:6px 12px;border-radius:6px;cursor:pointer;font-size:0.84rem;font-weight:600}
.btn:hover{border-color:var(--accent)}
.btn.primary{background:var(--accent);color:#0d1117;border-color:var(--accent)}
.btn.ok{background:rgba(63,185,80,.2);border-color:var(--ok);color:#56d364}
.tabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.tab-btn{background:var(--panel);color:var(--muted);border:1px solid var(--border);padding:8px 14px;border-radius:8px;cursor:pointer;font-weight:600}
.tab-btn.active{background:var(--accent);color:#0d1117;border-color:var(--accent)}
.pane{display:none}.pane.active{display:block}
.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:14px;margin-bottom:12px}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-bottom:12px}
.kpi{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:12px}
.kpi .val{font-size:1.55rem;font-weight:800;color:#79c0ff}
.split{display:grid;grid-template-columns:1fr 1fr;gap:12px}
@media(max-width:920px){.split{grid-template-columns:1fr}}
table{width:100%;border-collapse:collapse;font-size:0.85rem}
th,td{padding:8px;border-bottom:1px solid var(--border);text-align:left}
th{color:var(--muted);font-weight:600}
.bar-wrap{background:#0b0f16;border:1px solid var(--border);border-radius:6px;height:10px;overflow:hidden;min-width:90px}
.bar-fill{height:100%;background:var(--accent)}
.bar-fill.me{background:var(--ok)}
.badge{display:inline-block;padding:2px 8px;border-radius:12px;font-size:0.74rem;font-weight:700}
.badge.ok{background:rgba(63,185,80,.18);color:#56d364;border:1px solid var(--ok)}
.badge.info{background:rgba(88,166,255,.16);color:#79c0ff;border:1px solid var(--accent)}
.badge.warn{background:rgba(210,153,34,.2);color:#e3b341;border:1px solid var(--warn)}
input[type=text],input[type=date],select,textarea{background:#0d1117;color:var(--text);border:1px solid var(--border);border-radius:6px;padding:7px 9px;font-size:0.85rem}
textarea{width:100%;font-family:Consolas,monospace}
.goal-card{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:12px;margin-bottom:10px}
pre.box{background:#0b0f16;border:1px solid var(--border);border-radius:8px;padding:10px;white-space:pre-wrap;font-size:0.82rem;overflow:auto}
.toast{position:fixed;bottom:18px;right:18px;background:#1f6feb;color:#fff;padding:10px 14px;border-radius:8px;font-weight:600;display:none;z-index:99999}
</style>
</head>
<body>
""" + build_unified_nav(active="insights") + """
<header class="subhdr">
  <div>
    <h1>Ticket Metrics, Personal Development &amp; Android Geofence</h1>
    <div class="muted" id="ins-meta">Loading workspace...</div>
  </div>
  <div class="row">
    <button class="btn" id="safe-btn" onclick="toggleSafe()">Safe Screen: ON</button>
    <button class="btn primary" onclick="loadInsights()">Refresh</button>
  </div>
</header>

<main>
  <div class="tabs">
    <button class="tab-btn active" onclick="openPane('metrics', this)">1. Ticket Metrics (You vs. Zone &amp; Peers)</button>
    <button class="tab-btn" onclick="openPane('pd', this)">2. Personal Development (PD) Tracker</button>
    <button class="tab-btn" onclick="openPane('geo', this)">3. Android Geofence Webhook (Tasker / OwnTracks)</button>
  </div>

  <!-- TAB 1: TICKET METRICS -->
  <section id="pane-metrics" class="pane active">
    <div class="kpi-grid" id="metrics-kpis"></div>

    <div class="split">
      <div class="card">
        <div class="row" style="margin-bottom:8px">
          <h3 id="lb-title">Peer Comparison Leaderboard (30d Ledger)</h3>
          <span class="muted" id="lb-sub"></span>
        </div>
        <div id="lb-table" class="muted">Loading...</div>
      </div>

      <div class="card">
        <h3>Zone Workload by Site</h3>
        <div id="site-table" class="muted">Loading...</div>
      </div>
    </div>

    <div class="card">
      <div class="row" style="margin-bottom:6px">
        <h3>Import Freshservice Search Export (CSV / TSV)</h3>
        <input type="file" id="csv-file" accept=".csv,.tsv,.txt" onchange="uploadCsvFile(this.files)">
      </div>
      <div class="muted" style="margin-bottom:8px">
        Browser tabs sync automatically whenever you view Freshservice lists. To load full 30-day MCS 1 / Zone resolved metrics, export a filtered ticket CSV from Freshservice and upload or paste it below.
      </div>
      <textarea id="csv-paste" rows="4" placeholder="Paste Freshservice CSV/TSV rows here (Ticket ID, Subject, Agent, Group, Location, Status, Priority)..."></textarea>
      <div class="row" style="margin-top:8px">
        <span class="muted">Stored strictly locally in gitignored <code>metrics_ledger.json</code>.</span>
        <button class="btn primary" onclick="importCsvText()">Import CSV Rows</button>
      </div>
    </div>
  </section>

  <!-- TAB 2: PERSONAL DEVELOPMENT TRACKER -->
  <section id="pane-pd" class="pane">
    <div class="split">
      <div class="card">
        <h3>Add PD Goal</h3>
        <div style="display:flex;flex-direction:column;gap:8px">
          <input type="text" id="pd-title" placeholder="Goal title (e.g., Master Jamf Pro / Intune automation or lead cross-zone training)">
          <div class="row">
            <select id="pd-cat" style="flex:1">
              <option value="technical">Technical Goal</option>
              <option value="soft_skill">Soft Skill</option>
            </select>
            <input type="date" id="pd-target" style="flex:1">
          </div>
          <input type="text" id="pd-desc" placeholder="Success criteria or supervisor note (optional)">
          <button class="btn primary" onclick="addGoal()">+ Add Goal</button>
        </div>
      </div>

      <div class="card">
        <div class="row" style="margin-bottom:6px">
          <h3>Sync Shared PD Word Doc (.docx) / OneDrive Tab</h3>
          <input type="file" id="pd-docx-file" accept=".docx,.md,.txt" onchange="uploadPdDocx(this.files)">
        </div>
        <div class="muted" style="margin-bottom:8px">
          Upload your shared PD Word doc directly here, or keep your OneDrive / Word Online PD tab pinned in Chrome Work Profile for passive read-only sync.
        </div>
        <div id="pd-synced-docs" class="muted">No PD documents synced yet.</div>
        <div id="pd-suggested-goals" style="margin-top:8px"></div>
      </div>
    </div>

    <div class="card">
      <div class="row" style="margin-bottom:10px">
        <h3>Active PD Goals (Technical &amp; Soft Skills)</h3>
        <div class="row">
          <button class="btn ok" onclick="copyBossSummary()">Copy Boss Check-In Summary</button>
        </div>
      </div>
      <div id="pd-goals-list" class="muted">No PD goals added yet.</div>
    </div>

    <div class="card">
      <h3>Recent Wins Ready to Link as PD Evidence</h3>
      <div class="muted" style="margin-bottom:8px">Auto-pulled from your checked-off Dispatch tickets and WCAG-passing KB Studio articles (PII-scrubbed).</div>
      <div id="pd-wins-list" class="muted">None found yet.</div>
    </div>
  </section>

  <!-- TAB 3: ANDROID GEOFENCE WEBHOOK -->
  <section id="pane-geo" class="pane">
    <div class="card" style="border-left:3px solid #3fb950">
      <div class="row">
        <div>
          <h3>Live Field Site Status: <span id="geo-current" style="color:#56d364">Not at a school</span></h3>
          <div class="muted">Home/off-campus coordinates are never stored. Entering a school geofence automatically pins that site to the top of your Dispatch route.</div>
        </div>
        <div class="row">
          <select id="geo-test-site"></select>
          <button class="btn ok" onclick="testGeofence('enter')">Simulate Arrive</button>
          <button class="btn" onclick="testGeofence('leave')">Simulate Leave</button>
        </div>
      </div>
    </div>

    <div class="split">
      <div class="card">
        <h3>Tasker / OwnTracks Webhook Setup</h3>
        <div class="muted" style="margin-bottom:8px">
          Webhook Endpoint: <code id="geo-url"></code><br>
          Token Status: <strong id="geo-tok-hint"></strong> (run <code>work_cli.py dispatch geo-token --show</code> locally on DESKTOP to view/copy the full token — never exposed in browser HTML).
        </div>
        <div class="muted"><strong>Tasker HTTP Request (POST JSON):</strong></div>
        <pre class="box" id="tasker-snippet"></pre>
        <div class="muted"><strong>OwnTracks HTTP Mode:</strong></div>
        <pre class="box" id="owntracks-snippet"></pre>
        <div class="muted">
          <strong>Recommended Android Transport:</strong> Use Tailscale (<code>tailscale serve</code> on DESKTOP -> zero Cloudflare OTP friction, stays 100% private) OR add a Cloudflare Access Service Token policy for <code>/api/location/geofence</code>.
        </div>
      </div>

      <div class="card">
        <h3>Today's Site Arrivals &amp; Departures</h3>
        <div id="geo-events" class="muted">No geofence events received today.</div>
      </div>
    </div>
  </section>
</main>

<div id="toast" class="toast"></div>

<script>
let SAFE_SCREEN = true;
let DATA = null;

function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function toast(msg){
  const t=document.getElementById('toast');
  t.textContent=msg; t.style.display='block';
  clearTimeout(window.__t); window.__t=setTimeout(()=>t.style.display='none', 3000);
}
function openPane(id, btn){
  document.querySelectorAll('.pane').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.getElementById('pane-'+id).classList.add('active');
  if(btn) btn.classList.add('active');
}
async function api(url, body){
  const opt = body !== undefined ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {};
  const r = await fetch(url, opt);
  return await r.json();
}
function toggleSafe(){
  SAFE_SCREEN = !SAFE_SCREEN;
  document.getElementById('safe-btn').textContent = 'Safe Screen: ' + (SAFE_SCREEN ? 'ON' : 'OFF');
  loadInsights();
}

async function loadInsights(){
  DATA = await api('/api/insights/overview?safe=' + (SAFE_SCREEN ? '1' : '0'));
  const m = DATA.metrics || {};
  document.getElementById('ins-meta').textContent =
    `Ledger: ${m.ledger_total_tickets||0} tickets • Zone: ${m.zone_team_label||''} • Peer Tier: ${m.peer_group_label||''} • Active Site: ${(DATA.geofence||{}).current_site || 'None'}`;
  renderMetrics(m);
  renderPd(DATA.pd || {});
  renderGeo(DATA.geofence || {});
}

function renderMetrics(m){
  const me = m.me || {};
  const za = m.zone_avg || {};
  const pa = m.peer_tier_avg || {};
  document.getElementById('metrics-kpis').innerHTML = `
    <div class="kpi"><div class="muted">Your Open / Resolved (30d)</div><div class="val">${me.open||0} / ${me.resolved||0}</div><div class="muted">High-impact P0/P1: ${me.high_impact||0}</div></div>
    <div class="kpi"><div class="muted">${esc(m.zone_team_label||'Zone')} Peer Avg</div><div class="val">${za.open||0} / ${za.resolved||0}</div><div class="muted">Across ${m.zone_peer_count||0} zone peer(s)</div></div>
    <div class="kpi"><div class="muted">${esc(m.peer_group_label||'Peer Tier')} Avg</div><div class="val">${pa.open||0} / ${pa.resolved||0}</div><div class="muted">Across ${m.all_peer_count||0} peer(s)</div></div>
    <div class="kpi"><div class="muted">Total Tracked (30d Window)</div><div class="val">${m.window_tickets||0}</div><div class="muted">Updated: ${esc(m.updated_at)}</div></div>`;

  const lb = m.leaderboard || [];
  document.getElementById('lb-sub').textContent = SAFE_SCREEN ? 'Safe Screen: peer names anonymized' : 'Full names visible';
  const maxTot = Math.max(1, ...lb.map(x => x.total || 0));
  document.getElementById('lb-table').innerHTML = lb.length ? `
    <table><thead><tr><th>Tech</th><th>Scope</th><th>Open</th><th>Resolved</th><th>P0/P1</th><th>Volume</th></tr></thead><tbody>
    ${lb.map(a => `<tr>
      <td><strong>${esc(a.display_name)}</strong></td>
      <td><span class="badge ${a.is_me?'ok':(a.in_zone?'info':'warn')}">${a.is_me?'YOU':(a.in_zone?'Zone':'Peer')}</span></td>
      <td>${a.open}</td><td>${a.resolved}</td><td>${a.high_impact}</td>
      <td><div class="bar-wrap"><div class="bar-fill ${a.is_me?'me':''}" style="width:${Math.round((a.total/maxTot)*100)}%"></div></div></td>
    </tr>`).join('')}</tbody></table>` : '<div class="muted">Sync Freshservice or import a CSV export to populate peer metrics.</div>';

  const sb = m.site_breakdown || [];
  document.getElementById('site-table').innerHTML = sb.length ? `
    <table><thead><tr><th>Site</th><th>Open</th><th>Resolved</th><th>P0/P1</th><th>Total</th></tr></thead><tbody>
    ${sb.map(s => `<tr><td>${esc(s.site)}</td><td>${s.open}</td><td>${s.resolved}</td><td>${s.high_impact}</td><td>${s.total}</td></tr>`).join('')}
    </tbody></table>` : '<div class="muted">No site ticket counts recorded yet.</div>';
}

async function importCsvText(){
  const txt = document.getElementById('csv-paste').value.trim();
  if(!txt){ toast('Paste CSV rows or select a CSV file first.'); return; }
  const res = await api('/api/metrics/import-csv', {csv_text: txt});
  if(res.ok){
    document.getElementById('csv-paste').value = '';
    toast(`Imported ${res.imported_rows} ticket(s) into local metrics ledger!`);
    await loadInsights();
  } else {
    toast('CSV error: ' + (res.error || 'failed'));
  }
}

function uploadCsvFile(files){
  if(!files || !files[0]) return;
  const r = new FileReader();
  r.onload = async () => {
    document.getElementById('csv-paste').value = r.result;
    await importCsvText();
  };
  r.readAsText(files[0]);
}

function renderPd(pd){
  const docs = pd.synced_docs || [];
  document.getElementById('pd-synced-docs').innerHTML = docs.length ? docs.map(d => `
    <div style="padding:6px 0;border-bottom:1px solid var(--border)">
      <strong>${esc(d.title)}</strong> <span class="badge info">${esc(d.source_kind)}</span>
      <span class="muted">(${d.char_count} chars • ${esc(d.synced_at)})</span>
    </div>`).join('') : '<div class="muted">No PD documents synced yet.</div>';

  const goals = pd.goals || [];
  document.getElementById('pd-goals-list').innerHTML = goals.length ? goals.map(g => `
    <div class="goal-card">
      <div class="row" style="margin-bottom:6px">
        <div>
          <span class="badge ${g.category==='technical'?'info':'warn'}">${g.category==='technical'?'Technical':'Soft Skill'}</span>
          <strong>${esc(g.title)}</strong>
          ${g.target_date ? `<span class="muted">• Target ${esc(g.target_date)}</span>` : ''}
        </div>
        <div class="row">
          <input type="range" min="0" max="100" step="5" value="${g.progress||0}" onchange="setProgress(${g.id}, this.value)">
          <strong>${g.progress||0}%</strong>
          <button class="btn" onclick="delGoal(${g.id})">Delete</button>
        </div>
      </div>
      ${g.description ? `<div class="muted" style="margin-bottom:6px">${esc(g.description)}</div>` : ''}
      <div class="row" style="gap:6px;margin-bottom:6px">
        <input type="text" id="ev-${g.id}" placeholder="Log concrete progress / evidence bullet..." style="flex:1">
        <button class="btn ok" onclick="addEvidence(${g.id})">+ Log Evidence</button>
      </div>
      ${(g.evidence||[]).length ? `<ul style="margin:4px 0 0 18px;padding:0;font-size:0.84rem">${g.evidence.slice(0,5).map(e=>`<li><span class="muted">[${esc(e.date)}]</span> ${esc(e.note)}</li>`).join('')}</ul>` : ''}
    </div>`).join('') : '<div class="muted">Add your technical and soft-skill PD goals above or upload your shared Word doc.</div>';

  const wins = pd.recent_wins || [];
  const goalOpts = goals.map(g => `<option value="${g.id}">${esc(g.title.slice(0,48))}</option>`).join('');
  document.getElementById('pd-wins-list').innerHTML = wins.length ? wins.map((w, idx) => `
    <div class="row" style="padding:6px 0;border-bottom:1px solid var(--border)">
      <div style="flex:1"><span class="badge info">${esc(w.source)}</span> ${esc(w.note)}</div>
      ${goals.length ? `<div class="row"><select id="win-goal-${idx}">${goalOpts}</select><button class="btn" onclick="linkWin(${idx})">Add to Goal</button></div>` : ''}
    </div>`).join('') : '<div class="muted">Complete Dispatch tickets or build KB Studio articles to auto-populate recent wins.</div>';
}

async function addGoal(){
  const title = document.getElementById('pd-title').value.trim();
  if(!title){ toast('Enter a goal title.'); return; }
  await api('/api/pd/goal/add', {
    title,
    category: document.getElementById('pd-cat').value,
    target_date: document.getElementById('pd-target').value,
    description: document.getElementById('pd-desc').value.trim(),
  });
  document.getElementById('pd-title').value = '';
  document.getElementById('pd-desc').value = '';
  toast('Added PD goal!');
  await loadInsights();
}

async function setProgress(id, val){
  await api('/api/pd/goal/update', {goal_id: id, progress: Number(val)});
  toast('Updated goal progress -> ' + val + '%');
  await loadInsights();
}

async function addEvidence(id){
  const inp = document.getElementById('ev-' + id);
  const note = inp ? inp.value.trim() : '';
  if(!note) return;
  await api('/api/pd/goal/update', {goal_id: id, evidence_note: note, evidence_source: 'manual'});
  toast('Logged PD evidence!');
  await loadInsights();
}

async function linkWin(idx){
  const w = (DATA && DATA.pd && DATA.pd.recent_wins || [])[idx];
  const sel = document.getElementById('win-goal-' + idx);
  if(!w || !sel) return;
  await api('/api/pd/goal/update', {goal_id: Number(sel.value), evidence_note: w.note, evidence_source: w.source});
  toast('Linked win to PD goal!');
  await loadInsights();
}

async function delGoal(id){
  await api('/api/pd/goal/delete', {goal_id: id});
  toast('Removed goal.');
  await loadInsights();
}

function uploadPdDocx(files){
  if(!files || !files[0]) return;
  const f = files[0];
  const r = new FileReader();
  r.onload = async () => {
    const res = await api('/api/pd/import-docx', {filename: f.name, data_b64: r.result});
    if(res.ok){
      toast(`Synced ${res.title} (${res.char_count} chars)`);
      const sug = res.suggested_goals || [];
      document.getElementById('pd-suggested-goals').innerHTML = sug.length ?
        '<div class="muted" style="margin-bottom:4px">Detected candidate goals from doc (click to add):</div>' +
        sug.map(s => `<button class="btn" style="margin:3px" onclick="quickAddGoal('${esc(s.title)}','${esc(s.category)}')">+ ${esc(s.title.slice(0,65))}</button>`).join('') : '';
      await loadInsights();
    } else {
      toast('Upload error: ' + (res.error || 'failed'));
    }
  };
  r.readAsDataURL(f);
}

async function quickAddGoal(title, category){
  await api('/api/pd/goal/add', {title, category});
  toast('Added goal from PD doc!');
  await loadInsights();
}

async function copyBossSummary(){
  const txt = (DATA && DATA.pd && DATA.pd.boss_summary) || '';
  if(!txt){ toast('No goals to summarize yet.'); return; }
  await navigator.clipboard.writeText(txt);
  toast('Copied Boss Check-In Summary to clipboard!');
}

function renderGeo(g){
  document.getElementById('geo-current').textContent = g.current_site || 'Not at a school';
  document.getElementById('geo-url').textContent = g.webhook_url || '';
  document.getElementById('geo-tok-hint').textContent = g.token_hint || '';
  const sel = document.getElementById('geo-test-site');
  if(!sel.options.length){
    sel.innerHTML = (g.sites || []).map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
  }
  const sampleSite = (g.sites && g.sites[0]) || 'North High School';
  document.getElementById('tasker-snippet').textContent =
`URL: ${g.webhook_url}
Headers: Content-Type: application/json | X-Geo-Token: <GEO_TOKEN>
Body: {"site": "${sampleSite}", "event": "enter"}`;
  document.getElementById('owntracks-snippet').textContent =
`Mode: HTTP
URL: ${g.webhook_url}
Auth: Username=phone | Password=<GEO_TOKEN>
Regions: Name each OwnTracks Region after the exact school name (e.g. "${sampleSite}")`;

  const evs = g.events || [];
  document.getElementById('geo-events').innerHTML = evs.length ? `
    <table><thead><tr><th>Time</th><th>Event</th><th>Site</th><th>Source</th></tr></thead><tbody>
    ${evs.map(e => `<tr><td>${esc(e.time)}</td><td><span class="badge ${e.event==='enter'?'ok':'warn'}">${esc(e.event)}</span></td><td>${esc(e.site)}</td><td class="muted">${esc(e.source)} (${esc(e.method)})</td></tr>`).join('')}
    </tbody></table>` : '<div class="muted">No geofence events received today.</div>';
}

async function testGeofence(ev){
  const site = document.getElementById('geo-test-site').value;
  await api('/api/location/simulate', {site, event: ev});
  toast(`Simulated ${ev} -> ${site}`);
  await loadInsights();
}

loadInsights();
</script>
</body>
</html>
"""
