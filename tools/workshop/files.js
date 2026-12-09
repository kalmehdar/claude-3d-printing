"use strict";
/* ---------- files ---------- */
function thumbUrl(name, m) {
  const t = (m.thumbnails || []).slice().sort((a, b) => b.width - a.width)[0];
  if (!t) return "";
  const dir = name.includes("/") ? name.slice(0, name.lastIndexOf("/") + 1) : "";
  return M("/server/files/gcodes/" + (dir + t.relative_path).split("/").map(enc).join("/")).replace(/[()'"\\]/g, c => "%" + c.charCodeAt(0).toString(16));   // safe inside url('...')
}
// grams into the prime tower (Workshop counts it from the G-code once per file; Orca's U1 footer has no total)
const gstr = g => g < 10 ? (Math.round(g * 10) / 10) + "" : Math.round(g) + "";
const purgeTag = m => m.purge_g >= 0.1 ? `<span title="Plastic into the prime tower (tool-change primes and the tower), part of the grams before it">purge ${gstr(m.purge_g)} g</span>` : m.purge_pending ? `<span class="note">purge…</span>` : "";
const purgeWords = m => m.purge_g >= 0.1 ? `${gstr(m.purge_g)} g into the prime tower (${Object.entries(m.purge_by_head || {}).map(([h, g]) => `${h} ${gstr(g)} g`).join(", ")})${m.tool_changes ? `, ${m.tool_changes} tool changes` : ""}`
  : m.purge_pending ? "counting…" : "";
let purgeTimer = 0, purgeTries = 0;
function purgeLater() {   // the server counts big files in the background: ask again for the ones still pending
  clearTimeout(purgeTimer); const wait = Object.keys(S.meta).filter(n => S.meta[n].purge_pending);
  if (!wait.length || purgeTries > 40) return;
  purgeTimer = setTimeout(async () => { purgeTries++; if (tab !== "files") return; wait.forEach(n => delete S.meta[n]); await ensureMeta(wait); renderFiles(); purgeLater(); }, 8000);
}
async function ensureMeta(names) {   // one /api/meta answer for every file still unknown (was one request per file)
  const want = [...new Set(names.filter(n => !S.meta[n]))]; if (!want.length) return;
  let got = {}; try { got = await api("/api/meta?" + want.map(n => "f=" + enc(n)).join("&")); } catch (e) {}
  for (const n of want) S.meta[n] = got[n] || {};
}
// The file printing (or paused) now gets Preview only: no second Print, no Delete under a running job (22 Nov audit)
function fileActs(path) {
  const st = S.status?.print_stats?.state, busy = (st === "printing" || st === "paused") && S.status?.print_stats?.filename === path;
  const prev = `<button class="btn sm" data-prev="${esc(path)}">Preview</button>`;
  return busy ? prev : prev + `<button class="btn sm" data-q="${esc(path)}">Queue</button><button class="btn sm primary" data-print="${esc(path)}">Print</button><button class="btn sm ghost danger" data-del="${esc(path)}" aria-label="Delete ${esc(path)}">Delete</button>`;
}
// which heads a file prints with, as dots in the colour the file was sliced for (Khalid, 9 Dec 2026: Files shows the colour
// intended for the print, not what the printer has loaded), plus a note for any head loaded with a different material or a
// clearly different colour, so a yellow head under a file meant for light blue is caught before Print
function fileHeads(m) {
  const w = m.filament_weights || m.filament_weight || [], cols = m.filament_colors || String(m.filament_colour || "").split(";"), types = String(m.filament_type || "").split(";");
  const tc = (S.status || {}).print_task_config || {}, used = w.map((g, i) => g > 0 ? i : -1).filter(i => i >= 0);
  if (!used.length) return {dots: "", words: "", need: [], warn: [], notes: []};
  const loadedHex = i => ((tc.filament_color_rgba || [])[i] || "").slice(0, 6);
  const need = [], warn = [], hexOf = i => String(cols[i] || "").replace("#", "").slice(0, 6) || loadedHex(i);
  const far = (a, b) => { if (!/^[0-9a-f]{6}$/i.test(a) || !/^[0-9a-f]{6}$/i.test(b)) return false;
    const p = h => [0, 2, 4].map(k => parseInt(h.slice(k, k + 2), 16)), x = p(a), y = p(b);
    return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]) > 60; };
  const words = used.map(i => { const lt = (tc.filament_type || [])[i];
    if (lt && types[i] && lt.toUpperCase() !== types[i].toUpperCase()) need.push(`T${i} needs ${types[i]} (${lt} is loaded)`);
    else if (far(hexOf(i), loadedHex(i))) warn.push(`T${i} needs ${headColourName(hexOf(i))} (${headColourName(loadedHex(i))} is loaded)`);
    return `T${i} ${headColourName(hexOf(i))} ${types[i] || ""} ${Math.round(w[i])} g`.replace(/\s+/g, " ").trim(); });
  return {dots: `<span class="hdots" title="${esc(words.join(", "))}">${used.map(i => `<i style="background:#${esc(hexOf(i) || "888888")}"></i>`).join("")}</span>`, words: words.join(", "), need, warn, notes: need.concat(warn)};
}
let filesErr = "";
async function loadFiles() {
  try { S.files = (await api(M("/server/files/list?root=gcodes"))).sort((a, b) => b.modified - a.modified); filesErr = ""; }
  catch (e) { filesErr = e.message; if (!(S.files || []).length) S.files = []; renderFiles(); return; }   // a blank tab said nothing when the printer was offline
  renderFiles(); await ensureMeta(S.files.slice(0, 60).map(f => f.path)); renderFiles();
  await ensureMeta(S.files.slice(60).map(f => f.path)); renderFiles();   // the rest too: rows pulled up when files fold away had none purgeTries = 0; purgeLater();
}
let filesAll = false; const FILES_FIRST = 30;
function renderFiles() {
  const q = $("#fSearch").value.toLowerCase(), now = nowFile(), queued = new Set((S.queue || []).map(j => j.filename));
  const all = (S.files || []).filter(f => f.path.toLowerCase().includes(q));
  // files sliced for a filament no head holds (old PETG jobs once PLA went in) fold away at the bottom; a search shows everything
  const other = q ? [] : all.filter(f => f.path !== now && !queued.has(f.path) && S.meta[f.path] && fileHeads(S.meta[f.path]).need.length);
  const list = other.length ? all.filter(f => !other.includes(f)) : all;
  // old ones whose model is kept can go: Slice again makes them back in a minute or two
  const stale = other.filter(f => f.modified < Date.now() / 1000 - TIDY_DAYS * 86400 && modelOf(f.path));
  const tidy = stale.length ? `<div class="tidy note">${stale.length} of these ${stale.length > 1 ? "are" : "is"} over ${TIDY_DAYS} days old and can be sliced again from its model. <button class="btn sm ghost danger" id="tidyGo">Delete ${stale.length > 1 ? "those " + stale.length : "it"}</button></div>` : "";
  tidyList = stale.map(f => ({path: f.path, modified: f.modified}));
  const fold = inner => other.length ? `<details class="fold ffold"${filesFold ? " open" : ""}><summary>${ghead("", "Needs a different filament on a head", other.length)}</summary>${tidy}${inner}</details>` : "";
  const shown = q || filesAll ? list : list.slice(0, FILES_FIRST);   // 90 files was one very long page; a search still looks at all of them
  const more = list.length > FILES_FIRST && !q ? `<button class="btn sm ghost" id="filesMore" style="margin:8px 0 0 12px">${filesAll ? "Show fewer" : `Show all (${list.length})`}</button>` : "";
  const none = filesErr && !list.length ? `<div class="empty">Can't reach the printer, so its files can't be listed. It may be off or restarting.<div class="actions" style="justify-content:center;margin-top:10px"><button class="btn sm" id="fRetry">Try again</button></div></div>`
    : `<div class="empty">${q ? `No file names contain "${esc(q)}".` : "No files on the printer yet. Drop one above, or slice a design from Designs."}</div>`;
  const box = $("#fCards"), asList = fView() === "list";
  box.className = asList ? "list listview" : "cards";
  document.querySelectorAll("[data-fview]").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.fview === fView())));
  if (asList) {   // Linear-style rows by day; the file printing now and queued files are marked
    let last = "";
    const row = (f, i, grouped) => { const m = S.meta[f.path] || {}, d = dayLabel(f.modified), c = cost(m.filament_weight_total, m.filament_type);
      const head = grouped && d !== last ? ghead("", d, list.filter(x => dayLabel(x.modified) === d).length) : ""; if (grouped) last = d;
      const icon = f.path === now ? "progress" : queued.has(f.path) ? "waiting" : "file";   // every file had the dashed "waiting" circle
      const acts = `${!grouped && modelOf(f.path) ? `<button class="btn sm primary" data-reslice="${esc(f.path)}">Slice again with what's loaded</button>` : ""}${fileActs(f.path)}`, fh = fileHeads(m);
      const state = f.path === now ? "printing now" : queued.has(f.path) ? "in the queue" : "";
      return head + issue({icon, id: (grouped ? "F-" : "N-") + (i + 1), title: esc(f.path.replace(/\.gcode$/i, "")), tip: f.path,
        detail: [state ? esc(state) : "", fh.notes.length ? `<span class="hneed">${esc(fh.notes.join("; "))}</span>` : ""].filter(Boolean).join(" · "),
        meta: [fh.dots, m.estimated_time ? hm(m.estimated_time) : "", m.filament_weight_total ? Math.round(m.filament_weight_total) + " g" : "", purgeTag(m), c, thumbUrl(f.path, m) ? `<i class="mini" style="background-image:url('${thumbUrl(f.path, m)}')"></i>` : ""],
        acts, panel: (thumbUrl(f.path, m) ? `<div class="pimg" style="background-image:url('${thumbUrl(f.path, m)}'),radial-gradient(circle at 50% 40%,var(--stage),var(--stage-2) 75%)"></div>` : "") +
          pkv([["Slicer time", m.estimated_time ? hm(m.estimated_time) : ""], ["Filament", m.filament_weight_total ? Math.round(m.filament_weight_total) + " g" + (c ? " · " + c : "") : ""], ["Purge", purgeWords(m)],
               ["Heads", esc(fh.words) + (fh.notes.length ? `<br><span class="hneed">${esc(fh.notes.join("; "))}</span>` : "")], ["Layer height", m.layer_height ? m.layer_height + " mm" : ""], ["Height", m.object_height ? Math.round(m.object_height) + " mm" : ""],
               ["Sliced with", esc(m.slicer || "")], ["On the printer", day(f.modified)], ["Size", f.size ? (f.size / 1048576).toFixed(1) + " MB" : ""],
               ["State", f.path === now ? "printing now" : queued.has(f.path) ? "in the queue" : ""]])}); };
    box.innerHTML = (shown.map((f, i) => row(f, i, true)).join("") + more + fold(other.map((f, i) => row(f, i, false)).join(""))) || none;
    return;
  }
  const card = f => { const m = S.meta[f.path] || {};
    return `<div class="fcard"><div class="img" style="background-image:url('${thumbUrl(f.path, m)}')"></div><div class="body">
      <div class="t" title="${esc(f.path)}">${esc(f.path.replace(/\.gcode$/i, ""))}</div>
      <div class="s">${fileHeads(m).dots} ${m.estimated_time ? hm(m.estimated_time) : ""}${m.filament_weight_total ? " · " + Math.round(m.filament_weight_total) + " g" : ""}${m.purge_g >= 0.1 ? " · purge " + gstr(m.purge_g) + " g" : ""}${cost(m.filament_weight_total, m.filament_type) ? " · " + cost(m.filament_weight_total, m.filament_type) : ""}</div>${fileHeads(m).notes.length ? `<div class="s hneed">${esc(fileHeads(m).notes.join("; "))}</div>` : ""}
      <div class="s">${day(f.modified)}${m.slicer ? " · " + esc(m.slicer) : ""}</div>
      <div class="acts">${other.includes(f) && modelOf(f.path) ? `<button class="btn sm primary" data-reslice="${esc(f.path)}">Slice again with what's loaded</button>` : ""}${fileActs(f.path)}</div>
    </div></div>`; };
  box.innerHTML = all.length ? shown.map(card).join("") + more + fold(`<div class="cards">${other.map(card).join("")}</div>`) : none;
}
let filesFold = false, tidyList = [];   // filesFold: the folded group stays open across the re-renders a poll causes
const TIDY_DAYS = 14;   // the folded group stays open across the re-renders a poll causes
document.addEventListener("toggle", e => { if (e.target.classList?.contains("ffold")) filesFold = e.target.open; }, true);
const fView = () => { try { return localStorage.getItem("workshop-fview") || "list"; } catch (e) { return "list"; } };
document.querySelectorAll("[data-fview]").forEach(x => x.onclick = () => { try { localStorage.setItem("workshop-fview", x.dataset.fview); } catch (e) {} renderFiles(); });
$("#fSearch").oninput = renderFiles; $("#fRefresh").onclick = () => { S.meta = {}; loadFiles(); };
$("#fCards").addEventListener("click", e => {
  if (e.target.closest("#filesMore")) { filesAll = !filesAll; return renderFiles(); }
  if (e.target.closest("#tidyGo")) { const picked = tidyList.slice();
    return confirmSheet(`Delete ${picked.length} old file${picked.length > 1 ? "s" : ""}?`, `They are removed from the printer's storage. Each one's model stays on the Workshop computer, so it can be sliced again from its model. ${picked.map(f => f.path.replace(/\.gcode$/i, "")).join(", ")}`,
      "Delete", async () => {
        // looked at again now: the sheet may have stayed open while someone queued, printed or re-sliced one of them
        let q, st, files;
        try { [q, st, files] = await Promise.all([api(M("/server/job_queue/status")), api(M("/printer/objects/query?print_stats")), api(M("/server/files/list?root=gcodes"))]); }
        catch (err) { return toast("Nothing deleted: can't check the printer right now. " + err.message, true); }
        const queued = new Set((q.queued_jobs || []).map(j => j.filename)), ps = st.status.print_stats || {};
        const busy = ps.state === "printing" || ps.state === "paused" ? ps.filename : "", mod = Object.fromEntries(files.map(f => [f.path, f.modified]));
        const go = picked.filter(f => !queued.has(f.path) && f.path !== busy && !reslicing.has(f.path) && mod[f.path] === f.modified);
        let n = 0, failed = 0;
        for (const f of go) { try { await api(M("/server/files/gcodes/" + f.path.split("/").map(enc).join("/")), {method: "DELETE"}); n++; } catch (err) { failed++; } }
        const kept = picked.length - go.length;
        toast(`Deleted ${n}` + (kept ? `; kept ${kept} that changed since` : "") + (failed ? `; ${failed} could not be deleted` : ""), failed > 0); loadFiles(); }); }
  const b = e.target.closest("button"); if (!b) return;
  if (b.id === "fRetry") return loadFiles();
  if (b.dataset.prev) previewGcode(b.dataset.prev);
  if (b.dataset.reslice) resliceFile(b.dataset.reslice);
  if (b.dataset.q) addToQueue(b.dataset.q);
  if (b.dataset.print) { const st = S.status?.print_stats.state; if (st === "printing" || st === "paused") return toast("A print is running. Queue it instead.", true); bedCheck(b.dataset.print); }
  if (b.dataset.del) confirmSheet("Delete " + b.dataset.del + "?", "It is removed from the printer's storage.", "Delete", async () => { await api(M("/server/files/gcodes/" + b.dataset.del.split("/").map(enc).join("/")), {method: "DELETE"}); toast("Deleted"); loadFiles(); });
});
// a file sliced from a model sent from the page ("<model>-<preset>.gcode") whose model the Workshop computer kept
function modelOf(path) {
  const stem = path.replace(/\.gcode$/i, ""), models = (S.info && S.info.models) || [];
  for (const p of Object.keys((S.info && S.info.presets) || {}).sort((a, b) => b.length - a.length))
    if (stem.endsWith("-" + p) && stem.length > p.length + 1 && models.includes(stem.slice(0, -p.length - 1))) return stem.slice(0, -p.length - 1);
  return "";
}
const reslicing = new Set();   // a double tap must not start two slices that upload the same name
async function resliceFile(path, allow) {   // same model and preset, the filament loaded now; the new file replaces the old one
  if (reslicing.has(path)) return toast("Already slicing that one");
  const m = S.meta[path] || {}, w = m.filament_weights || m.filament_weight || [], cols = m.filament_colors || String(m.filament_colour || "").split(";");
  const colour = String(cols[Math.max(0, w.findIndex(g => g > 0))] || "#888888");
  closeSheet(); toast("Slicing " + path.replace(/\.gcode$/i, "") + " again with its preset. This takes a minute or two...");
  reslicing.add(path);
  try {
    const r = await post("/api/reslice", {file: path, colour, allow_substitute: !!allow});
    toast(`Ready with what's loaded: ${r.time}, ${r.total_g} g`); delete S.meta[r.file]; loadFiles();
  } catch (e) {   // the confirm sheet must not wait on the slice: it would close whatever sheet is open when it ends
    if (/Not loaded on any head/.test(e.message)) confirmSheet("No head holds that colour", e.message + " Slice it with the nearest loaded colour instead?", "Slice anyway", () => { resliceFile(path, true); });
    else toast(e.message, true);
  } finally { reslicing.delete(path); }
}
async function uploadFiles(files) {
  const models = [...files].filter(f => /\.(stl|3mf)$/i.test(f.name));
  if (models.length) sliceModel(models[0]);
  for (const f of [...files].filter(f => !/\.(stl|3mf)$/i.test(f.name))) {
    const fd = new FormData(); fd.append("file", f, f.name);
    toast("Sending " + f.name + "...");
    try { await api(M("/server/files/upload"), {method: "POST", body: fd}); toast("On the printer: " + f.name); } catch (e) { toast(e.message, true); }
  }
  loadFiles();
}
$("#fileIn").onchange = e => uploadFiles(e.target.files);
if (matchMedia("(hover: none)").matches) { const d = $("#drop"), inp = $("#fileIn");   // a phone can't drop
  d.innerHTML = `<u>Choose a file</u> to send to the printer. An <b>.stl</b> or <b>.3mf</b> is sliced here; a sliced .gcode goes straight on.`; d.append(inp); }
// a model from this device: pick the head (by its loaded colour) and a preset, slice it on the Workshop computer, send or queue it
function sliceModel(file) {
  const heads = (S.status && S.status.print_task_config) || {}, cols = (heads.filament_color_rgba || []).map(c => c.slice(0, 6));
  const types = heads.filament_type || [], presets = Object.entries(S.info.presets || {standard: "the printer's own profile"});
  const is3mf = /\.3mf$/i.test(file.name);
  const body = openSheet("Slice " + file.name, `
    ${is3mf ? `<p class="note">A 3MF keeps the parts and heads it was saved with.</p>` : `<div class="field"><label>Print it with</label><div class="ctrls" id="smHeads">${cols.map((c, i) =>
      `<button class="btn" data-c="${esc(c)}" aria-pressed="${i === 0}"><i style="display:inline-block;width:12px;height:12px;border-radius:50%;background:#${esc(c)};margin-right:6px"></i>T${i} ${esc(types[i] || "")}</button>`).join("")}</div></div>`}
    <div class="field"><label for="smPreset">Preset</label><select id="smPreset">${presets.map(([k, t]) => `<option value="${esc(k)}" ${k === (S.info.presets?.lean ? "lean" : "quality") ? "selected" : ""}>${esc(k)}: ${esc(t)}</option>`).join("")}</select></div>
    <label class="check"><input type="checkbox" id="smQueue"> Add it to the queue too (it still waits for someone to say the bed is clear)</label>
    <div class="actions"><button class="btn primary" id="smGo">Slice and send to the printer</button></div><div id="smOut"></div>`);
  let colour = cols[0] || "888888";
  body.querySelectorAll("[data-c]").forEach(b => b.onclick = () => { colour = b.dataset.c; body.querySelectorAll("[data-c]").forEach(x => x.setAttribute("aria-pressed", String(x === b))); });
  body.querySelector("#smGo").onclick = async () => {
    const go = body.querySelector("#smGo"); go.disabled = true; go.textContent = "Slicing...";
    const q = new URLSearchParams({name: file.name, colour, preset: body.querySelector("#smPreset").value, queue: body.querySelector("#smQueue").checked ? "1" : "0"});
    try {
      const r = await api("/api/upload-model?" + q, {method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file});
      body.querySelector("#smOut").innerHTML = `<div class="result"><b>${esc(r.file)}</b> is on the printer: ${esc(r.time)}, ${r.total_g} g${r.queued ? ", and in the queue" : ""}${r.queue_note ? ". " + esc(r.queue_note) : ""}.</div>`;
      go.textContent = "Sent"; loadFiles();
    } catch (e) { body.querySelector("#smOut").innerHTML = `<div class="result" style="color:var(--bad)">${esc(e.message)}</div>`; go.disabled = false; go.textContent = "Slice and send to the printer"; }
  };
}
const drop = $("#drop");
["dragenter", "dragover"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", e => uploadFiles(e.dataTransfer.files));
