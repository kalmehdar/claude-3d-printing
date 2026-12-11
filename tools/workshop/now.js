"use strict";
/* ---------- cancel one part: marked picture first, then only that part (EXCLUDE_OBJECT) ---------- */
const partWord = n => n.replace(/_ID_\d+_COPY_\d+$/i, "").replace(/_/g, " ").toLowerCase().replace(/^./, c => c.toUpperCase());
async function loadParts() {
  loadParts.t = Date.now();
  let p; try { p = await api("/api/parts"); } catch (e) { return; }
  const show = p.objects.length > 1;   // one part only: cancelling it would be the whole print, so no card
  $("#partsCard").hidden = !show; if (!show) return;
  $("#partsMap").src = "/parts-map.png?t=" + Date.now();
  $("#partsList").innerHTML = p.objects.map(o => { const gone = p.excluded.includes(o.name), now = o.name === p.current;
    return issueHtml({icon: gone ? "cancelled" : now ? "progress" : "queued", id: "", title: esc(partWord(o.name)),
      meta: [gone ? "cancelled" : now ? "printing now" : "waiting its turn"],
      acts: gone || p.left.length < 2 ? "" : `<button class="btn sm danger" data-cpart="${esc(o.name)}">Cancel this part</button>`}); }).join("");
}
$("#partsList").addEventListener("click", e => { const b = e.target.closest("[data-cpart]"); if (!b) return;
  const name = b.dataset.cpart;
  const body = openSheet("Cancel one part?", `<div class="two"><div><img src="/parts-map.png?mark=${encodeURIComponent(name)}&t=${Date.now()}" alt="The bed from above, the part to cancel in red" style="width:100%;border-radius:10px;background:#121316"></div>
      <div><img src="/cam.jpg?t=${Date.now()}" alt="The printer right now" style="width:100%;border-radius:10px"></div></div>
    <p><b>${esc(partWord(name))}</b> (red) stops printing; every other part carries on. This can't be undone for this print.</p>
    <div class="actions"><button class="btn danger" id="cpYes">Cancel only this part</button><button class="btn" id="cpNo">Keep printing</button></div>`);
  body.querySelector("#cpNo").onclick = closeSheet;
  body.querySelector("#cpYes").onclick = async () => { try { await post("/api/parts", {name}); toast("Cancelled: " + partWord(name)); closeSheet(); loadParts(); } catch (err) { toast(err.message, true); } };
});

const DEFECT = {1: "something left on the bed", 2: "spaghetti (loose strands where the part should be)", 3: "residue on the bed", 4: "a dirty nozzle"};
const STATE_WORD = {printing: "Printing", paused: "Paused", complete: "Finished", cancelled: "Cancelled", error: "Error", standby: "Ready"};
function render() {
  const s = S.status, ps = s.print_stats, ds = s.display_status || {}, info = ps.info || {};
  const st = s.webhooks.state !== "ready" ? "error" : ps.state;
  const pill = $("#statePill"); pill.textContent = s.webhooks.state !== "ready" ? (s.webhooks.state_message || "Not ready") : STATE_WORD[ps.state] || ps.state; pill.className = "pill " + st;
  const tc = s.print_task_config || {};
  if (tc.filament_color_rgba) S.colours = tc.filament_color_rgba.map(c => "#" + c.slice(0, 6));
  const p = Math.round(100 * (ds.progress || 0));
  const active = ps.state === "printing" || ps.state === "paused";
  $("#ring").style.setProperty("--p", active || ps.state === "complete" ? p : 0);
  $("#ring").className = "jbar" + (ps.state === "paused" ? " paused" : ps.state === "complete" ? " done" : "");
  $("#ring").setAttribute("aria-valuenow", String(p));
  $("#jIcon").innerHTML = SI[{printing: "progress", paused: "waiting", complete: "done", cancelled: "cancelled", error: "error"}[ps.state] || "queued"];
  const pre = (ps.filename || "").match(/-(draft|standard|strong|solid|fine|quality|polished|low-waste)\.gcode$/);
  $("#jPreset").hidden = !pre; if (pre) $("#jPreset").textContent = pre[1];
  $("#pct").textContent = active || ps.state === "complete" ? p + "%" : "-";
  // warming up: any heater with a target still more than 3 degrees short
  const warm = [["Bed", s.heater_bed], ...["extruder", "extruder1", "extruder2", "extruder3"].map((n, i) => ["T" + i, s[n]])]
    .filter(([, h]) => h && h.target > 0 && h.temperature < h.target - 3);
  const heating = ps.state === "printing" && !(info.current_layer > 0) && warm.length;
  $("#ringSub").textContent = heating ? "heating" : ps.state === "printing" && info.total_layer && !(info.current_layer > 0) ? "getting ready" : STATE_WORD[ps.state]?.toLowerCase() || ps.state;
  $("#warm").innerHTML = heating ? "Heating " + warm.map(([n, h]) => `${n} <b>${Math.round(h.temperature)}° → ${Math.round(h.target)}°</b>`).join(" · ") : "";
  $("#warm").hidden = !heating;
  // why it is paused (the printer's own spaghetti detector writes print_stats.exception, see printer.hold) and whether
  // RESUME will be taken yet: print_stats paused, pause_resume.is_paused, the machine's action code idle
  const ex = ps.exception || {}, why = ex.id === 532 && DEFECT[ex.code] ? "The printer's camera paused it: " + DEFECT[ex.code] + "." : ex.message || ps.message || "";
  const canResume = ps.state === "paused" && (s.pause_resume || {}).is_paused !== false && !((s.machine_state_manager || {}).action_code);
  $("#why").hidden = !(ps.state === "paused" || ex.id);
  $("#why").innerHTML = `<b>${esc(ps.state === "paused" ? "Paused" : "Pausing")}</b> ${esc(why || "Look at the camera before resuming.")}`
    + (ps.state === "paused" || ex.id ? `<span class="note">${canResume ? "Look at the camera and the printer's screen, then Continue if the part is fine." : "Continue unlocks once the printer has finished pausing."}</span>` : "");
  if (ps.filename && !S.meta[ps.filename] && S.metaWant !== ps.filename) { S.metaWant = ps.filename; ensureMeta([ps.filename]).then(render); }
  const est = (S.meta[ps.filename] || {}).estimated_time;
  $("#jobFile").textContent = (ps.filename || "Nothing printing").replace(/\.gcode$/i, ""); $("#jobFile").title = ps.filename || "";
  // free and nothing to collect: say so and offer the two things a person usually wants, not a card of dashes (8 Dec)
  const cleared = S.bed && S.bed.state === "clear";   // a finished part taken off counts as free too
  const free = !active && (cleared || !["complete", "error", "cancelled"].includes(ps.state)) && !(S.bed && S.bed.state === "part waiting");
  $("#jIdle").hidden = !free; $("#jobCard").classList.toggle("free", free);
  if (free) $("#jobFile").textContent = "Free";
  const pal = (s["gcode_macro SET_PRINT_STATS_INFO"] || {}).pause_at_layer || {};
  // tool changes done and left: offsets of each real head change in the file, against how far the printer has read it
  if (!active) S.tcFor = null;   // a new job reads the offsets again, even for the same file name re-sliced (review, 24 Nov)
  if (active && ps.filename && S.tcFor !== ps.filename) { S.tcFor = ps.filename; S.tc = null; api("/api/tool-changes?file=" + encodeURIComponent(ps.filename)).then(r => { S.tc = r; render(); }).catch(() => {}); }
  const tc2 = active && S.tc && S.tc.total ? S.tc : null, pos = (s.virtual_sdcard || {}).file_position || 0;
  const done = tc2 ? tc2.offsets.filter(o => o < pos).length : 0;
  $("#kLayer").textContent = [info.total_layer ? `Layer ${info.current_layer} of ${info.total_layer}` : "",
    tc2 ? `tool change ${done} of ${tc2.total}` : "", active && pal.enable ? `pauses at layer ${pal.layer}` : ""].filter(Boolean).join(" · ");
  let left = null;
  let guess = false;
  const rm = active && S.tc && S.tcFor === ps.filename ? S.tc.remain || [] : [];   // the slicer's minutes left by file position (time_left in workshop.py)
  let rNow = rm.length ? rm[0][1] : 0; for (const [at, m] of rm) { if (at > pos) break; rNow = m; }
  // Pace from when the slicer's clock started moving (layer 1 under way), not from print_duration: the printer starts that
  // clock at the load purge, so loading and bed probing read as slow printing (10 Dec: 25 min of prep showed 12 h for a 5 h print)
  if (!active || !rm.length) S.pace = null;
  else if ((!S.pace || S.pace.file !== ps.filename) && rNow < rm[0][1]) S.pace = {file: ps.filename, d0: ps.print_duration, r0: rNow};
  const paced = S.pace && S.pace.file === ps.filename ? S.pace.r0 - rNow : 0;   // slicer minutes this page has watched
  const kAcc = ACC && ACC.n >= 2 ? ACC.time : 1;
  if (ps.state === "printing" && paced >= 10) left = rNow * (ps.print_duration - S.pace.d0) / paced;
  else if (ps.state === "printing" && S.pace) { left = rNow * 60 * kAcc; guess = true; }   // printing but too early to pace: the slicer's minutes left
  else if (ps.state === "printing" && ds.progress > 0.02) { const d = ps.print_duration || ps.total_duration || 0;   // a drying run never extrudes, so print_duration stays 0
    left = d * (1 - ds.progress) / ds.progress; }
  else if (active && est) {   // early on: the slicer's estimate, corrected by what past prints really took
    const k = kAcc, prep = ACC && ACC.n >= 2 && !(info.current_layer > 0) ? ACC.prep_min * 60 : 0;
    left = Math.max(est * k - ps.print_duration, 0) + prep; guess = true; }
  $("#kLeft").textContent = left != null ? (guess ? "about " : "") + hm(left) : "-";
  $("#kEnd").textContent = left != null ? (guess ? "about " : "") + clock(new Date(Date.now() + left * 1000)) : "-";
  $("#kLeft").parentElement.hidden = $("#kEnd").parentElement.hidden = left == null;   // no dashes once it ends
  $("#ctlCard").classList.toggle("busy", active); $("#calCard").hidden = active;   // Printer tab: hide what Workshop refuses mid-print
  if (active) $("#lastCard").hidden = true;   // loadLast can run before the first status arrives and show the previous print mid-print
  $("#kDur").textContent = ps.print_duration ? hm(ps.print_duration) : "-";
  const jm = S.meta[ps.filename] || {}, jobCost = cost(jm.filament_weight_total, jm.filament_type);
  // grams so far, live: the printer's measured length as a share of the slicer's, times the slicer's grams per head
  // (Khalid, 11 Dec: "4.4 m used of 98 g" mixed units, and the head's grams only dropped once the print ended)
  const frac = active && jm.filament_total ? Math.min(1, (ps.filament_used || 0) / jm.filament_total) : 0, liveG = (jm.filament_weights || []).map(w => w * frac);
  const used = frac && jm.filament_weight_total ? Math.round(jm.filament_weight_total * frac) + "\u00a0g used" : ps.filament_used ? (ps.filament_used / 1000).toFixed(1) + "\u00a0m used" : "", grams = jm.filament_weight_total ? Math.round(jm.filament_weight_total) + "\u00a0g" : "";   // "87" and "g" were split across lines
  $("#kFilL").textContent = jobCost ? "Cost" : "Filament";   // the print's cost up front: slicer grams at the spool's price (23 Nov)
  // the prime tower (tool-change purges and the tower itself) from the same read as the tool changes: plastic for the bin
  const tw = active && S.tc && S.tcFor === ps.filename && S.tc.tower_g >= 1 ? S.tc.tower_g : 0;
  const twTxt = tw ? `tower and purge ${Math.round(tw)} g${cost(tw, jm.filament_type) ? " (" + cost(tw, jm.filament_type) + ")" : ""}` : "";
  $("#kFil").innerHTML = jobCost ? `${jobCost}<small>${[grams, used, twTxt].filter(Boolean).join(" · ")}</small>` : esc([[used, grams && "of " + grams].filter(Boolean).join(" "), twTxt].filter(Boolean).join(" · ") || "-");
  $("#kFil").title = tw ? "Grams going into the prime tower: purging between colours and the tower itself. Included in the cost." : "";
  document.title = (ps.state === "paused" ? "Paused · " : active ? `${p}% · ` : ps.state === "complete" ? "Finished · " : "") + "Workshop";
  $("#hStat").textContent = active ? `${(ps.filename || "").replace(/\.gcode$/, "")} · ${p}%${$("#kEnd").textContent !== "-" ? " · ends " + $("#kEnd").textContent.replace("about ", "~") : ""}` : "";
  const acts = [];
  if (ps.state === "printing") acts.push(`<button class="btn" data-a="pause">Pause</button>`);
  if (ps.state === "paused" || ex.id === 532) acts.push(`<button class="btn primary" data-a="resume" ${canResume ? "" : "disabled"}>Continue</button>`);
  if (active) acts.push(`<button class="btn danger" data-a="cancel">Cancel print</button>`);
  if (active) acts.push(`<button class="btn" data-a="pauseat">Pause at layer</button>`);
  const sp = Math.round(100 * ((s.gcode_move || {}).speed_factor || 1));
  if (active) acts.push(`<span class="jspeed"><span class="note">Speed</span><span class="seg"><button class="btn sm" data-a="slower" aria-label="Slower" ${sp <= 50 ? "disabled" : ""}>−</button><b>${sp}%</b><button class="btn sm" data-a="faster" aria-label="Faster" ${sp >= 150 ? "disabled" : ""}>+</button></span></span>`);
  if (!active && ps.filename) acts.push(`<button class="btn" data-a="again">Print again</button>`);
  if (!active) acts.push(`<button class="btn ghost" data-a="cool">Heaters off</button>`);
  $("#jobActions").innerHTML = acts.join("");
  // slots
  const names = ["extruder", "extruder1", "extruder2", "extruder3"];
  $("#slots").innerHTML = names.map((n, i) => { const e = s[n] || {}; const on = e.state === "ACTIVATE";
    const fs = feedState(i), loaded = fs ? fs.cls !== "empty" : (!tc.filament_exist || tc.filament_exist[i]);
    const canUnload = !active && (fs ? fs.cls === "in" : loaded && tc.filament_exist) && !(tc.filament_soft || [])[i];
    const sp = ((S.spools || {}).heads || {})["T" + i], left = sp ? Math.max(0, Math.round(sp.start_g - sp.used_g - (liveG[i] || 0))) : null;   // counts down during the print
    const rgba = (tc.filament_color_rgba || [])[i], odd = sp && loaded ? spoolMismatch(sp.spool, (tc.filament_type || [])[i], rgba) : "";
    const says = odd === odd.toUpperCase() ? (tc.filament_type || [])[i] : colourWord(rgba);   // materials come back upper case, colours lower
    const dry = sp && !odd ? dryness(sp, (tc.filament_type || [])[i]) : null;
    const acts = `${!active ? `<button class="btn sm ghost" data-setfil="${i}">Set</button><button class="btn sm${odd ? "" : " ghost"}" data-newspool="${i}">New spool</button>${sp ? `<button class="btn sm ghost" data-weigh="${i}">Weigh</button><button class="btn sm ghost" data-dried="${i}">Dried</button>` : ""}` : ""}${canUnload ? `<button class="btn sm ghost" data-unload="${i}">Unload</button>` : ""}${!active && fs && fs.cls === "parked" ? `<button class="btn sm ghost" data-load="${i}">Load</button>` : ""}`;
    return `<div class="slot${on ? " active" : ""}"><span class="swatch" style="background:${loaded ? S.colours[i] || "#555" : "transparent"}"></span>
      <div class="hname"><b>T${i}</b> ${loaded ? esc((tc.filament_type || [])[i] || "?") : "Empty"}<small>${loaded ? esc((tc.filament_sub_type || [])[i] || "") : ""}${fs ? (FEED_TIP[fs.raw] || FEED_TIP[fs.cls] ? `<button type="button" class="state tip ${fs.cls}" data-tip="${esc(FEED_TIP[fs.raw] || FEED_TIP[fs.cls])}">${esc(fs.word)}</button>` : `<span class="state ${fs.cls}">${esc(fs.word)}</span>`) : ""}${odd ? `<button type="button" class="dry damp tip" data-tip="Workshop's spool record says ${esc(sp.spool)}, the printer reports ${esc(says)}. Spool changed? Press New spool with its weight. Printer wrong? Press Set. Until then grams left and open days are off.">${esc(odd)} or ${esc(says)}?</button>` : ""}${dry ? `<button type="button" class="dry tip${dry.damp ? " damp" : ""}" data-tip="${esc(dry.tip)}">${esc(dry.word)}</button>` : ""}</small></div>
      <span class="htemp${on ? " hot" : ""}">${Math.round(e.temperature || 0)}°<small>${e.target ? " / " + Math.round(e.target) + "°" : ""}</small></span>
      <span class="hg${odd ? " doubt" : sp && left < (S.spools.low_g || 200) ? " warn" : ""}" title="${sp ? esc(sp.spool) : ""}">${sp ? left + " g" : ""}</span>
      ${acts ? `<div class="hacts">${acts}</div>` : ""}</div>`; }).join("");
  $("#temps").innerHTML = `Bed <b>${Math.round(s.heater_bed.temperature)}°</b>${s.heater_bed.target ? " / " + Math.round(s.heater_bed.target) + "°" : ""}`;
  const led = s["led cavity_led"]; const lit = led && led.color_data && led.color_data[0].some(v => v > 0);
  $("#lightBtn").setAttribute("aria-pressed", String(!!lit)); $("#lightBtn").textContent = lit ? "Light on" : "Light off";
  const pl = document.querySelector('[data-ctl="light"]'); pl.setAttribute("aria-pressed", String(!!lit)); pl.textContent = lit ? "Light on" : "Light off";   // it said only "Light", on or off
  heaterNames(tc);
  renderBuy(); renderBanner(); renderDetector();
  // queue badge + next up
  const next = S.queue[0];
  const nm = next && (S.meta[next.filename] || {});
  $("#nextUp").innerHTML = next ? `<div class="list">${issueHtml({icon: "queued", id: "Q-1", title: esc(next.filename.replace(/\.gcode$/i, "")),
      meta: [nm.estimated_time ? hm(nm.estimated_time) : "", nm.filament_weight_total ? Math.round(nm.filament_weight_total) + " g" : "", cost(nm.filament_weight_total, nm.filament_type),
             thumbUrl(next.filename, nm) ? `<i class="mini" style="background-image:url('${thumbUrl(next.filename, nm)}')"></i>` : ""],
      acts: ""})}</div>` + (S.queue.length > 1 ? `<p class="note" style="margin:8px 0 0">and ${S.queue.length - 1} more in the queue</p>` : "")
    : `Nothing queued. <a href="#designs" onclick="go('designs');return false">Pick a design</a> or <a href="#files" onclick="go('files');return false">a file</a>.` + shelfHtml();
  if (!next && !DESIGNS && !shelfAsked) { shelfAsked = true; api("/api/designs").then(d => { DESIGNS = DESIGNS || d; render(); }).catch(() => {}); }
}
// the printer's own spaghetti detector (defect_detection: main_enable, noodle.enable, noodle.sensitivity)
function renderDetector() {
  const d = (S.status || {}).defect_detection; $("#detCard").hidden = !d; if (!d) return;
  const n = d.noodle || {}, on = !!(d.main_enable && n.enable);
  $("#detState").textContent = on ? `on, ${n.sensitivity || "?"} sensitivity` : "off";
  document.querySelectorAll("[data-det]").forEach(b => b.setAttribute("aria-pressed", String((b.dataset.det === "on") === on)));
  document.querySelectorAll("[data-dets]").forEach(b => { b.setAttribute("aria-pressed", String(b.dataset.dets === n.sensitivity)); b.disabled = !on; });
}
$("#detCard").addEventListener("click", async e => {
  const b = e.target.closest("[data-det],[data-dets]"); if (!b || b.getAttribute("aria-pressed") === "true") return;
  const body = b.dataset.det ? {action: "detector", spaghetti: b.dataset.det === "on"} : {action: "detector", sensitivity: b.dataset.dets};
  try { const r = await post("/api/control", body); toast(r.done); poll(); } catch (err) { toast(err.message, true); }
});
$("#jobActions").addEventListener("click", async e => {
  const a = e.target.closest("button")?.dataset.a; if (!a) return;
  try {
    if (a === "pause") { await post(M("/printer/print/pause")); toast("Pausing"); }
    if (a === "resume") {
      if ((S.status.print_stats.exception || {}).id !== 532) {
        try { await post("/api/control", {action: "resume"}); toast("Continuing"); return; }
        catch (err) { if (!/photo watch/.test(err.message)) throw err; }   // the photo watch paused it: the same check below
      }
      return confirmSheet("Is the part fine?", "A camera paused this print. Look at the camera (or the printer) first: continue only if the part has not come loose and there is no tangle of plastic.",
        "Continue print", async () => { await post("/api/control", {action: "resume", person_checked: true}); toast("Continuing"); });
    }
    if (a === "cancel") return confirmSheet("Cancel this print?", "The print stops and cannot be resumed.", "Cancel print", async () => { await post(M("/printer/print/cancel")); toast("Cancelling"); });
    if (a === "again") return bedCheck(S.status.print_stats.filename);
    if (a === "pauseat") {   // the printer pauses itself at that layer: for magnets, nuts or a colour change by hand
      const info = S.status.print_stats.info || {}, pal = (S.status["gcode_macro SET_PRINT_STATS_INFO"] || {}).pause_at_layer || {};
      const body = openSheet("Pause at a layer", `<p class="note">The printer pauses on its own when it reaches that layer, so you can drop in magnets or nuts, then resume. It is on layer ${info.current_layer || 0} of ${info.total_layer || "?"}.</p>
        <div class="field"><label for="palN">Layer</label><input id="palN" type="number" min="${(info.current_layer || 0) + 1}" max="${info.total_layer || 9999}" value="${pal.enable ? pal.layer : (info.current_layer || 0) + 1}"></div>
        <div class="actions"><button class="btn primary" id="palSet">Pause there</button>${pal.enable ? `<button class="btn" id="palOff">Don't pause (was layer ${pal.layer})</button>` : ""}</div>`);
      body.querySelector("#palSet").onclick = async () => { const n = parseInt(body.querySelector("#palN").value, 10);
        if (!(n > (info.current_layer || 0))) return toast("Pick a layer after the current one", true);
        try { await gcode(`SET_PAUSE_AT_LAYER LAYER=${n}`); toast(`Pauses at layer ${n}`); closeSheet(); poll(); } catch (err) { toast(err.message, true); } };
      const off = body.querySelector("#palOff"); if (off) off.onclick = async () => { try { await gcode("SET_PAUSE_AT_LAYER ENABLE=0"); toast("No pause"); closeSheet(); poll(); } catch (err) { toast(err.message, true); } };
      return;
    }
    if (a === "cool") { await gcode("TURN_OFF_HEATERS"); toast("Heaters off"); }
    if (a === "slower" || a === "faster") {   // 10% steps, 50-150% (Workshop refuses anything outside)
      const now = Math.round(100 * ((S.status.gcode_move || {}).speed_factor || 1)), to = Math.max(50, Math.min(150, now + (a === "faster" ? 10 : -10)));
      await gcode(`M220 S${to}`); toast(`Speed ${to}%`); }
    poll();
  } catch (err) { toast(err.message, true); }
});
let FILAMENTS = null;
async function setFilament(i) {
  try { FILAMENTS ||= await api("/api/filaments"); } catch (e) { return toast(e.message, true); }
  const tc = S.status.print_task_config || {}, cur = (tc.filament_type || [])[i];
  const types = Object.keys(FILAMENTS);
  const b = openSheet(`What's on T${i}?`, `
    <div class="field"><label for="fType">Type</label><select id="fType">${types.map(t => `<option ${t === cur ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></div>
    <div class="field"><label for="fVendor">Brand (as on the spool; one the printer doesn't know uses its generic settings)</label><input id="fVendor" list="fVendors" value="${esc((tc.filament_vendor || [])[i] && tc.filament_vendor[i] !== "NONE" ? tc.filament_vendor[i] : "generic")}"><datalist id="fVendors"></datalist></div>
    <div class="field"><label for="fSub">Sub-type</label><select id="fSub"></select></div>
    <div class="field"><label for="fColour">Colour</label><input id="fColour" type="color" value="#${esc(((tc.filament_color_rgba || [])[i] || "FFFFFF").slice(0, 6))}"></div>
    <div class="actions"><button class="btn primary" id="fSave">Save to the printer</button><button class="btn" id="fCancel">Cancel</button></div>
    <p class="note">This is what the printer's screen asks after you load a spool. Saving resets that head's flow calibration, as the screen does. Snapmaker's chipped spools set themselves.</p>`);
  const fill = () => { const v = FILAMENTS[b.querySelector("#fType").value] || {};
    b.querySelector("#fVendors").innerHTML = Object.keys(v).map(x => `<option value="${esc(x)}">`).join("");
    const subs = [...new Set([...(v[b.querySelector("#fVendor").value] || []), ...(v.generic || ["generic"])])];
    b.querySelector("#fSub").innerHTML = subs.map(x => `<option ${x === (tc.filament_sub_type || [])[i] ? "selected" : ""}>${esc(x)}</option>`).join(""); };
  b.querySelector("#fType").onchange = fill; b.querySelector("#fVendor").oninput = fill; fill();
  b.querySelector("#fCancel").onclick = closeSheet;
  b.querySelector("#fSave").onclick = async () => {
    try {
      const r = await post("/api/filament", {head: `T${i}`, type: b.querySelector("#fType").value, vendor: b.querySelector("#fVendor").value.trim(),
        sub: b.querySelector("#fSub").value, colour: b.querySelector("#fColour").value.slice(1)});
      toast(r.result); closeSheet(); poll();
    } catch (e) { toast(e.message, true); }
  };
}
async function loadBed() { try { S.bed = await api("/api/bed"); } catch (e) { /* banner falls back to the printer state */ }
  try { S.plate = (await api("/api/plate")).plate; } catch (e) { /* older Workshop: no plate switch */ }
  try { S.maint = await api("/api/maintenance"); } catch (e) { S.maint = []; }
  if (tab === "printer") renderMaint(); }   // opened straight on #printer, the card was drawn before the list came and stayed hidden
async function loadSpools() { try { S.spools = await api("/api/spools"); } catch (e) { /* the head cards just leave grams out */ } }
// the material ("PETG") or colour ("black") Workshop's spool record names when the printer reports another, else "": a spool
// swapped on the printer's screen without New spool here leaves grams and open days counting the old spool (29 Nov: T0/T1
// by material; 7 Dec: white and black PETG swapped between T2 and T3). Mirrors spool_mismatch in workshop.py
const COLOUR_WORDS = {white: "white", black: "black", grey: "grey", gray: "grey", silver: "grey", red: "red", orange: "orange",
                      yellow: "yellow", green: "green", blue: "blue", purple: "purple", violet: "purple"};
const NEAR_COLOURS = ["grey black", "grey white", "orange red", "orange yellow", "blue purple"];   // a shade apart, not a swap
// the plain colour a printer-reported colour reads as ("E2DEDBFF" -> "white"), else "". Mirrors colour_word in workshop.py
function colourWord(rgba) {
  const c = String(rgba || "").slice(0, 6);
  if (!/^[0-9a-f]{6}$/i.test(c)) return "";
  const [r, g, b] = [0, 2, 4].map(k => parseInt(c.slice(k, k + 2), 16) / 255), v = Math.max(r, g, b), d = v - Math.min(r, g, b);
  if (v < 0.25) return "black";
  if (d / v < 0.15) return v > 0.8 ? "white" : "grey";
  const h = (60 * (v === r ? (g - b) / d : v === g ? 2 + (b - r) / d : 4 + (r - g) / d) + 360) % 360;
  return [[15, "red"], [38, "orange"], [70, "yellow"], [165, "green"], [255, "blue"], [330, "purple"], [361, "red"]].find(([top]) => h < top)[1];
}
function spoolMismatch(name, type, rgba) {
  const said = String(name || "").toUpperCase().match(/\b(PLA|PETG|TPU|ABS|ASA|PC|PA|NYLON|PVA|HIPS)\b/), t = String(type || "").toUpperCase().replace(/^NYLON/, "PA");
  if (said && t && t !== "NONE" && !t.startsWith(said[1].replace("NYLON", "PA"))) return said[1];   // NONE: no type set on the printer
  const col = (String(name || "").toLowerCase().match(/[a-z]+/g) || []).map(w => COLOUR_WORDS[w]).find(Boolean) || "", now = colourWord(rgba);
  return !col || !now || col === now || NEAR_COLOURS.includes(col + " " + now) || NEAR_COLOURS.includes(now + " " + col) ? "" : col;
}
// how long a head's spool has been open since New spool or Dried, against its material's rule-of-thumb limit (server DRY_DAYS)
function dryness(sp, mat) {
  const days = Math.floor((Date.now() / 1000 - Math.max(sp.since || 0, sp.dried || 0)) / 86400);
  const m = String(mat || "").toUpperCase().replace(/[^A-Z]/g, ""), dd = (S.spools || {}).dry_days || {};
  const limit = Object.entries(dd).find(([k]) => m.startsWith(k))?.[1] ?? 14;
  const word = days < 1 ? (sp.dried ? "dried today" : "opened today") : `${sp.dried ? "dried" : "open"} ${days} d ago`;
  return {damp: days > limit, word: days > limit ? `damp? ${word}` : word,
          tip: `${mat || "This filament"}: about ${limit} days open before it strings (a rule of thumb). Press Dried after the dryer.`};
}
// grams left from the kitchen scale: the reading minus the empty spool, which is remembered per spool name on this device
const emptyKey = n => "workshop-empty-" + String(n || "").toLowerCase();
const emptyOf = n => { try { return localStorage.getItem(emptyKey(n)) || ""; } catch (e) { return ""; } };
const scaleFields = n => `<div class="two"><div class="field"><label for="wScale">Scale reading, spool and all (g)</label><input id="wScale" type="number" inputmode="numeric" min="1" max="6000"></div>
    <div class="field"><label for="wEmpty">Empty spool (g)</label><input id="wEmpty" type="number" inputmode="numeric" min="0" max="1500" value="${esc(emptyOf(n))}" placeholder="on the label, or weigh an empty one"></div></div>`;
function scaleLeft(b, n) {   // grams of filament from the two boxes, or null with a toast saying what is missing
  const sc = +b.querySelector("#wScale").value, em = b.querySelector("#wEmpty").value;
  if (!sc) return null;
  if (em === "") { toast("Enter what the empty spool weighs (often printed on the label)", true); return undefined; }
  if (+em < 0 || +em >= sc) { toast("Check the numbers: the empty spool must weigh less than the scale reading", true); return undefined; }
  try { localStorage.setItem(emptyKey(n), String(+em)); } catch (e) {}
  return Math.round(sc - +em);
}
function weighSpool(i) {
  const sp = ((S.spools || {}).heads || {})["T" + i]; if (!sp) return;
  const b = openSheet(`Weigh the spool on T${i}`, `<p class="note">${esc(sp.spool)}: Workshop thinks about ${Math.max(0, Math.round(sp.start_g - sp.used_g))} g are left. Put the spool on the kitchen scale to set it right.</p>
    ${scaleFields(sp.spool)}<div class="actions"><button class="btn primary" id="wSave">Save</button><button class="btn" id="wCancel">Cancel</button></div>`);
  b.querySelector("#wCancel").onclick = closeSheet;
  b.querySelector("#wSave").onclick = async () => { const left = scaleLeft(b, sp.spool);
    if (left === null) return toast("Enter the scale reading", true); if (left === undefined) return;
    try { await post("/api/spools", {head: "T" + i, left}); toast(`T${i}: ${left} g left`); closeSheet(); await loadSpools(); render(); } catch (e) { toast(e.message, true); } };
}
// spools worth ordering: under the low mark, by name and colour from the records; a list to copy, nothing is bought
function renderBuy() {
  const heads = (S.spools || {}).heads || {}, low = (S.spools || {}).low_g || 200, box = $("#buyList");
  const rows = Object.entries(heads).filter(([, v]) => v.start_g - v.used_g < low).sort()
    .map(([h, v]) => ({h, name: v.spool, left: Math.max(0, Math.round(v.start_g - v.used_g))}));
  const html = rows.length ? `<span><b>Worth ordering:</b> ${rows.map(r => `${esc(r.name)} (${r.h}, about ${r.left} g left) <a href="${esc(((S.spools || {}).links || {})[r.h] || "https://www.google.co.uk/search?tbm=shop&q=" + enc(r.name + " 1kg"))}" target="_blank" rel="noopener">${((S.spools || {}).links || {})[r.h] ? "reorder" : "find it"}</a>`).join("; ")}.</span><button class="btn sm ghost" id="buyCopy">Copy list</button>` : "";
  box.hidden = !rows.length; if (box._html !== html) { box.innerHTML = html; box._html = html; }
  if (rows.length) $("#buyCopy").onclick = async () => { try { await navigator.clipboard.writeText(rows.map(r => r.name).join("\n")); toast("Copied"); } catch (e) { toast("Couldn't copy: " + rows.map(r => r.name).join(", "), true); } };
}
async function newSpool(i) {
  const tc = (S.status || {}).print_task_config || {};
  const name = [(tc.filament_vendor || [])[i], (tc.filament_type || [])[i]].filter(v => v && v !== "NONE").join(" ");
  const b = openSheet(`New spool on T${i}`, `
    <div class="field"><label for="nsName">Spool</label><input id="nsName" value="${esc(name)}"></div>
    <div class="field"><label for="nsG">Grams on it (a sealed spool says on the label)</label><input id="nsG" type="number" min="10" max="5000" value="1000"></div>
    <details class="fold"><summary><h4 style="margin:0">Part used? Weigh it instead</h4></summary>${scaleFields(name)}</details>
    <div class="actions"><button class="btn primary" id="nsSave">Start counting</button><button class="btn" id="nsCancel">Cancel</button></div>
    <p class="note">From now on the filament each print really uses comes off this spool, and you both get a push under 200 g.</p>`);
  b.querySelector("#nsCancel").onclick = closeSheet;
  b.querySelector("#nsName").oninput = e => { const w = b.querySelector("#wEmpty"), v = emptyOf(e.target.value); if (v) w.value = v; };   // the empty weight follows the spool named
  b.querySelector("#nsSave").onclick = async () => {
    const nm = b.querySelector("#nsName").value, left = scaleLeft(b, nm); if (left === undefined) return;
    try { await post("/api/spools", {head: "T" + i, spool: nm, grams: left ?? +b.querySelector("#nsG").value});
      toast("Counting the new spool"); closeSheet(); await loadSpools(); render(); } catch (e) { toast(e.message, true); } };
}
$("#slots").addEventListener("click", e => {
  const ns = e.target.closest("[data-newspool]"); if (ns) return newSpool(+ns.dataset.newspool);
  const wg = e.target.closest("[data-weigh]"); if (wg) return weighSpool(+wg.dataset.weigh);
  const dr = e.target.closest("[data-dried]");
  if (dr) return post("/api/spools", {head: "T" + dr.dataset.dried, dried: true})
    .then(async () => { toast(`T${dr.dataset.dried} marked dried today`); await loadSpools(); render(); }).catch(err => toast(err.message, true));
  const sf = e.target.closest("[data-setfil]"); if (sf) return setFilament(+sf.dataset.setfil);
  const ld = e.target.closest("[data-load]");
  if (ld) { const i = +ld.dataset.load; return confirmSheet(`Load T${i}?`, `The printer heats T${i} to about 270 °C and feeds the filament from the feeder into the head. A few minutes.`, `Load T${i}`, async () => {
    await post("/api/load", {head: `T${i}`}); toast(`Loading T${i}: a few minutes.`); }); }
  const b = e.target.closest("[data-unload]"); if (!b) return;
  const i = +b.dataset.unload, tc = S.status.print_task_config;
  confirmSheet(`Unload T${i}?`, `The printer heats T${i}, cuts the tip and winds the ${tc.filament_type[i]} ${tc.filament_sub_type[i]} back to its spool. It takes a minute or two.`, `Unload T${i}`, async () => {
    await post("/api/unload", {head: `T${i}`});
    toast(`Unloading T${i}: about a minute. The printer heats it, cuts the tip and winds it back.`);
  });
});
$("#lightBtn").onclick = async () => { const on = $("#lightBtn").getAttribute("aria-pressed") !== "true"; try { await gcode(`SET_LED LED=cavity_led WHITE=${on ? 1 : 0}`); poll(); } catch (e) { toast(e.message, true); } };

/* camera */
let camTimer = null;
function camTick() { const img = new Image(); img.onload = () => { const el = $("#camImg"); if (!el) return; el.src = img.src; $("#camStamp").textContent = "Camera · " + clock(new Date()); }; img.src = "/cam.jpg?t=" + Date.now(); }
let camLoop = function () { clearInterval(camTimer); if (document.hidden) return; camTick(); camTimer = setInterval(camTick, 2000); };
document.addEventListener("visibilitychange", () => camLoop());
$("#camFull").onclick = () => { const b = openSheet("Camera", `<img id="bigCam" style="width:100%;border-radius:12px" alt="Live camera">`); const t = setInterval(() => { const el = $("#bigCam"); if (el) el.src = "/cam.jpg?t=" + Date.now(); }, 1500); b.querySelector("img").src = "/cam.jpg?t=" + Date.now(); onSheetClose = () => clearInterval(t); };

/* ---------- confirm + bed check ---------- */
function confirmSheet(title, text, label, fn) {
  const b = openSheet(title, `<p>${esc(text)}</p><div class="actions"><button class="btn danger" id="cYes">${esc(label)}</button><button class="btn" id="cNo">Keep going</button></div>`);
  b.querySelector("#cNo").onclick = closeSheet;
  b.querySelector("#cYes").onclick = async () => { try { await fn(); closeSheet(); poll(); } catch (e) { toast(e.message, true); } };
}
function bedCheck(filename, viaQueue) {
  const b = openSheet(viaQueue ? "Start the queue" : "Print " + filename,
    `<img src="/cam.jpg?t=${Date.now()}" alt="The bed right now" style="width:100%;border-radius:12px;max-height:46vh;object-fit:cover">
     <label class="check"><input type="checkbox" id="bedOk"> <span id="bedWords">The bed is empty and the plate is on</span></label>
     <div class="actions"><button class="btn primary" id="goPrint" disabled>${viaQueue ? "Start queue" : "Start print"}</button><button class="btn" id="noPrint">Not yet</button></div>
     <p class="note" id="bedNote">Starting on top of a finished part can crash the nozzle into it.</p><p class="pnote warnnote" id="filShort" hidden></p>`);
  const ok = b.querySelector("#bedOk"), btn = b.querySelector("#goPrint"), file = viaQueue ? (S.queue[0] || {}).filename : filename;
  if (file) api("/api/filament-check?file=" + enc(file)).then(r => {   // warn, never block: the counts and the dryness limits are estimates
    const say = [r.short && r.short.length ? "A spool may run out mid-print: " + r.short.join("; ") + ". Load a fuller spool, or start anyway if you know it has more." : "",
                 r.damp && r.damp.length ? "Filament may be damp: " + r.damp.join("; ") + "." : ""].filter(Boolean);
    if (say.length) { const w = b.querySelector("#filShort"); w.textContent = say.join(" "); w.hidden = false; }
    if (r.bed_only) {   // the server read the file: it only heats the bed, so the spools may stand on the plate. A new tick for the new words
      b.querySelector("#bedWords").textContent = "Only the spools are on the bed, no printed part, and the plate is on";
      b.querySelector("#bedNote").textContent = "A drying run only heats the bed: it never moves the head or the bed.";
      ok.checked = false; btn.disabled = true; } }).catch(() => {});
  ok.onchange = () => btn.disabled = !ok.checked;
  b.querySelector("#noPrint").onclick = closeSheet;
  btn.onclick = async () => {
    btn.disabled = true;
    try {
      // a queue start names the job this sheet checked: the server refuses if the queue's first job changed since
      let r; if (viaQueue) r = await post(M("/server/job_queue/start?expect=" + enc(file || ""))); else r = await post(M("/printer/print/start?filename=" + enc(filename)));
      if (r && r.loading) return followStart(r, b);   // a head the file uses was parked at its feeder: Workshop loads it, then starts
      toast(viaQueue ? "Queue started" : "Print started"); closeSheet(); go("now"); poll();
    } catch (e) { toast(e.message, true); btn.disabled = false; }
  };
}
// A start that loads heads first answers 202 at once (8 Dec 2026): follow /api/start-status until it started or says why not.
// The words go in the sheet while it is open, and a toast at the end either way.
async function followStart(r, body) {
  const note = body.querySelector("#bedNote"), mine = () => note && note.isConnected && sheet.open;   // the sheet body is reused by the next sheet
  const say = m => { if (mine()) note.textContent = m; };
  say(r.message + ". A minute or two; you can close this."); toast(r.message);
  for (let i = 0; i < 360; i++) {
    await new Promise(ok => setTimeout(ok, 3000));
    let s; try { s = await api("/api/start-status"); } catch (e) { continue; }
    if (s.state === "started") { toast(s.message + (s.warning ? ". " + s.warning : "")); if (mine()) { closeSheet(); go("now"); } poll(); return; }
    if (s.state === "failed") { say("Not started: " + s.message); toast("Not started: " + s.message, true); poll(); return; }
    say(s.message);
  }
  toast("Still loading after 18 minutes: look at the printer", true);
}

// a drying run (Khalid, 30 Nov): Workshop puts dry-<material>-<temp>c-<hours>h on the printer, then queues it like any file
const DRY_DEFAULT = {PLA: 4, PETG: 6};
function dryHours() { const h = $("#dryHours"), m = $("#dryMat").value;
  h.innerHTML = Array.from({length: 7}, (_, i) => i + 2).map(n => `<option value="${n}"${n === DRY_DEFAULT[m] ? " selected" : ""}>${n} hours</option>`).join(""); }   // 2 to 8 h (Khalid, 30 Nov)
$("#dryMat").onchange = dryHours; dryHours();
$("#dryGo").onclick = async () => {
  const btn = $("#dryGo"); btn.disabled = true;
  try { const r = await post("/api/dry", {material: $("#dryMat").value, hours: +$("#dryHours").value}); await addToQueue(r.file); }
  catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
};

$("#idleAsk").onclick = () => focusOn("queue", "#rqWhat");
$("#idleReady").onclick = async () => { go("designs"); await loadFamShelf();   // the family shelf first; without one, Ready designs
  if (FAMSHELF && FAMSHELF.length) $("#famShelf").scrollIntoView({block: "start"});
  else { $("#dState").value = "ready"; $("#dState").dispatchEvent(new Event("change")); } };
