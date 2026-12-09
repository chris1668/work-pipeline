const out = document.getElementById("status-out");
const tokIn = document.getElementById("tok-input");
const passiveChk = document.getElementById("passive-kb");

chrome.storage.local.get(["token", "passiveKb", "lastReport"]).then((d) => {
  if (d.token) tokIn.value = d.token;
  passiveChk.checked = d.passiveKb !== false;
  if (d.lastReport) {
    out.textContent = formatReport(d.lastReport);
  }
});

function formatReport(r) {
  if (!r || !r.summary || !r.summary.length) return `Last sync (${r ? r.at : "?"}): No matching Work tabs detected.`;
  return `Last sync: ${r.at}\n` + r.summary.map((s) => `- ${s.tab_id}: ${s.status} (${s.items || 0} items)`).join("\n");
}

document.getElementById("save-btn").addEventListener("click", async () => {
  await chrome.storage.local.set({
    token: tokIn.value.trim(),
    passiveKb: passiveChk.checked
  });
  out.textContent = "Saved local settings.";
});

document.getElementById("sync-btn").addEventListener("click", async () => {
  out.textContent = "Syncing open Work tabs locally...";
  const res = await chrome.runtime.sendMessage({ type: "SYNC_ALL" });
  if (!res || !res.ok) {
    out.textContent = "Error: " + (res ? res.error : "No response");
    return;
  }
  out.textContent = formatReport(res.report);
});

document.getElementById("mirror-btn").addEventListener("click", async () => {
  out.textContent = "Mirroring active tab into local KB index...";
  const srcType = document.getElementById("src-type").value;
  const res = await chrome.runtime.sendMessage({ type: "MIRROR_ACTIVE", sourceType: srcType });
  if (!res || !res.ok) {
    out.textContent = "Error: " + (res ? res.error : "Failed");
    return;
  }
  out.textContent = `[MIRRORED] ${res.source_type}\nID: ${res.doc_id}\nTitle: ${res.title}`;
});
