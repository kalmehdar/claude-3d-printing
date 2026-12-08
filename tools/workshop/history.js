"use strict";
/* ---------- history ---------- */
let histAll = false; const HIST_FIRST = 12;
async function loadHistory() {
  loadWeek(); loadCosts(); loadTimelapses(); loadGallery();
  try {
    await loadAccuracy();
    if (!FR.jobs) await loadFrames();
    const [h, tot, rich] = await Promise.all([api(M("/server/history/list?limit=60&order=desc")), api(M("/server/history/totals")).catch(() => null),
      api("/api/history?limit=60").catch(() => [])]);   // result, grams per head, who started it, the gallery photo (an older Workshop: none)
    const R = Object.fromEntries((rich || []).map(r => [r.id, r]));
    const REP = {}; (rich || []).forEach(r => { if (r.why) { const f = REP[r.file] = REP[r.file] || {}; f[r.why] = (f[r.why] || 0) + 1; } });   // reasons per file
    const keeps = f => Object.entries(REP[f] || {}).filter(([, n]) => n > 1).map(([w, n]) => `${w} ${n} times. ${WHY_FIX[w] || ""}`).join(" ");
    const t = tot?.job_totals || {};
    const month = h.jobs.filter(j => new Date(j.start_time * 1000).getMonth() === new Date().getMonth() && j.status === "completed" && !(R[j.job_id] || {}).drying).length;
    $("#hStats").innerHTML = [["Prints finished", t.total_jobs ?? "-"], ["This month", month], ["Hours printing", t.total_print_time ? (t.total_print_time / 3600).toFixed(1) : "-"], ["Filament used", t.total_filament_used ? (t.total_filament_used / 1000).toFixed(0) + " m" : "-"]]
      .map(([k, v]) => `<div class="stat"><span>${k}</span><b>${v}</b></div>`).join("");
    let lastDay = "";
    const shownJobs = histAll ? h.jobs : h.jobs.slice(0, HIST_FIRST);   // a phone scrolled through 60 prints (about 11,000 px) to reach the bottom
    $("#hList").innerHTML = h.jobs.length ? shownJobs.map(j => { const a = accFor(j), d = dayLabel(j.start_time), photos = (FR.jobs || []).includes(runKey(j)), r = R[j.job_id] || {};
      const shot = r.photo ? "/gallery-photo/" + enc(r.photo) : "", gs = Object.entries(r.grams || {});
      const why = {cancelled: "cancelled", error: "stopped with an error"}[r.result] || "";
      const head = d !== lastDay ? ghead("", d, h.jobs.filter(x => dayLabel(x.start_time) === d).length) : ""; lastDay = d;
      return head + issue({icon: JOB_SI[j.status] || "queued", id: "P-" + parseInt(j.job_id, 16), title: esc(j.filename.replace(/\.gcode$/i, "")),
        detail: [r.drying ? "filament drying, nothing printed" : "", why && !r.drying ? `<span class="${r.result === "error" ? "hbad" : ""}">${why}${r.why ? ": " + esc(r.why) : ""}</span>` : "", r.who ? "by " + esc(r.who) : r.id && !r.drying && j.status !== "in_progress" ? "not via Workshop" : "",
                 a ? `slicer ${hm(j.metadata.estimated_time)}, took ${hm(j.total_duration)} · filament ${Math.round(a.filament * 100)}%` : ""].filter(Boolean).join(" · "),
        tip: j.status.replace("_", " "),
        meta: [new Date(j.start_time * 1000).toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"}), ...(j.status === "in_progress" ? ["printing now"] : r.drying ? ["dried " + hm(j.total_duration)] : [hm(j.print_duration), r.total_g ? `<span title="${esc(gs.map(([k, g]) => `${k} ${g} g`).join(", "))}">${Math.round(r.total_g)} g</span>` : (j.filament_used / 1000).toFixed(1) + " m", histCost(j)]),
               shot ? `<i class="mini" style="background-image:url('${shot}');background-size:cover"></i>` : j.metadata && thumbUrl(j.filename, j.metadata) ? `<i class="mini" style="background-image:url('${thumbUrl(j.filename, j.metadata)}')"></i>` : ""],
        panel: (shot ? `<img src="${shot}" alt="The finished part on the bed" style="width:100%;border-radius:8px;display:block;margin-bottom:12px">`
                : j.metadata && thumbUrl(j.filename, j.metadata) ? `<div class="pimg" style="background-image:url('${thumbUrl(j.filename, j.metadata)}'),radial-gradient(circle at 50% 40%,var(--stage),var(--stage-2) 75%)"></div>` : "")
          + pkv([["Result", esc(r.result ? {done: "finished", printing: "printing now", cancelled: "cancelled", error: "stopped with an error"}[r.result] || r.result : j.status.replace("_", " "))], ["What went wrong", esc(r.why || "")], ["Started by", esc(r.who || "")], ["Started", day(j.start_time)],
          ["Finished", j.end_time && j.status !== "in_progress" ? day(j.end_time) : ""], [r.drying ? "Dried for" : "Printing time", j.status === "in_progress" ? "printing now" : hm(r.drying ? j.total_duration : j.print_duration)],
          ["Overall", j.status === "in_progress" ? "" : hm(j.total_duration)], ["Slicer said", j.metadata?.estimated_time ? hm(j.metadata.estimated_time) : ""],
          ["Filament", r.drying ? "" : (j.filament_used / 1000).toFixed(1) + " m" + (histCost(j) ? " · " + histCost(j) : "")],
          ["Grams per head", gs.length ? esc(gs.map(([k, g]) => `${k} ${g} g`).join(", ")) + (j.status !== "completed" ? " (estimated for a stopped print)" : "") : ""],
          ["Keeps stopping", esc(keeps(j.filename))], ["Against slicer", a ? `filament ${Math.round(a.filament * 100)}%` : ""], ["Material", esc(mats(j.metadata?.filament_type))],
          ["Layer height", j.metadata?.layer_height ? j.metadata.layer_height + " mm" : ""], ["Photos", photos ? "yes" : ""]]),
        acts: (r.id && !r.drying && j.status !== "in_progress" && (!r.who || r.who_added) ? `<button class="btn sm ghost" data-pwho="${esc(j.job_id)}" data-file="${esc(j.filename)}">${r.who ? "Change who" : "Who printed this?"}</button>` : "") + (why && !r.drying ? `<button class="btn sm${r.why ? " ghost" : ""}" data-why="${esc(j.job_id)}" data-file="${esc(j.filename)}">${r.why ? "Change reason" : "What went wrong?"}</button>` : "") + (photos ? `<button class="btn sm ghost" data-photos="${esc(runKey(j))}">Photos</button>` : "") + (j.exists !== false ? `<button class="btn sm" data-again="${esc(j.filename)}" title="Puts it in the queue; starting still asks for an empty bed">Queue again</button>` : "")}); }).join("")
      + (h.jobs.length > HIST_FIRST ? `<button class="btn sm ghost" id="histMore" style="margin-top:8px">${histAll ? "Show fewer" : `Show all (${h.jobs.length})`}</button>` : "")
      : `<div class="empty">No prints yet.</div>`;
    const hm2 = $("#histMore"); if (hm2) hm2.onclick = () => { histAll = !histAll; loadHistory(); };
  } catch (e) { toast(e.message, true); }
}
const histCost = j => { const mat = (j.metadata || {}).filament_type || "";   // the printer's own metres, not the slicer's guess
  return j.filament_used ? cost(gramsFromMetres(j.filament_used / 1000, mat), mat) : ""; };
/* ---------- calibration results ---------- */
const CAL_WORDS = {"temperature": "Temperature tower", "max-flow": "Max flow", "pressure-advance": "Pressure advance",
                   "flow-ratio": "Flow ratio", "retraction": "Retraction", "other": "Other"};
// how the slicer's numbers compare with what the printer really did (Workshop /api/accuracy, from printer history)
let ACC = null;
async function loadAccuracy() {
  try { ACC = await api("/api/accuracy"); } catch (e) { return; }
  $("#accCard").hidden = !ACC.n; if (!ACC.n) return;
  const pct = r => (r >= 1 ? "+" : "") + Math.round((r - 1) * 100) + "%";
  $("#accInfo").innerHTML = `From ${ACC.n} finished print${ACC.n > 1 ? "s" : ""}: printing takes <b>${pct(ACC.time)}</b> against the slicer's time,
    and heating, homing and probing add about <b>${Math.round(ACC.prep_min)} min</b> before the first layer. Filament used is <b>${pct(ACC.filament)}</b>
    against the slicer (prints with colour changes use more). Finish times on the Now page are corrected by these.`;
}
function accFor(j) { return ACC && ACC.jobs.find(a => a.file === j.filename && Math.abs((a.t || 0) - (j.end_time || j.start_time || 0)) < 5); }
// one-tap tests (tools/caltest.py): each made test with its numbered pieces; a tap on a number records it and saves it to the profile
const CT_WORD = {"pressure-advance": "Pressure advance", "flow-ratio": "Flow ratio", "temperature": "Temperature"};
function renderWizard(r) {
  const made = r.made || [], files = (S.files || []).map(f => f.path);
  const answered = m => r.results.find(x => (x.note || "").includes(m.file) && x.t > m.t);
  $("#calWizard").innerHTML = made.length ? `<div class="list">${made.map(m => { const a = answered(m), on = files.includes(m.file);
    return `<div class="ctrow">${issueHtml({icon: a ? "done" : "progress", id: "T" + m.head, title: `${esc(CT_WORD[m.test] || m.test)} · ${esc(m.material)}`,
      detail: a ? `picked ${esc(a.value)}${a.saved ? ", profile change waiting for a pull request" : ""}` : `print it, then tap ${esc(m.read)}`,
      meta: [esc(m.time || ""), m.grams ? m.grams + " g" : "", on ? "" : "not on the printer any more"],
      acts: on && !a ? `<button class="btn sm" data-calq="${esc(m.file)}">Queue it</button>` : ""})}
      ${a ? "" : `<div class="pieces" role="group" aria-label="Best piece">${m.pieces.map(p => `<button class="btn sm" data-ctfile="${esc(m.file)}" data-ctn="${p.n}" title="${p.value}"><b>${p.n}</b><small>${p.value}</small></button>`).join("")}</div>`}</div>`; }).join("")}</div>`
    : `<div class="empty">No tests made yet.</div>`;
}
$("#calWizard").addEventListener("click", e => {
  const q = e.target.closest("[data-calq]"), b = e.target.closest("[data-ctfile]");
  if (q) addToQueue(q.dataset.calq);
  if (!b) return;
  const m = (S.calR.made || []).find(x => x.file === b.dataset.ctfile), p = m.pieces.find(x => x.n === +b.dataset.ctn);
  confirmSheet(`Piece ${p.n}: ${CT_WORD[m.test]} ${p.value}?`, `Recorded with a photo. Claude then opens a pull request changing the ${m.material} slicing profile from ${m.current}; Workshop slices with it once it is merged.`,
    "Record", async () => { try { const r = await post("/api/calibration", {file: m.file, piece: p.n, save: true});
      const sv = r.saved || {};
      toast(`Recorded. Claude opens the ${sv.material || m.material} profile change for you to merge.`);
      loadCalibration(); } catch (err) { toast(err.message, true); } });
});
function headOptions() {
  const tc = (S.status || {}).print_task_config || {};
  $("#ctHead").innerHTML = [0, 1, 2, 3].map(i => `<option value="${i}">T${i} ${esc([(tc.filament_type || [])[i], (tc.filament_sub_type || [])[i]].filter(v => v && v !== "NONE").join(" "))}</option>`).join("");
}
$("#ctMake").onclick = async () => {
  const btn = $("#ctMake"); btn.disabled = true; $("#ctNote").textContent = "Slicing the test…";
  try { const r = await post("/api/calibration-test", {test: $("#ctTest").value, head: +$("#ctHead").value});
    $("#ctNote").textContent = `${r.file} is on the printer: ${r.time}, ${r.grams} g. Start it from Files or the queue when the bed is clear.`; S.files = null; loadCalibration();
  } catch (e) { $("#ctNote").textContent = e.message; toast(e.message, true); } finally { btn.disabled = false; }
};
async function loadCalibration() {
  let r; try { r = await api("/api/calibration"); } catch (e) { return; }
  if (!S.files || !S.files.length) { try { S.files = (await api(M("/server/files/list?root=gcodes"))).sort((a, b) => b.modified - a.modified); } catch (e) {} }
  const sel = $("#calTest"); if (!sel.options.length) sel.innerHTML = Object.keys(r.tests).map(t => `<option value="${t}">${CAL_WORDS[t] || t}</option>`).join("");
  if (!$("#calFil").value && S.status) { const tc = S.status.print_task_config || {}; if (tc.filament_type) $("#calFil").value = [(tc.filament_vendor || [])[0], tc.filament_type[0]].filter(v => v && v !== "NONE").join(" "); }
  $("#calList").innerHTML = r.results.length ? r.results.map((x, i) => issue({icon: "done", id: "C-" + (r.results.length - i),
      panel: (x.photo ? `<div class="pimg" style="background-image:url('${esc(x.photo)}'),radial-gradient(circle at 50% 40%,var(--stage),var(--stage-2) 75%)"></div>` : "") + pkv([["Test", esc(CAL_WORDS[x.test] || x.test)], ["Value", esc(x.value)], ["Setting", esc(x.key || "")],
        ["Filament", esc(x.filament || "")], ["Recorded by", esc(x.who)], ["When", day(x.t)]]) + (x.note ? `<div class="pnote">${esc(x.note)}</div>` : ""),
      title: `${esc(CAL_WORDS[x.test] || x.test)}: ${esc(x.value)}`, detail: [x.key, x.note].filter(Boolean).map(esc).join(" · "),
      meta: [esc(x.filament || ""), esc(x.who), short(x.t), x.photo ? `<i class="mini" style="background-image:url('${esc(x.photo)}')"></i>` : ""]})).join("")
    : `<div class="empty">No calibration results yet.</div>`;
  S.calR = r; renderWizard(r); if (!$("#ctHead").options.length) headOptions();
}
$("#calSave").onclick = async () => {
  try { await post("/api/calibration", {test: $("#calTest").value, value: $("#calVal").value, filament: $("#calFil").value, note: $("#calNote").value});
    toast("Recorded, with a photo"); $("#calVal").value = $("#calNote").value = ""; loadCalibration(); } catch (e) { toast(e.message, true); }
};
const runKey = j => (j.filename.split("/").pop().replace(/\.[^.]+$/, "").replace(/[^A-Za-z0-9_.-]/g, "_").replace(/^\.+/, "") || "job") + "-" + j.job_id;   // matches printer.run_folder
$("#hList").addEventListener("click", e => { const p = e.target.closest("[data-photos]"); if (p) return openPhotos(p.dataset.photos);
  const w = e.target.closest("[data-why]"); if (w) return whySheet(w.dataset.why, w.dataset.file);
  const pw = e.target.closest("[data-pwho]"); if (pw) return printWhoSheet(pw.dataset.pwho, pw.dataset.file);
  const b = e.target.closest("[data-again]"); if (b) addToQueue(b.dataset.again); });
// one tap on what went wrong with a stopped print, so History and Claude can see patterns (Khalid, 30 Nov)
const WHY_FIX = {"came off the bed": "Wash the plate with soap and water, add a brim, and use glue stick for PETG on the smooth plate.",
  "spaghetti": "Usually it came loose first: same fixes as coming off the bed, and check the first layer.",
  "stringing or blobs": "Dry the filament, and try a little more retraction or a lower nozzle temperature.",
  "layer shift": "Check nothing on the bed or the gantry is catching, and try a slower outer wall speed.",
  "not extruding or clogged": "Check the spool turns freely and the filament is dry; a cold pull can clear the nozzle.",
  "wrong filament or colour": "Check the heads before starting: each head card shows what is loaded."};
const WHY_REASONS = ["came off the bed", "spaghetti", "stringing or blobs", "layer shift", "not extruding or clogged", "wrong filament or colour", "cancelled on purpose", "something else"];
function whySheet(jobId, file) {
  const b = openSheet("What went wrong?", `<p class="note">${esc(file.replace(/\.gcode$/i, ""))}</p><div class="actions" style="flex-wrap:wrap">${WHY_REASONS.map(w => `<button class="btn" data-pick="${esc(w)}">${esc(w[0].toUpperCase() + w.slice(1))}</button>`).join("")}</div>`);
  b.querySelectorAll("[data-pick]").forEach(x => x.onclick = async () => {
    try { await post("/api/why", {job_id: jobId, why: x.dataset.pick}); toast("Saved"); closeSheet(); loadHistory(); } catch (err) { toast(err.message, true); } });
}

// a print started at the printer's screen or in Fluidd has no name; one tap adds it so the months and the recap count it (Khalid, 30 Nov)
function printWhoSheet(jobId, file) {
  const b = openSheet("Who printed this?", `<p class="note">${esc(file.replace(/\.gcode$/i, ""))} was started at the printer or in Fluidd, so no name was logged.</p>
    <div class="actions"><button class="btn" data-pw="Khalid">Khalid</button><button class="btn" data-pw="Mohamed">Mohamed</button></div>
    <div class="field" style="margin-top:12px"><label for="pwOther">Someone else</label><input id="pwOther" maxlength="24"></div>
    <div class="actions"><button class="btn primary" id="pwSave">Save</button></div>`);
  const save = async n => { n = (n || "").trim(); if (!n) return;
    try { await post("/api/print-who", {job_id: jobId, who: n}); toast("Saved"); closeSheet(); loadHistory(); } catch (err) { toast(err.message, true); } };
  b.querySelectorAll("[data-pw]").forEach(x => x.onclick = () => save(x.dataset.pw));
  b.querySelector("#pwSave").onclick = () => save(b.querySelector("#pwOther").value);
}
