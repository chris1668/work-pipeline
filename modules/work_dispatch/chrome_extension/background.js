const API_BASE = "http://127.0.0.1:8788";
const ALARM_NAME = "work_dispatch_poll";

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create(ALARM_NAME, { periodInMinutes: 4 });
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create(ALARM_NAME, { periodInMinutes: 4 });
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    syncAllWorkTabs();
  }
});

// Passive KB mirroring whenever you naturally open a Freshservice Solutions article
chrome.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
  if (changeInfo.status !== "complete" || !tab || !tab.url) return;
  const u = tab.url.toLowerCase();
  if (u.includes("freshservice.com") && (u.includes("/solutions/articles/") || u.includes("/a/solutions/"))) {
    const cfg = await getCfg();
    if (cfg.token && cfg.passiveKb !== false) {
      setTimeout(() => mirrorSingleTab(tab, "auto"), 2500);
    }
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === "SYNC_ALL") {
    syncAllWorkTabs().then(sendResponse).catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true;
  }
  if (msg.type === "MIRROR_ACTIVE") {
    chrome.tabs.query({ active: true, currentWindow: true }).then(async (tabs) => {
      if (!tabs.length) return sendResponse({ ok: false, error: "No active tab." });
      const res = await mirrorSingleTab(tabs[0], msg.sourceType || "auto");
      sendResponse(res);
    }).catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true;
  }
});

async function getCfg() {
  return await chrome.storage.local.get(["token", "myTicketsUrl", "passiveKb", "lastReport"]);
}

async function postIngest(token, payload) {
  const r = await fetch(`${API_BASE}/api/ingest`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Dispatch-Token": token || ""
    },
    body: JSON.stringify(payload)
  });
  return await r.json();
}

function classifyTab(tab) {
  const u = (tab.url || "").toLowerCase();
  const t = (tab.title || "").toLowerCase();
  if (!u.startsWith("http")) return null;
  if (u.includes("127.0.0.1:8788")) return null;
  if (u.includes("freshservice.com/a/tickets")) return "freshservice_tickets";
  if (u.includes("freshservice.com") && u.includes("/catalog")) return "service_catalog";
  if (u.includes("appsstatus") || (u.includes("status") && (u.includes("freshservice") || u.includes("microsoft") || u.includes("office") || u.includes("google") || u.includes("clever") || u.includes("classlink") || t.includes("status") || u.includes("statuspage")))) return "freshservice_status";
  if (u.includes("outlook.office") || u.includes("outlook.cloud.microsoft")) return "outlook_web";
  if (u.includes("teams.microsoft.com") || u.includes("teams.cloud.microsoft")) return "teams_web";
  if (u.includes("onenote") || t.includes("onenote") || t.includes("day-to-day support")) return "second_brain_onenote";
  if (u.includes("software") || t.includes("approved software") || t.includes("software list")) return "approved_software";
  if ((u.includes("sharepoint.com") || u.includes("onedrive") || u.includes("officeapps.live.com")) && (t.includes("personal development") || t.includes("pd ") || t.includes("growth") || t.includes("goals"))) return "pd_onedrive";
  return null;
}

// In-page read-only DOM extractor (never clicks or mutates anything)
function extractPageSnapshot(tabKind) {
  const url = location.href;
  const title = document.title || "";
  const bodyText = (document.body && document.body.innerText) ? document.body.innerText : "";
  const lowerUrl = url.toLowerCase();

  // Detect Microsoft Entra / Freshservice login timeout
  if (
    lowerUrl.includes("login.microsoftonline.com") ||
    lowerUrl.includes("/login") ||
    (document.querySelector('input[type="password"]') && bodyText.length < 2500)
  ) {
    return { needs_login: true, url };
  }

  if (tabKind === "freshservice_tickets") {
    const tickets = [];
    const seen = new Set();

    // Detect table header column indexes dynamically
    const headers = Array.from(document.querySelectorAll("table thead th, [role='columnheader']"))
      .map((el) => (el.innerText || "").trim().toLowerCase());
    const idxOf = (names) => headers.findIndex((h) => names.some((n) => h.includes(n)));
    const colRoom = idxOf(["room"]);
    const colSubject = idxOf(["subject"]);
    const colAssigned = idxOf(["assigned", "agent"]);
    const colLocation = idxOf(["location", "school", "site", "department"]);
    const colStatus = idxOf(["status"]);
    const colPriority = idxOf(["priority"]);
    const colGroup = idxOf(["group"]);
    const colState = idxOf(["state"]);
    const colModified = idxOf(["last modified", "modified"]);

    const rows = Array.from(document.querySelectorAll("table tbody tr, [role='row']"));
    for (const row of rows) {
      const rowText = (row.innerText || "").replace(/\s+/g, " ").trim();
      const idMatch = rowText.match(/#?((?:INC|SR|REQ|CHG|PRB)-\d+|\b\d{5,8}\b)/i);
      const linkEl = row.querySelector("a[href*='/tickets/']");
      let href = linkEl ? linkEl.href : "";
      let tid = idMatch ? idMatch[1].toUpperCase() : "";
      if (!tid && href) {
        const m = href.match(/tickets\/(\d+)/i);
        if (m) tid = m[1];
      }
      if (!tid || seen.has(tid)) continue;
      seen.add(tid);

      const cells = Array.from(row.querySelectorAll("td, [role='gridcell']")).map((c) => (c.innerText || "").replace(/\s+/g, " ").trim());
      const subject = (colSubject >= 0 && cells[colSubject]) || (linkEl && linkEl.innerText.trim()) || rowText.slice(0, 140);
      const room = (colRoom >= 0 && cells[colRoom]) ? cells[colRoom] : "";
      const assignee = (colAssigned >= 0 && cells[colAssigned]) ? cells[colAssigned] : "";
      const site = (colLocation >= 0 && cells[colLocation]) ? cells[colLocation] : "";
      const status = (colStatus >= 0 && cells[colStatus]) ? cells[colStatus] : "Open";
      const priority = (colPriority >= 0 && cells[colPriority]) ? cells[colPriority] : "Medium";
      const group = (colGroup >= 0 && cells[colGroup]) ? cells[colGroup] : "";
      const stateTxt = (colState >= 0 && cells[colState]) ? cells[colState] : "";
      const modTxt = (colModified >= 0 && cells[colModified]) ? cells[colModified] : "";
      let daysWaiting = 0;
      let updatedIso = "";
      if (modTxt) {
        const parsed = Date.parse(modTxt);
        if (!Number.isNaN(parsed)) {
          daysWaiting = Math.max(0, Math.floor((Date.now() - parsed) / 86400000));
          updatedIso = new Date(parsed).toISOString().slice(0, 19);
        }
      }

      const numMatch = tid.match(/(\d+)/);
      if (!href && numMatch) {
        href = `${location.origin}/a/tickets/${numMatch[1]}`;
      }

      tickets.push({
        id: tid,
        url: href,
        subject: subject.replace(/\s+/g, " ").trim(),
        snippet: [room ? `Room: ${room}` : "", stateTxt ? `State: ${stateTxt}` : ""].filter(Boolean).join(" | "),
        days_waiting: daysWaiting,
        updated_at: updatedIso,
        room,
        site,
        group,
        assignee: assignee || "Unassigned",
        status,
        priority
      });
    }

    // Single-ticket detail view fallback: capture conversation & internal notes (e.g. SDS delivery staging)
    const detailIdMatch = url.match(/\/tickets\/(\d+)/i);
    if (tickets.length === 0 && detailIdMatch) {
      const tid = detailIdMatch[1];
      const subjEl = document.querySelector("h1, [data-test-id*='subject'], .ticket-subject");
      const noteNodes = Array.from(document.querySelectorAll(
        ".conversation-item, .note-body, .private-note, [data-test-id*='note'], [data-test-id*='conversation'], article"
      ));
      const notesText = (noteNodes.length
        ? noteNodes.slice(-8).map((n) => (n.innerText || "").replace(/\s+/g, " ").trim()).join(" | ")
        : bodyText.slice(0, 1800)
      ).slice(0, 1200);
      const statusMatch = bodyText.match(/\bStatus\s*[:\n]\s*(Open|Pending|Waiting[^\n]{0,25}|In Progress|Resolved|Closed|Cancelled|Completed)\b/i);
      tickets.push({
        id: tid,
        url,
        subject: ((subjEl && subjEl.innerText) || title || `Ticket #${tid}`).replace(/\s+/g, " ").trim().slice(0, 160),
        snippet: notesText.slice(0, 500),
        internal_notes: notesText,
        status: statusMatch ? statusMatch[1].trim() : "Open"
      });
      return { needs_login: false, url, full_list_snapshot: false, tickets };
    }

    return {
      needs_login: false,
      url,
      source_view_url: url.split("?")[0],
      full_list_snapshot: rows.length >= 2 && tickets.length >= 1,
      tickets
    };
  }

  if (tabKind === "freshservice_status") {
    const alerts = [];
    const seenKeys = new Set();
    const badRe = /\b(outage|degraded|disruption|incident|investigating|identified|monitoring|major|partial outage|service down|experiencing issues|unavailable|maintenance)\b/i;
    const okRe = /\b(all systems operational|no incidents|100%\s*operational|fully operational|resolved)\b/i;
    const genericTitleRe = /^(?:active\s+)?(?:service\s+status\s+alert|service\s+alert|status\s+alert|investigating|identified|monitoring|incident|outage|degraded(?:\s+performance)?|major\s+outage|partial\s+outage)$/i;

    const degradedComponents = [];
    const seenComp = new Set();
    for (const el of document.querySelectorAll("[data-component-status], .component-inner-container, .component-container, [class*='component-row'], [class*='componentStatus']")) {
      const txt = (el.innerText || "").replace(/\s+/g, " ").trim();
      if (!txt || txt.length > 140) continue;
      const stAttr = (el.getAttribute("data-component-status") || "").toLowerCase();
      if (stAttr === "operational" || okRe.test(txt)) continue;
      if (stAttr || badRe.test(txt)) {
        const compName = txt.replace(/\b(degraded\s+performance|partial\s+outage|major\s+outage|under\s+maintenance|operational)\b/ig, "").replace(/[-:|]+$/g, "").trim();
        if (compName && !seenComp.has(compName.toLowerCase())) {
          seenComp.add(compName.toLowerCase());
          degradedComponents.push(compName);
        }
      }
      if (degradedComponents.length >= 8) break;
    }

    const pushAlert = (obj) => {
      const rawTitle = String(obj.title || "").replace(/\s+/g, " ").trim();
      if (!rawTitle || okRe.test(rawTitle)) return;
      const key = `${rawTitle.toLowerCase().slice(0, 70)}|${String(obj.summary || "").toLowerCase().slice(0, 50)}`;
      if (seenKeys.has(key)) return;
      seenKeys.add(key);
      alerts.push({
        title: rawTitle.slice(0, 180),
        status: obj.status || "active",
        status_phase: obj.status_phase || "",
        severity: obj.severity || "",
        service: obj.service || "",
        affected_components: Array.isArray(obj.affected_components) ? obj.affected_components.slice(0, 6) : degradedComponents.slice(0, 6),
        summary: String(obj.summary || "").replace(/\s+/g, " ").trim().slice(0, 320),
        who_affected: String(obj.who_affected || "").replace(/\s+/g, " ").trim().slice(0, 180),
        updated_at: String(obj.updated_at || "").trim().slice(0, 64),
        page_title: title.slice(0, 120),
        url: obj.url || url,
        source: "status_page",
      });
    };

    const incidentEls = Array.from(document.querySelectorAll(
      ".unresolved-incident, .incident-container, .incident, .status-incident, [class*='incident-card'], [role='alert'], article"
    ));
    for (const el of incidentEls) {
      const rawText = (el.innerText || "").trim();
      if (!rawText || rawText.length < 10 || okRe.test(rawText.slice(0, 140))) continue;
      if (!badRe.test(rawText) && !el.matches(".unresolved-incident, [role='alert']")) continue;
      const headEl = el.querySelector("h1, h2, h3, h4, .incident-title, .actual-title, a[href*='incident'], strong");
      let incTitle = ((headEl && headEl.innerText) || "").replace(/\s+/g, " ").trim();
      const linesIn = rawText.split(/\r?\n/).map((l) => l.trim()).filter((l) => l.length > 3);
      if (!incTitle || genericTitleRe.test(incTitle)) {
        const better = linesIn.find((l) => !genericTitleRe.test(l) && l.length > 8);
        if (better) incTitle = better;
      }
      const phaseMatch = rawText.match(/\b(Investigating|Identified|Monitoring|Major Outage|Partial Outage|Degraded Performance|Service Disruption|Under Maintenance)\b/i);
      const timeEl = el.querySelector("time, .update-timestamp, [data-timestamp], small");
      const timeTxt = ((timeEl && (timeEl.getAttribute("datetime") || timeEl.innerText)) || "").replace(/\s+/g, " ").trim();
      const bodyLines = linesIn.filter((l) => l !== incTitle && l !== timeTxt && !genericTitleRe.test(l)).slice(0, 4);
      const linkEl = el.querySelector("a[href^='http']");
      const sev = /\bmajor\b|\bdown\b|\bunavailable\b/i.test(rawText) ? "critical" : (/\bmaintenance\b/i.test(rawText) ? "maintenance" : "degraded");
      pushAlert({
        title: incTitle || linesIn[0] || "Active Service Incident",
        status_phase: phaseMatch ? phaseMatch[1] : "Active",
        severity: sev,
        service: degradedComponents.slice(0, 3).join(", "),
        affected_components: degradedComponents,
        summary: bodyLines.join(" — "),
        updated_at: timeTxt,
        url: (linkEl && linkEl.href) ? linkEl.href : url,
      });
      if (alerts.length >= 5) break;
    }

    if (!alerts.length) {
      const lines = bodyText.split(/\r?\n/).map((l) => l.trim()).filter((l) => l.length > 4 && l.length < 220);
      for (let i = 0; i < lines.length; i++) {
        const ln = lines[i];
        if (!badRe.test(ln) || okRe.test(ln)) continue;
        const win = lines.slice(Math.max(0, i - 1), Math.min(lines.length, i + 4))
          .filter((x) => !okRe.test(x));
        const bestTitle = win.find((x) => !genericTitleRe.test(x) && x.length > 8) || ln;
        const extraCtx = win.filter((x) => x !== bestTitle && !genericTitleRe.test(x)).slice(0, 3).join(" — ");
        const phaseM = win.join(" ").match(/\b(Investigating|Identified|Monitoring|Major Outage|Partial Outage|Degraded Performance|Service Disruption|Under Maintenance)\b/i);
        pushAlert({
          title: bestTitle,
          status_phase: phaseM ? phaseM[1] : "Active",
          severity: /\bmajor\b|\bdown\b/i.test(win.join(" ")) ? "critical" : "degraded",
          service: degradedComponents.slice(0, 3).join(", "),
          affected_components: degradedComponents,
          summary: extraCtx,
          url,
        });
        if (alerts.length >= 5) break;
      }
    }
    return { needs_login: false, url, outage_alerts: alerts.slice(0, 5) };
  }

  if (tabKind === "teams_web") {
    const comms_tasks = [];
    const shortHash = (s) => {
      let h = 2166136261;
      for (let i = 0; i < s.length; i++) {
        h ^= s.charCodeAt(i);
        h = Math.imul(h, 16777619);
      }
      return (h >>> 0).toString(36);
    };
    // 1) Catch unread chats/channels from left sidebar with pinned / DM / channel metadata
    const items = Array.from(document.querySelectorAll("[data-tid*='chat-list-item'], [role='treeitem'], [role='listitem']"));
    for (const el of items) {
      const rawLines = (el.innerText || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
      const txt = rawLines.join(" ").replace(/\s+/g, " ").trim();
      if (!txt || txt.length < 4) continue;
      const aria = (el.getAttribute("aria-label") || "").toLowerCase();
      const isUnread = aria.includes("unread") || !!el.querySelector("[data-tid*='unread'], .fui-Badge");
      if (!isUnread) continue;
      const secEl = el.closest("[data-tid*='pinned'], [aria-label*='Pinned' i], [aria-label*='Chat' i], [aria-label*='Teams' i]");
      const secAria = ((secEl && (secEl.getAttribute("aria-label") || secEl.getAttribute("data-tid"))) || "").toLowerCase();
      const isPinned = secAria.includes("pinned") || aria.includes("pinned");
      const isChannelNode = (el.getAttribute("role") === "treeitem" && !secAria.includes("chat")) || aria.includes("channel");
      const isDm = !isChannelNode && (url.includes("/chat") || secAria.includes("chat") || aria.includes("chat") || (el.getAttribute("data-tid") || "").includes("chat-list-item"));
      const channelName = (rawLines[0] || txt).slice(0, 80);
      const previewTxt = rawLines.slice(1).join(" ").trim() || txt;
      const inlineSender = previewTxt.match(/^([A-Z][a-z]{1,20}(?:\s+[A-Z][a-z]{1,20}){0,2})\s*:\s+/);
      const authorHint = isDm && !inlineSender ? channelName : (inlineSender ? inlineSender[1] : "");
      comms_tasks.push({
        id: `teams-unread-${shortHash(`${channelName}|${txt.slice(0, 80)}`)}`,
        source: "teams",
        author: authorHint,
        channel_name: channelName,
        is_pinned: isPinned,
        is_dm: isDm,
        chat_kind: isPinned ? "pinned" : (isDm ? "dm" : "channel"),
        title: txt.slice(0, 110),
        snippet: txt.slice(0, 240),
        url,
        urgency: "P1"
      });
      if (comms_tasks.length >= 14) break;
    }

    // 2) Capture the currently open Teams chat/channel thread (even after read/replied/reacted)
    const chatTitleEl = document.querySelector(
      "[data-tid='chat-title'], [data-tid='channel-header-title'], [data-tid='chat-header-title'], header h2, main h2"
    );
    const chatTitle = ((chatTitleEl && chatTitleEl.innerText) || document.title || "Teams Chat")
      .replace(/\s*\|\s*Microsoft Teams.*$/i, "")
      .replace(/\s+/g, " ")
      .trim();

    let msgNodes = Array.from(document.querySelectorAll(
      "[data-tid='chat-pane-item'], [data-tid='chat-pane-message'], [data-tid='channel-pane-message']"
    ));
    if (!msgNodes.length) {
      msgNodes = Array.from(document.querySelectorAll("[data-tid='message-body'], [role='group'][aria-label]"));
    }

    const messages = [];
    const seenMsg = new Set();
    for (const node of msgNodes.slice(-30)) {
      const authorEl = node.querySelector("[data-tid='message-author-name'], [data-tid*='author']");
      const timeEl = node.querySelector("time, [data-tid='timestamp'], [data-tid*='time']");
      const bodyEl = node.querySelector("[data-tid='message-body'], [data-tid='message-body-content']") || node;
      const text = ((bodyEl && bodyEl.innerText) || "").replace(/\s+/g, " ").trim().slice(0, 700);
      if (!text || text.length < 3) continue;

      const author = ((authorEl && authorEl.innerText) || "").replace(/\s+/g, " ").trim();
      const timestamp = ((timeEl && (timeEl.getAttribute("datetime") || timeEl.innerText)) || "").trim();
      const sig = `${author}|${text.slice(0, 90)}`;
      if (seenMsg.has(sig)) continue;
      seenMsg.add(sig);

      const links = [];
      const seenHref = new Set();
      for (const a of node.querySelectorAll("a[href^='http']")) {
        const href = a.href || "";
        if (!href || seenHref.has(href)) continue;
        seenHref.add(href);
        links.push({
          text: (a.innerText || "").replace(/\s+/g, " ").trim().slice(0, 80) || href.slice(0, 60),
          href
        });
        if (links.length >= 8) break;
      }

      const reactions = [];
      const reactNodes = node.querySelectorAll(
        "[data-tid*='reaction'], button[aria-label*='reaction' i], button[aria-label*='reacted' i], button[aria-label*='like' i]"
      );
      for (const r of reactNodes) {
        const lbl = (r.getAttribute("aria-label") || r.innerText || "").replace(/\s+/g, " ").trim();
        if (!lbl || lbl.length > 100) continue;
        const pressed = r.getAttribute("aria-pressed") === "true" || /\byou\b/i.test(lbl);
        reactions.push(pressed ? `${lbl} (You)` : lbl);
      }

      messages.push({
        author: author,
        time: timestamp,
        text,
        links,
        reactions: Array.from(new Set(reactions)).slice(0, 6)
      });
    }

    const mainEl = document.querySelector("[data-tid='message-pane-list-runway'], main, [role='main']");
    const fallbackText = !messages.length && mainEl ? (mainEl.innerText || "").slice(-4500) : "";

    return {
      needs_login: false,
      url,
      comms_tasks,
      teams_thread: {
        chat_title: chatTitle,
        is_dm: url.includes("/chat") || !document.querySelector("[data-tid='channel-header-title']"),
        is_pinned: !!document.querySelector("[data-tid*='pinned'] [aria-selected='true'], [aria-label*='Pinned' i] [aria-selected='true']"),
        chat_kind: document.querySelector("[data-tid='channel-header-title']") ? "channel" : "dm",
        url,
        messages: messages.slice(-25),
        fallback_text: fallbackText
      }
    };
  }

  if (tabKind === "outlook_web") {
    const comms_tasks = [];
    const meetings = [];
    const shortHash = (s) => {
      let h = 2166136261;
      for (let i = 0; i < s.length; i++) {
        h ^= s.charCodeAt(i);
        h = Math.imul(h, 16777619);
      }
      return (h >>> 0).toString(36);
    };
    // Unread mail rows ONLY (prevent read inbox rows from dumping as open tasks)
    const mailRows = Array.from(document.querySelectorAll("[role='option'][aria-label*='Unread' i], [data-convid]"));
    const seenMail = new Set();
    for (const el of mailRows) {
      const aria = el.getAttribute("aria-label") || "";
      const hasUnreadChild = !!el.querySelector("[aria-label*='Unread' i], [title*='Unread' i], [data-testid*='unread' i], [data-is-unread='true']");
      if (!aria.toLowerCase().includes("unread") && !hasUnreadChild) continue;
      const txt = (el.innerText || aria).replace(/\s+/g, " ").trim();
      if (!txt) continue;
      const fullMailTxt = (aria && aria.length > txt.length ? aria : txt).replace(/\s+/g, " ").trim();
      const mailKey = fullMailTxt.slice(0, 90).toLowerCase();
      if (seenMail.has(mailKey)) continue;
      seenMail.add(mailKey);
      const tMatch = fullMailTxt.match(/(?:\b(?:INC|SR|REQ|TCK|CHG|PRB)[-\s]?(\d{3,8})\b|\bticket\s*#?\s*(\d{3,8})\b|#(\d{4,8})\b)/i);
      const ticketRef = tMatch ? (tMatch[1] || tMatch[2] || tMatch[3] || "") : "";
      comms_tasks.push({
        id: `mail-${shortHash(fullMailTxt.slice(0, 90))}`,
        source: "outlook",
        title: fullMailTxt.slice(0, 120),
        snippet: fullMailTxt.slice(0, 260),
        ticket_ref: ticketRef,
        is_ticket_email: Boolean(ticketRef || /freshservice|ticket\s*#|service\s+request/i.test(fullMailTxt)),
        url,
        urgency: "P1"
      });
      if (comms_tasks.length >= 12) break;
    }
    // Visible calendar events if Outlook Calendar pane/tab is showing
    const calEls = Array.from(document.querySelectorAll("[role='button'][aria-label*='AM'], [role='button'][aria-label*='PM']"));
    for (const el of calEls) {
      const label = (el.getAttribute("aria-label") || el.innerText || "").replace(/\s+/g, " ").trim();
      const tm = label.match(/\b(\d{1,2}:\d{2}\s*(?:AM|PM))\b/i);
      if (tm && label.length < 180) {
        meetings.push({ time: tm[1], title: label.slice(0, 90) });
      }
      if (meetings.length >= 10) break;
    }
    return { needs_login: false, url, comms_tasks, meetings };
  }

  if (tabKind === "service_catalog") {
    const kb_docs = [];
    const links = Array.from(document.querySelectorAll("a[href*='catalog'], .catalog-item, [data-testid*='catalog']"));
    const seen = new Set();
    for (const el of links) {
      const name = (el.innerText || "").replace(/\s+/g, " ").trim();
      const href = el.href || url;
      if (!name || name.length < 4 || name.length > 140 || seen.has(name.toLowerCase())) continue;
      seen.add(name.toLowerCase());
      kb_docs.push({
        source_type: "service_catalog",
        audience: "external",
        doc_id: "cat-" + name.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 48),
        title: name,
        content: name,
        url: href,
        folder: "Service Catalog"
      });
      if (kb_docs.length >= 60) break;
    }
    return { needs_login: false, url, kb_docs };
  }


  if (tabKind === "pd_onedrive") {
    const clean = bodyText.slice(0, 12000);
    return {
      needs_login: false,
      url,
      pd_sync: {
        title: title || "OneDrive / Word PD Document",
        url,
        text: clean
      }
    };
  }

  if (tabKind === "approved_software") {
    const clean = bodyText.slice(0, 25000);
    return {
      needs_login: false,
      url,
      kb_docs: [{
        source_type: "approved_software",
        audience: "external",
        doc_id: "approved-software-master",
        title: title || "Org Approved Software List",
        content: clean,
        url,
        folder: "Approved Software"
      }]
    };
  }

  if (tabKind === "second_brain_onenote") {
    const clean = bodyText.slice(0, 20000);
    const slug = (title || "onenote-page").toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 48);
    return {
      needs_login: false,
      url,
      kb_docs: [{
        source_type: "second_brain_onenote",
        audience: "internal",
        doc_id: `2b-${slug}`,
        title: title || "2nd Brain OneNote Page",
        content: clean,
        url,
        folder: "2nd Brain OneNote"
      }]
    };
  }

  return { needs_login: false, url };
}

function extractArticleForMirror(forcedSourceType) {
  const url = location.href;
  const title = (
    (document.querySelector("h1, h2.article-title, [data-testid='article-title']") || {}).innerText ||
    document.title ||
    "Untitled Article"
  ).replace(/\s+/g, " ").trim();
  const mainEl =
    document.querySelector("article, .article-body, .solution-article, main, [role='main']") ||
    document.body;
  const content = ((mainEl && mainEl.innerText) || "").trim().slice(0, 25000);
  const fullText = (document.body && document.body.innerText) || "";

  let reviewDue = "";
  const mDue = fullText.match(/(?:review\s*date|review\s*due|expires?\s*on)\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|[A-Z][a-z]{2,8}\s+\d{1,2},?\s+\d{4})/i);
  if (mDue) reviewDue = mDue[1];

  let srcType = forcedSourceType;
  if (!srcType || srcType === "auto") {
    const u = url.toLowerCase();
    const low = (title + " " + content.slice(0, 600)).toLowerCase();
    if (u.includes("onenote") || title.toLowerCase().includes("onenote")) {
      srcType = "second_brain_onenote";
    } else if (u.includes("software") && low.includes("approved")) {
      srcType = "approved_software";
    } else if (u.includes("catalog")) {
      srcType = "service_catalog";
    } else if (
      low.includes("tis internal") ||
      low.includes("internal tis") ||
      low.includes("technicians only") ||
      low.includes("agents only") ||
      low.includes("jamf pro") ||
      low.includes("local admin")
    ) {
      srcType = "freshservice_internal";
    } else {
      srcType = "freshservice_external";
    }
  }

  const mId = url.match(/articles?\/(\d+)/i);
  const docId = mId
    ? `fs-kb-${mId[1]}`
    : `${srcType.slice(0, 6)}-${title.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 44)}`;

  return {
    source_type: srcType,
    doc_id: docId,
    title,
    content,
    url,
    review_due: reviewDue
  };
}

async function mirrorSingleTab(tab, forcedSourceType) {
  const cfg = await getCfg();
  if (!cfg.token) return { ok: false, error: "Save your local .dispatch_token first." };
  if (!tab || !tab.id || !(tab.url || "").startsWith("http")) {
    return { ok: false, error: "Active tab is not a web page." };
  }
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: extractArticleForMirror,
    args: [forcedSourceType]
  });
  if (!result || !result.content) return { ok: false, error: "Could not read text from this tab." };
  const resp = await postIngest(cfg.token, {
    tab_id: result.source_type,
    url: tab.url,
    kb_docs: [result]
  });
  return { ok: !!resp.ok, doc_id: result.doc_id, source_type: result.source_type, title: result.title };
}

async function syncAllWorkTabs() {
  const cfg = await getCfg();
  if (!cfg.token) return { ok: false, error: "No token configured yet." };

  const tabs = await chrome.tabs.query({});
  const summary = [];

  for (const tab of tabs) {
    const kind = classifyTab(tab);
    if (!kind || !tab.id) continue;
    try {
      const [{ result }] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: extractPageSnapshot,
        args: [kind]
      });
      if (!result) continue;
      const resp = await postIngest(cfg.token, { tab_id: kind, ...result });
      const total = resp && resp.ingested
        ? Object.values(resp.ingested).reduce((a, b) => a + b, 0)
        : 0;
      summary.push({
        tab_id: kind,
        status: result.needs_login ? "needs_login" : "ok",
        items: total
      });
    } catch (err) {
      summary.push({ tab_id: kind, status: "skipped", error: String(err).slice(0, 80) });
    }
  }

  const report = { at: new Date().toLocaleTimeString(), summary };
  await chrome.storage.local.set({ lastReport: report });
  return { ok: true, report };
}
