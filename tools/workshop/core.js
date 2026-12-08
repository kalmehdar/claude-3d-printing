"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
// Linear-style status icons: queued (empty), waiting (dashed), progress (half), done (check), cancelled/error (cross)
const SI = {
  queued: `<svg class="si" viewBox="0 0 14 14"><circle cx="7" cy="7" r="5.5" fill="none" stroke="var(--dim)" stroke-width="1.5"/></svg>`,
  waiting: `<svg class="si" viewBox="0 0 14 14"><circle cx="7" cy="7" r="5.5" fill="none" stroke="var(--dim)" stroke-width="1.5" stroke-dasharray="2.2 2"/></svg>`,
  progress: `<svg class="si" viewBox="0 0 14 14"><circle cx="7" cy="7" r="5.5" fill="none" stroke="var(--warn)" stroke-width="1.5"/><path d="M7 3.5a3.5 3.5 0 0 1 0 7z" fill="var(--warn)"/></svg>`,
  done: `<svg class="si" viewBox="0 0 14 14"><circle cx="7" cy="7" r="6.25" fill="var(--accent)"/><path d="M4.4 7.2l1.8 1.8 3.4-3.6" fill="none" stroke="#fff" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  cancelled: `<svg class="si" viewBox="0 0 14 14"><circle cx="7" cy="7" r="6.25" fill="var(--faint)"/><path d="M5 5l4 4M9 5l-4 4" stroke="var(--bg)" stroke-width="1.5" stroke-linecap="round"/></svg>`,
  file: `<svg class="si" viewBox="0 0 14 14"><path d="M3.5 1.75h4.5l2.75 2.75v7.75h-7.25z" fill="none" stroke="var(--faint)" stroke-width="1.2" stroke-linejoin="round"/></svg>`,
  error: `<svg class="si" viewBox="0 0 14 14"><circle cx="7" cy="7" r="6.25" fill="var(--bad)"/><path d="M5 5l4 4M9 5l-4 4" stroke="#fff" stroke-width="1.5" stroke-linecap="round"/></svg>`,
};
const JOB_SI = {completed: "done", in_progress: "progress", cancelled: "cancelled", error: "error", klippy_shutdown: "error", klippy_disconnect: "error", interrupted: "error"};
// one row: icon, id, title (+ quiet detail), meta (array of strings, already escaped), actions html; tabindex for arrow keys
const PANELS = {}; let panelId = null;
const mats = t => [...new Set(String(t || "").split(";").filter(Boolean))].join(", ");   // 'PLA;PLA;PETG' -> 'PLA, PETG'
const pkv = pairs => `<div class="pkv">${pairs.filter(p => p[1] !== "" && p[1] != null).map(([k, v]) => `<span>${k}</span><b>${v}</b>`).join("")}</div>`;
const issue = r => { if (r.panel && r.id) PANELS[r.id] = {icon: r.icon, id: r.id, title: r.title, body: r.panel, acts: r.acts || ""}; return issueHtml(r); };
const issueHtml = r => `<div class="issue${r.id && r.id === panelId ? " open" : ""}" tabindex="0"${r.panel && r.id ? ` data-pid="${esc(r.id)}"` : ""}${r.attrs || ""}${r.tip ? ` title="${esc(r.tip)}"` : ""}>${SI[r.icon] || SI.queued}<span class="id">${esc(r.id || "")}</span>
  <div class="ttl"><span>${r.title}</span>${r.detail ? `<small>${r.detail}</small>` : ""}</div>
  <div class="meta">${(r.meta || []).filter(Boolean).map(m => `<span>${m}</span>`).join("")}</div><div class="acts">${r.acts || ""}</div></div>`;
const ghead = (icon, label, n) => `<div class="ghead">${SI[icon] || ""}${esc(label)} <b>${n}</b></div>`;
const short = t => new Date(t * 1000).toLocaleDateString("en-GB", {day: "numeric", month: "short"});
const dayLabel = t => { const d = new Date(t * 1000), n = new Date(), y = new Date(n - 864e5);
  return d.toDateString() === n.toDateString() ? "Today" : d.toDateString() === y.toDateString() ? "Yesterday" : d.toLocaleDateString("en-GB", {weekday: "long", day: "numeric", month: "long"}); };
const M = p => "/moonraker" + p;
const enc = encodeURIComponent;
const hm = s => { s = Math.max(0, Math.round(s || 0)); const t = Math.round(s / 60), h = Math.floor(t / 60), m = t % 60; return h ? `${h} h ${String(m).padStart(2, "0")} min` : `${Math.max(m, s ? 1 : 0)} min`; };
const clock = d => d.toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"});
const day = t => new Date(t * 1000).toLocaleString("en-GB", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
const DEFAULT_COLOURS = ["#e2dedb", "#3a3d44", "#e72f1d", "#f4c032"];
let S = {status: null, colours: DEFAULT_COLOURS, queue: [], files: [], meta: {}, info: {}};

const OFFLINE_SAID = "Can't reach the printer. It may be restarting or updating; Workshop keeps trying.";
function toast(t, bad) { if (/^printer unreachable/i.test(t)) return;   // the header already says the printer is offline, in words
  const el = $("#toast"); el.textContent = t; el.className = "show" + (bad ? " bad" : ""); clearTimeout(toast.t); toast.t = setTimeout(() => el.className = "", 3800); }
async function api(path, opts = {}) {
  if (opts.method && opts.method !== "GET") opts.headers = Object.assign({"X-Workshop": "1", "X-Workshop-User": who() || "someone"}, opts.headers || {});   // the server refuses changes without it
  const r = await fetch(path, opts);
  let j = null; try { j = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error((j && (j.error?.message || j.error)) || `HTTP ${r.status}`);
  return j && j.result !== undefined ? j.result : j;
}
const post = (p, body) => api(p, {method: "POST", headers: body ? {"Content-Type": "application/json"} : {}, body: body ? JSON.stringify(body) : undefined});
const gcode = s => post(M("/printer/gcode/script?script=" + enc(s)));

/* ---------- tabs ---------- */
const TITLES = {now: "Now", queue: "Queue", files: "Files", designs: "Designs", printer: "Printer", history: "History"};
let tab = "now";
function go(t) {
  tab = t; document.querySelectorAll(".tabbtn").forEach(b => b.setAttribute("aria-current", b.dataset.tab === t ? "page" : "false"));
  document.querySelectorAll("main>section").forEach(s => s.hidden = s.id !== "tab-" + t);
  $("#title").textContent = TITLES[t]; history.replaceState(null, "", "#" + t);
  ({queue: loadQueue, files: loadFiles, designs: loadDesigns, printer: () => { loadPrinter(); loadCalibration(); }, history: loadHistory}[t] || (() => {}))();
}
document.querySelectorAll(".tabbtn").forEach(b => b.onclick = () => go(b.dataset.tab));

/* ---------- light or dark: follows the device unless someone picks one (tokens.css) ---------- */
function setTheme(t) {
  if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  try { if (t) localStorage.setItem("workshop-theme", t); else localStorage.removeItem("workshop-theme"); } catch (e) {}
  const b = $("#themeBtn"); if (b) b.textContent = {light: "Light", dark: "Dark"}[t] || "Auto";
}
setTheme(document.documentElement.dataset.theme || "");
$("#themeBtn").onclick = () => setTheme({"": "light", light: "dark", dark: ""}[document.documentElement.dataset.theme || ""]);

/* ---------- command menu and shortcuts ---------- */
const focusOn = (t, sel) => { go(t); setTimeout(() => { const el = $(sel); if (el) el.focus(); }, 50); };
const COMMANDS = [
  ["Go to", "Now", "G N", () => go("now")], ["Go to", "Queue", "G Q", () => go("queue")],
  ["Go to", "Files on the printer", "G F", () => go("files")], ["Go to", "Designs", "G D", () => go("designs")],
  ["Go to", "Printer", "G P", () => go("printer")], ["Do", "Make a calibration test", "", () => focusOn("printer", "#ctTest")], ["Go to", "History", "G H", () => go("history")],
  ["Do", "Ask for a print", "", () => focusOn("queue", "#rqWhat")],
  ["Do", "Search designs", "", () => focusOn("designs", "#dSearch")],
  ["Do", "Search files", "", () => focusOn("files", "#fSearch")],
  ["Do", "Record a calibration value", "", () => focusOn("history", "#calVal")],
  ["Do", "Light on or off", "L", () => $("#lightBtn").click()],
  ["Do", "Camera full screen", "", () => { go("now"); $("#camFull").click(); }],
  ["Do", "Bed height (move the bed without homing)", "", () => { go("now"); $("#bedZ").click(); }],
  ["Do", "Change who I am", "", () => askWho(true)],
  ["Look", "Light", "", () => setTheme("light")], ["Look", "Dark", "", () => setTheme("dark")],
  ["Look", "Follow this device", "", () => setTheme("")],
  ["Help", "Keyboard shortcuts", "?", () => showKeys()],
];
const cmdk = $("#cmdk"), cmdkIn = $("#cmdkIn"), cmdkList = $("#cmdkList");
let cmdkSel = 0, cmdkShown = [];
function drawCmdk() {
  const q = cmdkIn.value.trim().toLowerCase();
  cmdkShown = COMMANDS.filter(c => !q || c[1].toLowerCase().includes(q) || c[0].toLowerCase().includes(q));
  cmdkSel = Math.min(cmdkSel, Math.max(0, cmdkShown.length - 1));
  let grp = "", html = "";
  cmdkShown.forEach((c, i) => {
    if (c[0] !== grp) { grp = c[0]; html += `<div class="grp">${esc(grp)}</div>`; }
    html += `<button role="option" data-i="${i}" aria-selected="${i === cmdkSel}">${esc(c[1])}${c[2] ? `<span>${esc(c[2])}</span>` : ""}</button>`;
  });
  cmdkList.innerHTML = html || `<div class="grp">Nothing matches</div>`;
  const sel = cmdkList.querySelector("[aria-selected=true]"); if (sel) sel.scrollIntoView({block: "nearest"});
}
function openCmdk() { if (cmdk.open) return; cmdkIn.value = ""; cmdkSel = 0; drawCmdk(); cmdk.showModal(); cmdkIn.focus(); }
function runCmdk(i) { const c = cmdkShown[i]; if (!c) return; cmdk.close(); c[3](); }
cmdkIn.oninput = () => { cmdkSel = 0; drawCmdk(); };
cmdkIn.onkeydown = e => {
  if (e.key === "ArrowDown") { cmdkSel = Math.min(cmdkSel + 1, cmdkShown.length - 1); drawCmdk(); e.preventDefault(); }
  else if (e.key === "ArrowUp") { cmdkSel = Math.max(cmdkSel - 1, 0); drawCmdk(); e.preventDefault(); }
  else if (e.key === "Enter") { runCmdk(cmdkSel); e.preventDefault(); }
};
cmdkList.onclick = e => { const b = e.target.closest("button[data-i]"); if (b) runCmdk(+b.dataset.i); };
cmdk.onclick = e => { if (e.target === cmdk) cmdk.close(); };   // click outside the box closes it
$("#jumpBtn").onclick = openCmdk;
function showKeys() {
  const row = (k, t) => `<div style="display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid var(--line)"><span>${t}</span><span>${k.split(" ").map(x => `<kbd>${x}</kbd>`).join(" ")}</span></div>`;
  openSheet("Keyboard shortcuts", row("⌘ K", "Search or jump") + row("/", "Search or jump") + row("G N", "Now") + row("G Q", "Queue") +
    row("G F", "Files") + row("G D", "Designs") + row("G P", "Printer") + row("G H", "History") + row("↑ ↓", "Move through rows (or J K)") + row("Enter", "Open the row's details") + row("Esc", "Close the details") + row("L", "Light on or off") + row("?", "This list"));
}
let gPressed = 0;
document.addEventListener("keydown", e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); cmdk.open ? cmdk.close() : openCmdk(); return; }
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;
  if (typing || e.metaKey || e.ctrlKey || e.altKey || document.querySelector("dialog[open]")) return;
  const k = e.key.toLowerCase();
  if (k === "arrowdown" || k === "arrowup" || k === "j" || k === "k") {   // move through the rows on this tab
    const rows = [...document.querySelectorAll(`#tab-${tab} .issue`)]; if (!rows.length) return;
    const cur = document.activeElement.closest(".issue") || document.querySelector(".issue.open");
    const i = rows.indexOf(cur), down = k === "arrowdown" || k === "j";
    const next = rows[i < 0 ? 0 : Math.max(0, Math.min(rows.length - 1, i + (down ? 1 : -1)))];
    next.focus(); if (panelId && next.dataset.pid) openPanel(next.dataset.pid);   // an open panel follows the selection
    e.preventDefault(); return;
  }
  if (k === "enter" && document.activeElement.classList.contains("issue")) {   // Enter opens: queue row = preview, history row = photos
    const r = document.activeElement; if (r.dataset.pid) openPanel(r.dataset.pid); return;
  }
  if (k === "escape" && panelId) { const row = document.querySelector(".issue.open"); closePanel(); if (row) row.focus(); return; }
  if (k === "escape" && document.activeElement.classList.contains("issue")) { document.activeElement.blur(); return; }
  if (k === "/") { e.preventDefault(); openCmdk(); return; }
  if (k === "?") { showKeys(); return; }
  if (Date.now() - gPressed < 1200) {
    const t = {n: "now", q: "queue", f: "files", d: "designs", p: "printer", h: "history"}[k]; gPressed = 0;
    if (t) { go(t); e.preventDefault(); } return;
  }
  if (k === "g") { gPressed = Date.now(); return; }
  if (k === "l") $("#lightBtn").click();
});

/* ---------- row detail panel ---------- */
const wide = () => matchMedia("(min-width:901px)").matches;
function openPanel(id) {
  const d = PANELS[id]; if (!d) return;
  const body = `<h3>${d.title}</h3>${d.body}${d.acts ? `<div class="pacts">${d.acts}</div>` : ""}`;
  document.querySelectorAll(".issue.open").forEach(r => r.classList.remove("open"));
  const row = document.querySelector(`.issue[data-pid="${CSS.escape(id)}"]`); if (row) row.classList.add("open");
  panelId = id;
  const copyPics = el => el.querySelectorAll("[data-copy]").forEach(p => { const src = document.querySelector(`[data-mini="${CSS.escape(p.dataset.copy)}"]`);
    if (src && src.style.backgroundImage) p.style.backgroundImage = src.style.backgroundImage; });   // reuse the row's rendered still
  if (!wide()) { const b = openSheet({F: "File", P: "Past print", Q: "In the queue", D: "Design", T: "Timelapse", C: "Calibration"}[d.id.split("-")[0]] || d.id, body); b.dataset.pid = id; copyPics(b); return; }   // a sheet titled "F-2" meant nothing on a phone
  $("#pIcon").innerHTML = SI[d.icon] || ""; $("#pId").textContent = d.id; $("#pBody").innerHTML = body; copyPics($("#pBody"));
  $("#panel").hidden = false; document.querySelector(".app").classList.add("panel-open");
}
function closePanel() {
  panelId = null; $("#panel").hidden = true; document.querySelector(".app").classList.remove("panel-open");
  document.querySelectorAll(".issue.open").forEach(r => r.classList.remove("open"));
}
$("#pClose").onclick = closePanel;
// a click on a row (not on its buttons) opens its details
document.querySelector("main").addEventListener("click", e => {
  const row = e.target.closest(".issue[data-pid]"); if (!row || e.target.closest("button,a,input")) return;
  openPanel(row.dataset.pid);
});
// panel buttons are copies of the row's own buttons: press the row's button so every guard and handler stays in one place
function proxyPress(e) {
  const b = e.target.closest("button"); if (!b || b.id === "pClose" || b.id === "sheetClose") return;
  const id = panelId, row = id && document.querySelector(`.issue[data-pid="${CSS.escape(id)}"]`); if (!row) return;
  const sel = "button" + Object.keys(b.dataset).map(k => `[data-${k.replace(/[A-Z]/g, c => "-" + c.toLowerCase())}="${CSS.escape(b.dataset[k])}"]`).join("");
  const src = row.querySelector(sel); if (!src) return;
  src.click();
  if (sheet.open && !$("#sheetBody").dataset.pid) return;   // the button opened its own sheet (Remind me, What went wrong?): leave it up
  if (!wide()) closeSheet();
  setTimeout(() => { if (panelId === id) PANELS[id] && document.querySelector(`.issue[data-pid="${CSS.escape(id)}"]`) ? openPanel(id) : closePanel(); }, 900);
}
$("#pBody").addEventListener("click", proxyPress);
$("#sheetBody").addEventListener("click", e => { if ($("#sheetBody").dataset.pid) proxyPress(e); });
// leaving the tab closes the panel
const _go = go; go = t => { closePanel(); _go(t); };

/* ---------- sheet ---------- */
const sheet = $("#sheet");
let onSheetClose = null;
function openSheet(title, html) { delete $("#sheetBody").dataset.pid; $("#sheetTitle").textContent = title; $("#sheetBody").innerHTML = html; if (!sheet.open) sheet.showModal(); return $("#sheetBody"); }
function closeSheet() { if (sheet.open) sheet.close(); }
sheet.addEventListener("close", () => { if (onSheetClose) { onSheetClose(); onSheetClose = null; } });
$("#sheetClose").onclick = closeSheet;
sheet.addEventListener("click", e => { if (e.target === sheet) closeSheet(); });
document.addEventListener("click", e => { const t = e.target.closest("button.tip[data-tip]"); if (t) openSheet(t.textContent, `<p>${esc(t.dataset.tip)}</p>`); });   // hints a phone cannot hover

/* ---------- live status ---------- */
const Q = ["fan", "fan_generic%20cavity_fan", "fan_generic%20exhaust_fan", "fan_generic%20circulation_fan", "adc_current_sensor%20I_AD", "temperature_sensor%20cavity", "print_stats", "display_status", "heater_bed", "extruder", "extruder1", "extruder2", "extruder3", "print_task_config", "led%20cavity_led", "webhooks", "filament_feed%20left", "filament_feed%20right", "gcode_move", "gcode_macro%20SET_PRINT_STATS_INFO", "virtual_sdcard", "pause_resume", "machine_state_manager", "defect_detection"];
// the file on the printer only while it runs: after it ends print_stats keeps the name, and Files said "printing now" for a finished job
const nowFile = () => { const ps = S.status?.print_stats || {}; return ps.state === "printing" || ps.state === "paused" ? ps.filename : ""; };
const headsKey = () => { const tc = S.status?.print_task_config || {}; return JSON.stringify([tc.filament_type, tc.filament_exist]); };
async function poll() {
  try {
    const r = await api(M("/printer/objects/query?" + Q.join("&")));
    const was = nowFile(), wasHeads = headsKey();
    S.status = r.status; $("#conn").className = "dot on"; render(); sampleLive(r.status); live3d();
    if (tab === "files" && S.files.length && (was !== nowFile() || wasHeads !== headsKey())) renderFiles();   // folding follows what is loaded   // the "printing now" mark follows the printer
    $("#updated").textContent = "Live · " + clock(new Date());
    const st = S.status?.print_stats?.state;
    if (S.lastSt && st !== S.lastSt) stateChanged(S.lastSt, st, S.status.print_stats.filename);
    S.lastSt = st;
    if ((st === "printing" || st === "paused") && Date.now() - (loadParts.t || 0) > 30000) loadParts();
    else if (st !== "printing" && st !== "paused") $("#partsCard").hidden = true;
  } catch (e) {
    $("#conn").className = "dot off"; $("#statePill").textContent = "Printer offline"; $("#statePill").className = "pill error";
    const off = /^printer unreachable/i.test(e.message);
    $("#updated").textContent = off ? OFFLINE_SAID : e.message; $("#updated").title = off ? e.message : "";
  }
}
