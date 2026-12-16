"""Unified Navigation Shell & KB Studio Web UI for WorkPipeline."""
from __future__ import annotations

import re


def build_unified_nav(active: str = "dispatch") -> str:
    links = [
        ("dispatch", "Work Dispatch", "/"),
        ("kb", "KB Studio", "/kb"),
        ("insights", "Metrics, PD & Geo", "/insights"),
        ("sysadmin", "SysadminKit Control Plane", "/sysadmin/dashboard.html"),
        ("wiki", "SysadminKit Wiki", "/sysadmin/index.html"),
    ]
    nav_items = []
    for key, label, href in links:
        cls = "wp-nav-link active" if key == active else "wp-nav-link"
        nav_items.append(f'<a class="{cls}" href="{href}">{label}</a>')
    return (
        '<style id="wp-unified-nav-css">'
        '.wp-top-shell{position:sticky;top:0;z-index:9999;display:flex;flex-wrap:wrap;align-items:center;'
        'justify-content:space-between;gap:10px;padding:8px 16px;background:#090d14;border-bottom:1px solid #243044;'
        'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;font-size:13px;color:#e6edf3;max-width:100%;box-sizing:border-box}'
        '.wp-top-brand{font-weight:700;letter-spacing:.3px;color:#79c0ff;display:flex;align-items:center;gap:8px;min-width:0}'
        '.wp-top-links{display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-width:0}'
        '.wp-nav-link{color:#c9d1d9;text-decoration:none;padding:5px 11px;border-radius:7px;border:1px solid #263244;'
        'background:#121824;font-weight:600;transition:all .15s ease}'
        '.wp-nav-link:hover{border-color:#58a6ff;color:#ffffff}'
        '.wp-nav-link.active{background:#1f6feb;border-color:#58a6ff;color:#ffffff}'
        '@media(max-width:640px){.wp-top-shell{padding:6px 10px;gap:6px}.wp-nav-link{padding:4px 8px;font-size:12px}}'
        '</style>'
        '<div id="wp-unified-nav" class="wp-top-shell">'
        '<div class="wp-top-brand"><span>WorkPipeline Command Shell</span></div>'
        f'<div class="wp-top-links">{"".join(nav_items)}</div>'
        '</div>'
    )


def inject_unified_nav(html: str, active: str = "sysadmin") -> str:
    if 'id="wp-unified-nav"' in html:
        return html
    nav = build_unified_nav(active=active)
    m = re.search(r"<body[^>]*>", html, flags=re.I)
    if m:
        return html[: m.end()] + "\n" + nav + "\n" + html[m.end() :]
    return nav + "\n" + html


KB_STUDIO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>KB Studio — WorkPipeline</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 120 120'%3E%3Crect x='4' y='4' width='112' height='112' rx='24' fill='%230d1117' stroke='%2330363d' stroke-width='3'/%3E%3Cpath d='M60 20 C42 20 28 34 28 52 C28 74 60 100 60 100 C60 100 92 74 92 52 C92 34 78 20 60 20 Z' fill='none' stroke='%2358a6ff' stroke-width='6'/%3E%3Ccircle cx='60' cy='52' r='11' fill='%233fb950'/%3E%3C/svg%3E">
<link rel="alternate icon" type="image/svg+xml" href="/favicon.svg">
<style>
:root{--bg:#0d1117;--panel:#161b22;--card:#1c232d;--border:#30363d;--text:#e6edf3;--muted:#8b949e;--accent:#58a6ff;--ok:#3fb950;--warn:#d29922;--bad:#f85149}
*{box-sizing:border-box}
html,body{max-width:100%;overflow-x:clip}
body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;line-height:1.45}
header.subhdr{padding:14px 18px;background:var(--panel);border-bottom:1px solid var(--border);display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between}
h1{margin:0;font-size:1.15rem}
h3{margin:0 0 8px 0;font-size:0.98rem}
.muted{color:var(--muted);font-size:0.84rem;overflow-wrap:anywhere}
main{padding:14px 16px 40px;max-width:1380px;width:100%;margin:0 auto}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;min-width:0}
.row>*,.grid>*,.split>*{min-width:0}
.btn{background:#21262d;color:var(--text);border:1px solid var(--border);padding:6px 12px;border-radius:6px;cursor:pointer;font-size:0.84rem;text-decoration:none;font-weight:600}
.btn:hover{border-color:var(--accent)}
.btn.primary{background:var(--accent);color:#0d1117;border-color:var(--accent)}
.btn.ok{background:rgba(63,185,80,.2);border-color:var(--ok);color:#56d364}
.btn.warn{background:rgba(210,153,34,.2);border-color:var(--warn);color:#e3b341}
.badge{display:inline-block;padding:2px 8px;border-radius:12px;font-size:0.74rem;font-weight:700}
.badge.ok{background:rgba(63,185,80,.18);color:#56d364;border:1px solid var(--ok)}
.badge.warn{background:rgba(210,153,34,.2);color:#e3b341;border:1px solid var(--warn)}
.badge.bad{background:rgba(248,81,73,.2);color:#ff7b72;border:1px solid var(--bad)}
.badge.info{background:rgba(88,166,255,.16);color:#79c0ff;border:1px solid var(--accent)}
.tabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.tab-btn{background:var(--panel);color:var(--muted);border:1px solid var(--border);padding:8px 14px;border-radius:8px;cursor:pointer;font-weight:600}
.tab-btn.active{background:var(--accent);color:#0d1117;border-color:var(--accent)}
.pane{display:none}.pane.active{display:block}
.grid{display:grid;grid-template-columns:minmax(0,340px) minmax(0,1fr);gap:14px}
@media(max-width:960px){.grid{grid-template-columns:minmax(0,1fr)}}
.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:14px;margin-bottom:12px;min-width:0;max-width:100%}
.art-item{padding:10px;border:1px solid var(--border);border-radius:8px;background:var(--card);margin-bottom:8px;cursor:pointer;overflow-wrap:anywhere}
.art-item:hover,.art-item.selected{border-color:var(--accent)}
.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px}
@media(max-width:1050px){.split{grid-template-columns:minmax(0,1fr)}}
iframe.preview-frame{width:100%;max-width:100%;height:500px;background:#ffffff;border:1px solid var(--border);border-radius:8px}
textarea.code-box{width:100%;max-width:100%;height:500px;background:#0b0f16;color:#e6edf3;border:1px solid var(--border);border-radius:8px;padding:10px;font-family:Consolas,monospace;font-size:0.83rem;resize:vertical}
input[type=text],select{background:#0d1117;color:var(--text);border:1px solid var(--border);border-radius:6px;padding:6px 9px;font-size:0.85rem;max-width:100%}
.dropzone{border:2px dashed #3b4a62;border-radius:10px;padding:16px;text-align:center;background:#111722;cursor:pointer;margin-bottom:12px}
.dropzone.over{border-color:var(--accent);background:#152236}
.img-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,210px),1fr));gap:10px}
.img-card{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:6px}
.img-card img{width:100%;height:120px;object-fit:contain;background:#0a0d12;border-radius:6px;border:1px solid #252d3a}
.toast{position:fixed;bottom:18px;right:18px;background:#1f6feb;color:#fff;padding:10px 14px;border-radius:8px;font-weight:600;display:none;z-index:99999;box-shadow:0 6px 20px rgba(0,0,0,.4)}
pre.box{background:#0b0f16;border:1px solid var(--border);border-radius:8px;padding:12px;white-space:pre-wrap;font-size:0.84rem;overflow:auto}
</style>
</head>
<body>
""" + build_unified_nav(active="kb") + """
<header class="subhdr">
  <div>
    <h1>KB Studio — Live Preview, Freshservice HTML &amp; Drive Screenshot Workbench</h1>
    <div class="muted" id="kb-summary">Loading KB Studio...</div>
  </div>
  <div class="row">
    <button class="btn" onclick="syncDriveAll()">Mirror Outputs to Drive</button>
    <button class="btn primary" onclick="loadOverview()">Refresh</button>
  </div>
</header>

<main>
  <div class="tabs">
    <button class="tab-btn active" onclick="openPane('publish', this)">1. Ready-to-Publish &amp; Live Preview (<span id="cnt-ready">0</span>)</button>
    <button class="tab-btn" onclick="openPane('screenshots', this)">2. Drive Screenshot Drop-In (<span id="cnt-imgs">0</span>)</button>
    <button class="tab-btn" onclick="openPane('review', this)">3. Due-for-Review Queue (<span id="cnt-review">0</span>)</button>
  </div>

  <!-- PANE 1: READY TO PUBLISH + LIVE PREVIEW + COPY FRESHSERVICE HTML -->
  <section id="pane-publish" class="pane active">
    <div class="grid">
      <div>
        <div class="card">
          <div class="row" style="margin-bottom:8px">
            <h3>Generated Articles</h3>
            <select id="status-filter" onchange="renderArticleList()">
              <option value="all">All Statuses</option>
              <option value="ready">Ready to Publish</option>
              <option value="in_review">In Review</option>
              <option value="published">Published</option>
            </select>
          </div>
          <div id="article-list" class="muted">Loading articles...</div>
        </div>
      </div>

      <div>
        <div class="card">
          <div class="row" style="margin-bottom:10px">
            <div>
              <h3 id="ed-title">Select an article on the left</h3>
              <div id="ed-badges" class="muted"></div>
            </div>
            <div class="row">
              <button class="btn ok" onclick="copyFreshserviceHtml()">Copy Freshservice HTML</button>
              <button class="btn primary" onclick="saveArticleHtml()">Save, Re-Audit &amp; Mirror</button>
              <button class="btn" onclick="openPane('screenshots', document.querySelectorAll('.tab-btn')[1])">+ Drop Screenshot</button>
            </div>
          </div>

          <div class="row" style="margin-bottom:10px;padding:8px;background:#121720;border:1px solid var(--border);border-radius:8px">
            <div class="row" style="gap:6px">
              <label class="muted">Workflow:</label>
              <select id="ed-status">
                <option value="ready">Ready to Publish</option>
                <option value="in_review">In Review</option>
                <option value="published">Published</option>
              </select>
              <input type="text" id="ed-fs-url" placeholder="Optional Freshservice article URL..." style="width:260px;max-width:100%">
              <button class="btn" onclick="saveWorkflowStatus()">Update Status</button>
            </div>
            <div class="muted" id="ed-updated"></div>
          </div>

          <div class="split">
            <div>
              <div class="muted" style="margin-bottom:4px"><strong>Live Preview</strong> (Freshservice styling + resolved Drive images)</div>
              <iframe id="preview-frame" class="preview-frame" sandbox="allow-same-origin"></iframe>
            </div>
            <div>
              <div class="muted" style="margin-bottom:4px"><strong>Freshservice Code View HTML</strong> (paste directly into Freshservice)</div>
              <textarea id="html-editor" class="code-box" placeholder="Select an article to inspect or edit its Freshservice HTML fragment..."></textarea>
            </div>
          </div>
          <div id="audit-notes" class="muted" style="margin-top:8px"></div>
        </div>
      </div>
    </div>
  </section>

  <!-- PANE 2: DRIVE SCREENSHOT DROP-IN -->
  <section id="pane-screenshots" class="pane">
    <div class="card">
      <div class="row" style="margin-bottom:8px">
        <div>
          <h3>Drive Screenshot Drop-In (<span id="img-dir-label" class="muted">loading...</span>)</h3>
          <div class="muted">Target article for insertion: <strong id="target-art-label">None selected (pick one on Tab 1)</strong></div>
        </div>
        <div class="row">
          <label class="muted"><input type="checkbox" id="embed-inline-chk"> Embed inline base64 instead of [UPLOAD: filename]</label>
          <input type="text" id="img-filter" placeholder="Filter screenshots..." oninput="renderImages()">
        </div>
      </div>

      <div id="dropzone" class="dropzone" onclick="document.getElementById('file-input').click()">
        <strong>Drop PNG / JPG / WebP screenshots here</strong> or click to browse — EXIF metadata is stripped locally and saved straight into your Drive <code>kb-images</code> folder.
        <input type="file" id="file-input" accept="image/png,image/jpeg,image/webp,image/gif" multiple style="display:none" onchange="handleFiles(this.files)">
      </div>

      <div id="img-grid" class="img-grid"></div>
    </div>
  </section>

  <!-- PANE 3: DUE FOR REVIEW QUEUE -->
  <section id="pane-review" class="pane">
    <div class="card">
      <div class="row" style="margin-bottom:8px">
        <h3>Mirrored KB Articles Due for Review (Next 60 Days)</h3>
        <span id="mirror-stats-lbl" class="muted"></span>
      </div>
      <div id="review-list" class="muted">Loading renewals...</div>
      <pre id="review-brief-box" class="box" style="display:none;margin-top:10px"></pre>
    </div>
  </section>
</main>

<div id="toast" class="toast"></div>

<script>
let OVERVIEW = null;
let CURRENT = null;

function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function toast(msg){
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.style.display = 'block';
  clearTimeout(window.__t);
  window.__t = setTimeout(()=>{ t.style.display = 'none'; }, 3000);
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

async function loadOverview(){
  OVERVIEW = await api('/api/kb-studio/overview');
  const c = OVERVIEW.counts || {};
  document.getElementById('kb-summary').textContent =
    `Ready: ${c.ready||0} • In Review: ${c.in_review||0} • Published: ${c.published||0} • Due for Review: ${c.due_for_review||0} • Drive Screenshots: ${c.images||0}`;
  document.getElementById('cnt-ready').textContent = (OVERVIEW.ready_to_publish||[]).length;
  document.getElementById('cnt-imgs').textContent = c.images || 0;
  document.getElementById('cnt-review').textContent = c.due_for_review || 0;
  document.getElementById('img-dir-label').textContent = (OVERVIEW.images||{}).dir || '';
  renderArticleList();
  renderImages();
  renderReviews();
  if(!CURRENT && (OVERVIEW.ready_to_publish||[]).length){
    selectArticle(OVERVIEW.ready_to_publish[0].slug);
  }
}

function renderArticleList(){
  const flt = document.getElementById('status-filter').value;
  const rows = (OVERVIEW && OVERVIEW.ready_to_publish || []).filter(a => flt === 'all' || a.publish_status === flt);
  const el = document.getElementById('article-list');
  if(!rows.length){ el.innerHTML = '<div class="muted">No generated articles match this filter.</div>'; return; }
  el.innerHTML = rows.map(a=>`
    <div class="art-item ${CURRENT && CURRENT.slug===a.slug ? 'selected' : ''}" onclick="selectArticle('${esc(a.slug)}')">
      <div style="font-weight:700;margin-bottom:4px">${esc(a.title)}</div>
      <div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:4px">
        <span class="badge ${a.audience==='external'?'info':'warn'}">${esc(a.audience)}</span>
        <span class="badge ${a.publish_status==='published'?'ok':(a.publish_status==='in_review'?'warn':'info')}">${esc(a.publish_status)}</span>
        <span class="badge ${a.privacy_passed?'ok':'bad'}">DLP:${a.privacy_passed?'PASS':'CHECK'}</span>
        <span class="badge ${a.a11y_passed?'ok':'warn'}">WCAG:${a.a11y_passed?'PASS':a.a11y_issues+' issue'}</span>
      </div>
      <div class="muted">Images: ${a.image_count} • Updated: ${esc(a.updated_at)}</div>
    </div>`).join('');
}

async function selectArticle(slug){
  CURRENT = await api('/api/kb-studio/article?slug=' + encodeURIComponent(slug));
  document.getElementById('ed-title').textContent = CURRENT.title || slug;
  document.getElementById('target-art-label').textContent = CURRENT.title || slug;
  document.getElementById('ed-status').value = CURRENT.publish_status || 'ready';
  document.getElementById('ed-fs-url').value = CURRENT.freshservice_url || '';
  document.getElementById('ed-updated').textContent = 'Updated: ' + (CURRENT.updated_at || '');
  document.getElementById('html-editor').value = CURRENT.paste_html || '';
  document.getElementById('preview-frame').srcdoc = CURRENT.preview_html || '';
  const p = CURRENT.privacy || {};
  const a = CURRENT.a11y || {};
  document.getElementById('ed-badges').innerHTML =
    `<span class="badge info">${esc(CURRENT.audience)}</span> ` +
    `<span class="badge ${p.passed!==false?'ok':'bad'}">Privacy: ${p.passed!==false?'PASS':'BLOCKED'}</span> ` +
    `<span class="badge ${a.passed!==false?'ok':'warn'}">WCAG 2.1 AA: ${a.passed!==false?'PASS':(a.issues||[]).length+' issue(s)'}</span>`;
  const notes = [].concat(p.warnings||[], p.blockers||[], a.issues||[], a.warnings||[]);
  document.getElementById('audit-notes').textContent = notes.length ? 'Audit Notes: ' + notes.join(' | ') : 'Privacy Gate & WCAG 2.1 AA: All clear.';
  renderArticleList();
}

async function copyFreshserviceHtml(){
  const html = document.getElementById('html-editor').value;
  if(!html){ toast('Select an article first.'); return; }
  await navigator.clipboard.writeText(html);
  toast('Copied Freshservice HTML fragment to clipboard!');
}

async function saveArticleHtml(){
  if(!CURRENT){ toast('Select an article first.'); return; }
  const html = document.getElementById('html-editor').value;
  const res = await api('/api/kb-studio/article/save', {slug: CURRENT.slug, html});
  CURRENT = res;
  document.getElementById('html-editor').value = res.paste_html || '';
  document.getElementById('preview-frame').srcdoc = res.preview_html || '';
  toast(res.drive_mirrored ? 'Saved, re-audited & mirrored to Drive!' : 'Saved & re-audited locally.');
  await loadOverview();
  await selectArticle(CURRENT.slug);
}

async function saveWorkflowStatus(){
  if(!CURRENT) return;
  const status = document.getElementById('ed-status').value;
  const freshservice_url = document.getElementById('ed-fs-url').value.trim();
  await api('/api/kb-studio/article/status', {slug: CURRENT.slug, status, freshservice_url});
  toast('Updated publish status -> ' + status);
  await loadOverview();
  await selectArticle(CURRENT.slug);
}

function renderImages(){
  const q = (document.getElementById('img-filter').value || '').toLowerCase();
  const imgs = ((OVERVIEW && OVERVIEW.images && OVERVIEW.images.images) || []).filter(i => !q || i.name.toLowerCase().includes(q));
  const grid = document.getElementById('img-grid');
  if(!imgs.length){ grid.innerHTML = '<div class="muted">No screenshots found in Drive kb-images folder.</div>'; return; }
  grid.innerHTML = imgs.map(i=>`
    <div class="img-card">
      <img src="${esc(i.url)}" alt="${esc(i.alt_text || i.name)}" loading="lazy">
      <div style="font-weight:600;font-size:0.82rem;word-break:break-all">${esc(i.name)}</div>
      <div class="muted">${i.size_kb} KB</div>
      <input type="text" id="alt-${esc(i.name)}" value="${esc(i.alt_text||'')}" placeholder="WCAG alt text...">
      <div class="row">
        <button class="btn" onclick="genAlt('${esc(i.name)}')">AI Alt-Text</button>
        <button class="btn primary" onclick="insertImg('${esc(i.name)}')">Insert</button>
      </div>
    </div>`).join('');
}

async function genAlt(name){
  toast('Running local gemma3:4b vision alt-text...');
  const res = await api('/api/kb-studio/image/alt-text', {name, context_hint: CURRENT ? CURRENT.title : ''});
  const inp = document.getElementById('alt-' + name);
  if(inp && res.alt_text) inp.value = res.alt_text;
  toast('Generated WCAG alt text (' + (res.source||'local') + ')');
}

async function insertImg(name){
  if(!CURRENT){ toast('Select an article on Tab 1 first.'); return; }
  const inp = document.getElementById('alt-' + name);
  const alt_text = inp ? inp.value.trim() : '';
  const embed_inline = document.getElementById('embed-inline-chk').checked;
  const res = await api('/api/kb-studio/image/insert', {slug: CURRENT.slug, name, alt_text, caption: alt_text, embed_inline});
  CURRENT = res;
  toast('Inserted screenshot into ' + CURRENT.title + ' & mirrored to Drive!');
  openPane('publish', document.querySelectorAll('.tab-btn')[0]);
  await selectArticle(CURRENT.slug);
}

function handleFiles(files){
  Array.from(files||[]).forEach(file => {
    const reader = new FileReader();
    reader.onload = async () => {
      const res = await api('/api/kb-studio/image/upload', {filename: file.name, data_b64: reader.result});
      if(res.ok){
        toast('Uploaded ' + res.name + (res.exif_stripped ? ' (EXIF stripped)' : ''));
        await loadOverview();
      } else {
        toast('Upload error: ' + (res.error || 'unknown'));
      }
    };
    reader.readAsDataURL(file);
  });
}

const dz = document.getElementById('dropzone');
dz.addEventListener('dragover', e => { e.preventDefault(); dz.classList.add('over'); });
dz.addEventListener('dragleave', () => dz.classList.remove('over'));
dz.addEventListener('drop', e => { e.preventDefault(); dz.classList.remove('over'); handleFiles(e.dataTransfer.files); });

function renderReviews(){
  const rev = (OVERVIEW && OVERVIEW.due_for_review) || {};
  const st = rev.stats || {};
  document.getElementById('mirror-stats-lbl').textContent =
    `Mirrored: Int=${st.freshservice_internal||0} | Ext=${st.freshservice_external||0} | 2nd Brain=${st.second_brain_onenote||0}`;
  const items = rev.items || [];
  const el = document.getElementById('review-list');
  if(!items.length){
    el.innerHTML = '<div class="muted">No mirrored Freshservice KB articles are due for review in the next 60 days.</div>';
    return;
  }
  el.innerHTML = items.map(r=>`
    <div class="art-item" style="cursor:default">
      <div class="row">
        <div>
          <span class="badge ${r.overdue?'bad':'warn'}">${r.overdue?'OVERDUE':'DUE'} ${esc(r.review_due)}</span>
          <strong>${r.url ? `<a href="${esc(r.url)}" target="_blank">${esc(r.title)}</a>` : esc(r.title)}</strong>
          <span class="muted">(${esc(r.audience)})</span>
        </div>
        <div class="row">
          <button class="btn primary" onclick="runRenewalBrief('${esc(r.doc_id)}')">AI Renewal Brief</button>
          <button class="btn" onclick="queueRefresh('${esc(r.doc_id)}')">Queue Refresh Idea</button>
        </div>
      </div>
      <div class="muted" style="margin-top:4px">${esc(r.summary)}</div>
    </div>`).join('');
}

async function runRenewalBrief(docId){
  const box = document.getElementById('review-brief-box');
  box.style.display = 'block';
  box.textContent = 'Running local Ollama Renewal Brief...';
  const res = await api('/api/kb/review', {doc_id: docId});
  box.textContent = res.brief || res.error || 'No brief returned.';
}

async function queueRefresh(docId){
  const res = await api('/api/kb-studio/review/queue', {doc_id: docId});
  toast(res.ok ? `Queued Idea #${res.idea_id}: ${res.title}` : ('Error: ' + res.error));
  await loadOverview();
}

async function syncDriveAll(){
  const res = await api('/api/kb-studio/sync-drive', {});
  toast(res.ok ? `Mirrored ${res.count} folder(s) to Drive!` : ('Drive sync: ' + res.error));
}

loadOverview();
</script>
</body>
</html>
"""
