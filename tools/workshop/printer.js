"use strict";
/* ---------- Printer tab: controls, bed mesh, temperatures, spools ---------- */
const CTL = {heaters: ["TURN_OFF_HEATERS", "Heaters off"], home: ["G28", "Homing"], motors: ["M84", "Motors off"]};
$("#tab-printer").addEventListener("click", e => { const b = e.target.closest("[data-ctl]"); if (!b) return;
  const k = b.dataset.ctl;
  if (k === "light") return $("#lightBtn").click();
  if (k === "view") return $("#viewBed").click();
  const [cmd, word] = CTL[k];
  if (k === "home") return confirmSheet("Home the printer?", "The head moves to its corners and back. Check nothing is in its way.", "Home", async () => { await gcode(cmd); toast(word); });
  (async () => { try { await gcode(cmd); toast(word); } catch (err) { toast(err.message, true); } })();
});
const unitN = (n, unit) => `${n} ${n === 1 ? String(unit).replace(/s$/, "") : unit}`;   // "1 day", "3 prints"
function renderMaint() {
  const rows = S.maint || []; $("#maintCard").hidden = !rows.length;
  $("#maintList").innerHTML = rows.map(m => issueHtml({icon: m.due ? "waiting" : "done", title: esc(m.what),
    detail: m.due ? `Due now: ${unitN(m.since, m.unit)} since it was last done (every ${unitN(m.every, m.unit)})` : `next in ${unitN(Math.max(m.every - m.since, 0), m.unit)}`,
    meta: [m.who ? `last by ${esc(m.who)}` : ""], attrs: m.due ? ' style="color:var(--warn)"' : "",
    acts: `<button class="btn sm${m.due ? " primary" : ""}" data-maint="${esc(m.task)}">Done</button>`})).join("");
}
$("#maintList").addEventListener("click", async e => { const b = e.target.closest("[data-maint]"); if (!b) return;
  try { S.maint = await post("/api/maintenance", {task: b.dataset.maint}); toast("Marked done"); renderMaint(); render(); } catch (err) { toast(err.message, true); } });
// Claude's photo checks and print doctor this month against the family's budget (8 Dec 2026)
async function loadAiSpend() {
  try {
    const u = await api("/api/claude-usage?days=31"), el = $("#aiSpend");
    if (u.month_usd == null) return;
    const used = "$" + u.month_usd.toFixed(2), cap = u.cap_usd ? " of the $" + u.cap_usd + " budget" : "";
    el.textContent = "Claude's photo checks and print doctor this month: " + used + cap
      + (u.cap_usd && u.month_usd >= u.cap_usd ? ". The budget is used, so the checks are off until the 1st." : ".");
    el.hidden = false;
  } catch (e) {}
}
async function loadPrinter() {
  loadAiSpend();
  renderMaint();
  api("/api/health").then(h => {
    const m = h.mesh;
    if (!m.rows.length) $("#meshBox").textContent = "No mesh yet: the printer probes the bed at the start of each print.";
    else {
      // colour by distance from this bed's own average on a fixed scale: an all-positive but flat mesh (0.1 mm spread) read as
      // a wall of alarming red when red meant "above zero" scaled to the largest value
      const all = m.rows.flat(), mean = all.reduce((a, b) => a + b, 0) / all.length, span = Math.max(0.2, (m.max - m.min) / 2);
      const cell = v => { const t = Math.max(-1, Math.min(1, (v - mean) / span)), c = t >= 0 ? `rgba(235,93,93,${(0.12 + 0.8 * t).toFixed(2)})` : `rgba(94,158,240,${(0.12 + 0.8 * -t).toFixed(2)})`;
        return `<i style="background:${c}" title="${v.toFixed(3)} mm">${(v >= 0 ? "+" : "") + v.toFixed(2)}</i>`; };
      $("#meshBox").innerHTML = `<div class="mesh" style="grid-template-columns:repeat(${m.rows[0].length},1fr)">${m.rows.slice().reverse().map(r => r.map(cell).join("")).join("")}</div>
        <div class="note">Spread <b>${m.range} mm</b> (lowest ${m.min}, highest ${m.max}): ${esc(m.verdict)}. Back of the bed at the top; red sits higher than the bed's average, blue lower, and pale means within a few hundredths of a millimetre.
        The U1 probes only the area it is about to print, so a small part shows a small mesh.</div>`;
    }
    const COL = {heater_bed: "var(--warn)", extruder: "var(--text)", extruder1: "var(--faint)", extruder2: "var(--bad)", extruder3: "var(--info)", "temperature_sensor cavity": "var(--ok)"};   // tokens.css, so both themes read
    const NAME = {heater_bed: "Bed", extruder: "T0", extruder1: "T1", extruder2: "T2", extruder3: "T3", "temperature_sensor cavity": "Chamber"};
    const series = Object.entries(h.temps).filter(([, v]) => (v.temperatures || []).length);
    const top = Math.max(60, ...series.flatMap(([, v]) => v.temperatures)) * 1.05, W = 600, H = 150;
    const line = vals => vals.map((v, i) => `${(i / Math.max(vals.length - 1, 1) * W).toFixed(1)},${(H - v / top * H).toFixed(1)}`).join(" ");
    $("#tempBox").innerHTML = `<svg class="tchart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Temperatures over the last 20 minutes">
        ${[50, 100, 150, 200, 250].filter(g => g < top).map(g => `<line x1="0" x2="${W}" y1="${H - g / top * H}" y2="${H - g / top * H}" style="stroke:var(--line)"/>`).join("")}
        ${series.map(([k, v]) => `<polyline fill="none" style="stroke:${COL[k] || "var(--dim)"}" stroke-width="1.6" vector-effect="non-scaling-stroke" points="${line(v.temperatures)}"/>`).join("")}</svg>
      <div class="tlegend">${series.map(([k, v]) => `<span><i style="display:inline-block;width:9px;height:9px;border-radius:2px;background:${COL[k] || "var(--dim)"};margin-right:5px"></i>${NAME[k] || esc(k)} <b>${Math.round(v.temperatures.at(-1))}°</b>${v.targets && v.targets.at(-1) ? ` / ${Math.round(v.targets.at(-1))}°` : ""}</span>`).join("")}</div>`;
  }).catch(e => { $("#meshBox").textContent = $("#tempBox").textContent = "Could not read the printer: " + e.message; });
  api("/api/spoolman").then(r => {
    $("#spoolCard").hidden = !r.spools.length && !!r.note; if ($("#spoolCard").hidden) return;   // no Spoolman here: a setup note meant nothing to the family
    $("#spoolBox").innerHTML = r.spools.length ? `<div class="list">${r.spools.map(x => issueHtml({icon: x.low ? "error" : "queued", id: x.head || "#" + x.id,
        title: `<i style="display:inline-block;width:12px;height:12px;border-radius:50%;background:${esc(x.colour)};margin-right:6px;vertical-align:-1px"></i>${esc(x.name)}`,
        meta: [x.left_g != null ? `${x.left_g} g left` : "", `${x.used_g} g used`, x.low ? "reorder" : ""]})).join("")}</div>`
      : `<p class="note" style="margin:0">${esc(r.note || "No spools in Spoolman yet.")} The heads in Now still show Workshop's own count.</p>`;
  }).catch(e => { $("#spoolBox").textContent = "Spoolman did not answer: " + e.message; });
}
async function loadGallery() {   // one photo per finished part, taken when the bed lifts to the camera
  let g; try { g = await api("/api/gallery"); } catch (e) { return; }
  $("#galCard").hidden = !g.length; if (!g.length) return;
  $("#galBox").innerHTML = g.map(x => `<div class="fcard"><div class="img" style="background-image:url('/gallery-photo/${enc(x.photo)}');background-size:cover"></div><div class="body">
      <div class="t" title="${esc(x.file || "")}">${esc((x.file || "").replace(/\.gcode$/i, ""))}</div>
      <div class="s">${day(x.t)}${x.for ? " · for " + esc(x.for) : ""}</div>
      <div class="acts"><button class="btn sm" data-galfor="${esc(x.photo)}" data-cur="${esc(x.for || "")}">${x.for ? "Change who" : "Who's it for?"}</button></div></div></div>`).join("");
}
$("#galBox").addEventListener("click", async e => { const b = e.target.closest("[data-galfor]"); if (!b) return;
  const who = prompt("Who was this part for?", b.dataset.cur); if (who === null) return;
  try { await post("/api/gallery", {photo: b.dataset.galfor, for: who.trim()}); loadGallery(); } catch (err) { toast(err.message, true); } });
async function loadTimelapses() {
  let t; try { t = await api("/api/timelapses"); } catch (e) { return; }
  $("#tlCard").hidden = !t.length; if (!t.length) return;
  const url = f => M("/server/files/timelapse/" + f.split("/").map(enc).join("/"));
  $("#tlBox").innerHTML = `<div class="list">${t.map((v, i) => issue({icon: "done", id: "T-" + (t.length - i), title: esc(v.print),
      meta: [day(v.t), (v.size / 1048576).toFixed(0) + " MB", v.cover ? `<i class="mini" style="background-image:url('${url(v.cover)}')"></i>` : ""],
      acts: `<a class="btn sm" href="${url(v.file)}" download>Download</a>`,
      panel: `<video controls preload="metadata" playsinline style="width:100%;border-radius:8px;background:#000;margin-bottom:12px" ${v.cover ? `poster="${url(v.cover)}"` : ""} src="${url(v.file)}"></video>` +
        pkv([["Print", esc(v.print)], ["Made", day(v.t)], ["Size", (v.size / 1048576).toFixed(1) + " MB"], ["File", esc(v.file)]])})).join("")}</div>
    <p class="note" style="margin:8px 0 0">Made by the printer itself (1080p) for each print. Workshop's layer photos are on Now.</p>`;
}
async function loadWeek() {
  let w; try { w = await api("/api/week"); } catch (e) { return; }
  $("#weekCard").hidden = false;
  $("#weekBox").innerHTML = w.lines.length ? w.lines.map(l => `<div>${esc(l)}</div>`).join("") + `<p class="note" style="margin:8px 0 0">What the Sunday recap would say if it went out now.</p>`
    : `<p class="note" style="margin:0">No prints or drying in the last 7 days. An empty week sends no recap.</p>`;
}
async function loadCosts() {
  let c; try { c = await api("/api/costs"); } catch (e) { return; }
  const months = Object.entries(c.months).sort().reverse(), people = Object.entries(c.people).sort((a, b) => b[1].grams - a[1].grams);
  if (!months.length) return;
  $("#costCard").hidden = false;
  const table = (head, rows) => `<table class="ctable"><tr><th>${head}</th><th>Prints</th><th>Filament</th><th>Cost</th></tr>${rows.map(([k, v, who]) => `<tr><td>${esc(k)}${who ? `<br><small class="note">${esc(who)}</small>` : ""}</td><td>${v.prints}</td><td>${v.grams} g</td><td>£${v.cost.toFixed(2)}</td></tr>`).join("")}</table>`;
  $("#costBox").innerHTML = `<div class="two"><div>${table("Month", months.map(([k, v]) => [new Date(k + "-01").toLocaleDateString("en-GB", {month: "long", year: "numeric"}), v, Object.entries((c.month_people || {})[k] || {}).sort((a, b) => b[1].prints - a[1].prints).map(([w, x]) => `${w} ${x.prints}`).concat(Object.entries((c.dried || {})[k] || {}).map(([m, x]) => `dried ${m} ${+x.hours.toFixed(1)} h`)).join(" · ")]))}</div><div>${table("Who started it", people)}</div></div>
    <p class="note" style="margin:10px 0 0">From the printer's own measure of filament used. Cost needs a price in the filament register; "Not via Workshop" means it was started at the printer's screen or in Fluidd, so no name was logged. Drying runs are not prints: their hours show under the month as "dried".</p>`;
}
async function loadPlan() {
  let p; try { p = await api("/api/plan"); } catch (e) { return; }
  S.plan = p.jobs;   // the queue list may render after this arrives: it reads the times from here too
  const t = s => s ? new Date(s).toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"}) : "";
  const hh = n => String(n).padStart(2, "0") + ":00";
  const total = p.jobs.reduce((a, j) => a + (j.seconds || 0), 0), quiet = p.jobs.filter(j => j.quiet_start);
  $("#planNote").innerHTML = p.jobs.length ? `All ${p.jobs.length} done about <b>${t(p.jobs.at(-1).end)}</b> (${hm(total)} of printing${p.busy_until ? ", after the current print ends about " + t(p.busy_until) : ""}).`
      + (S.bed && S.bed.state === "part waiting" && !p.busy_until ? ` <span style="color:var(--warn)">These times count from now, but the part on the bed has to come off first.</span>` : "")
      + (quiet.length ? ` <span style="color:var(--warn)">${quiet.map(j => esc(j.file)).join(", ")} would start in the quiet hours (${hh(p.quiet[0])} to ${hh(p.quiet[1])}): no new print starts then; a running one may finish.</span>` : "")
    : (p.busy_until ? `The printer is busy until about ${t(p.busy_until)}.` : "");
  p.jobs.forEach((j, i) => { const row = document.querySelector(`#qList .issue[data-pid="Q-${i + 1}"] .meta`); if (!row) return; const had = row.querySelector(".ptime");   // two loads in flight wrote it twice
    if (had) had.textContent = `${t(j.start)} to ${t(j.end)}`; else row.insertAdjacentHTML("afterbegin", `<span class="ptime">${t(j.start)} to ${t(j.end)}</span>`); });
}

/* ---------- camera: live video (WebRTC from the printer) or stills; video can come up white in some browsers and panes ---------- */
const camPref = () => { try { return localStorage.getItem("workshop-cam") || "video"; } catch (e) { return "video"; } };
function camSet(mode) {
  try { localStorage.setItem("workshop-cam", mode); } catch (e) {}
  const box = $("#camImg") || $("#camVideo"), live = S.info.live_camera;
  if (mode === "video") {
    clearInterval(camTimer); camLoop = () => {};
    const f = document.createElement("iframe"); f.id = "camVideo"; f.src = live; f.title = "Live camera"; f.allow = "autoplay; fullscreen"; f.style.cssText = "width:100%;height:100%;border:0;display:block";
    box.replaceWith(f); $("#camStamp").textContent = "Live video"; $("#camMode").textContent = "Stills";
    // The printer serves very few live viewers. When it is full its page says "max clients reached" (behind Caddy it is
    // same-origin, so readable): fall back to stills for this viewer instead of a red error loop (22 Nov).
    let looks = 0; const busy = setInterval(() => {
      let t = "", v = null; try { t = f.contentDocument?.body?.innerText || ""; v = f.contentDocument?.querySelector("video"); } catch (e) { clearInterval(busy); return; }
      if (v && v.readyState >= 2) { clearInterval(busy); return; }   // playing: leave it
      if (/max clients|retrying in|SessionDescription/i.test(t)) { clearInterval(busy); camSet("stills"); try { localStorage.setItem("workshop-cam", "video"); } catch (e) {}
        toast("Live video is busy (the printer allows only a few viewers at once), so this shows a photo every 2 seconds."); }
      if (++looks > 10 || !document.contains(f)) clearInterval(busy);
    }, 1500);
    $("#camFull").onclick = () => window.open(live, "_blank");
  } else {
    const img = document.createElement("img"); img.id = "camImg"; img.alt = "Live camera inside the printer";
    box.replaceWith(img); $("#camMode").textContent = "Video"; $("#camFull").onclick = stillsFull;
    camLoop = function () { clearInterval(camTimer); if (document.hidden) return; camTick(); camTimer = setInterval(camTick, 2000); }; camLoop();
  }
}
const stillsFull = $("#camFull").onclick;
$("#viewBed").onclick = () => { const st = S.status?.print_stats?.state; if (st === "printing" || st === "paused") return toast("A print is running: the bed is already in view.", true);
  confirmSheet("Bring the bed into view?", "The printer homes if its motors are off (the bed goes down first, away from the head), then raises the bed so the head stays 20 mm above the last print's height. If something taller is on the plate, take it off first.", "Raise the bed", async () => {
    const v = await post("/api/view-bed", {}); toast(`Bed at Z ${v.z} mm` + (v.homed ? " (homed first)" : "")); camTick(); }); };
$("#lowerBed").onclick = () => { const st = S.status?.print_stats?.state; if (st === "printing" || st === "paused") return toast("A print is running: the bed stays where the print needs it.", true);
  confirmSheet("Lower the bed?", "The bed goes down to Z 200 without homing, from where Workshop last knew it was. The head does not move. If nobody knows where the bed is, home instead (the bed goes down first).", "Lower the bed", async () => {
    const v = await post("/api/lower-bed", {}); toast(v.moved ? `Bed at Z ${v.z} mm` : `Bed already at Z ${v.z} mm or lower`); camTick(); }); };
// Bed height (Khalid, 8 Dec 2026): up and down freely, no homing. Workshop keeps the bed 20 mm over the last print
// unless the bed was cleared, never past Z 250, Z only, idle only (move_bed in workshop.py).
$("#bedZ").onclick = async () => {
  const st = S.status?.print_stats?.state;
  if (st === "printing" || st === "paused") return toast("A print is running: the bed stays where the print needs it.", true);
  let h; try { h = await api("/api/bed-z"); } catch (e) { return toast(e.message, true); }
  const steps = [[-10, "Up 10"], [-1, "Up 1"], [1, "Down 1"], [10, "Down 10"], [50, "Down 50"]];
  const b = openSheet("Bed height", `<div class="bedz">
      <div class="bedz-now"><span class="lbl">Bed at</span><b id="bzNow"></b><span class="note" id="bzSrc"></span></div>
      <div class="actions bedz-steps">${steps.map(([d, w]) => `<button class="btn" data-by="${d}">${w}</button>`).join("")}</div>
      <div class="bedz-go"><input id="bzTo" type="number" inputmode="decimal" step="0.5" aria-label="Go to Z, in mm" placeholder="Z in mm"><button class="btn primary" id="bzGo">Go</button></div>
      <div class="actions" id="bzHomeRow" hidden><button class="btn primary" id="bzHome">Home the printer</button></div>
      <p class="note" id="bzRange"></p>
      <p class="note">Up brings the bed towards the head. Nothing homes and the head does not move. Workshop keeps the bed 20 mm above the last print until someone taps "I took it off", and 10 mm after.</p></div>`);
  const draw = v => {
    $("#bzNow").textContent = v.z == null ? "unknown" : `Z ${(+v.z).toFixed(1)} mm`;
    $("#bzSrc").textContent = v.source === "remembered" ? "from where Workshop last moved it" : v.source === "homed" ? "measured"
      : "Nobody knows since the last print: home once (the bed goes down first, away from the head)";
    $("#bzRange").textContent = `It can go from Z ${v.min} (closest to the head) to Z ${v.max}.`
      + (v.part_unknown ? " Something may be on the plate and its height is unknown, so it only goes down until someone taps \"I took it off\"." : "");
    b.querySelectorAll("button:not(#bzHome)").forEach(x => x.disabled = v.z == null);
    $("#bzHomeRow").hidden = v.z != null;
  };
  draw(h);
  let busy = false;
  const go = async body => {
    if (busy) return; busy = true; b.querySelectorAll("button").forEach(x => x.disabled = true);
    try { const v = await post("/api/bed-z", body); draw({...h, ...v}); h = {...h, ...v}; camTick();
      if (!v.moved) toast("Already at the limit: nothing moved"); }
    catch (e) { toast(e.message, true); draw(h); }
    busy = false;
  };
  b.querySelectorAll("[data-by]").forEach(x => x.onclick = () => go({by_mm: +x.dataset.by}));
  b.querySelector("#bzHome").onclick = () => confirmSheet("Home the printer?",
    "The bed goes down first, away from the head, then the head moves to its corner. Take anything tall off the plate first. After that the bed height is known and the buttons work.",
    "Home", async () => { await gcode("G28"); toast("Homed: the bed height is known"); $("#bedZ").click(); });
  b.querySelector("#bzTo").onkeydown = e => { if (e.key === "Enter") b.querySelector("#bzGo").click(); };
  b.querySelector("#bzGo").onclick = () => { const z = parseFloat(b.querySelector("#bzTo").value); if (!isFinite(z)) return toast("Type a height in mm", true); go({z_mm: z}); };
};
$("#camMode").onclick = () => camSet(camPref() === "video" ? "stills" : "video");
// The printer's camera serves only a few live viewers ("max clients reached"), and every open tab held one even when
// nobody was looking (22 Nov: a phone could not get live video). Hidden page: close the stream; back: reconnect.
document.addEventListener("visibilitychange", () => {
  if (camPref() !== "video" || !(S.info || {}).live_camera) return;
  const f = $("#camVideo");
  if (document.hidden) { if (f) f.src = "about:blank"; }
  else if (f) f.src = S.info.live_camera;
});

/* ---------- last print: real time against the estimate, grams, cost, timelapse ---------- */
async function loadLast() {
  let h, t = [];
  try { h = await api(M("/server/history/list?limit=3&order=desc")); } catch (e) { return; }
  try { t = await api("/api/timelapses"); } catch (e) {}
  let looks = []; try { looks = (await api("/api/photo-checks")).checks.filter(x => x.final && x.quality); } catch (e) {}
  const j = (h.result || h).jobs.find(x => x.status !== "in_progress");
  const st = S.status?.print_stats?.state;
  $("#lastCard").hidden = !j || st === "printing" || st === "paused"; if (!j) return;
  const m = j.metadata || {}, stem = j.filename.replace(/\.gcode$/, "");
  const grams = m.filament_weight_total && m.filament_total ? m.filament_weight_total * Math.min(1, j.filament_used / m.filament_total) : null;
  const est = m.estimated_time, took = j.print_duration;
  const vs = est && took && j.status === "completed" ? ` (${took > est ? Math.round(100 * (took - est) / est) + "% slower" : Math.round(100 * (est - took) / est) + "% faster"} than the slicer said)` : "";
  const tl = t.find(v => v.print === stem), url = f => M("/server/files/timelapse/" + f.split("/").map(enc).join("/"));
  const WORD = {completed: "Finished", cancelled: "Cancelled", error: "Failed", klippy_shutdown: "Printer stopped", interrupted: "Interrupted"};
  $("#lastBox").innerHTML = (tl ? `<video controls preload="metadata" playsinline style="width:100%;border-radius:8px;background:#000;margin-bottom:12px" ${tl.cover ? `poster="${url(tl.cover)}"` : ""} src="${url(tl.file)}"></video>` : "")
    + pkv([["Print", esc(stem)], ["Result", (WORD[j.status] || esc(j.status)) + (j.end_time ? " " + day(j.end_time) : "")],
      ["Printing time", took ? hm(took) + vs : ""], ["Start to finish", j.total_duration ? hm(j.total_duration) : ""],
      ["Claude's look", (lk => lk ? `${lk.quality}${lk.flaws.length ? " (" + lk.flaws.join(", ").replace(/_/g, " ") + ")" : ""}: ${esc(lk.reason)} ${esc(lk.advice)}` : "")(looks.find(x => x.file === j.filename))],
      ["Cost", cost(grams, m.filament_type)], ["Filament", grams ? Math.round(grams) + " g" : ""]]);
}

/* ---------- alerts on this computer: a chime, and a pop-up where the browser allows it (https or localhost only) ---------- */
const alertsOn = () => { try { return localStorage.getItem("workshop-alerts") === "1"; } catch (e) { return false; } };
const showAlertBtn = () => { $("#alertBtn").textContent = alertsOn() ? "Alerts on" : "Alerts off"; $("#alertBtn").setAttribute("aria-pressed", alertsOn()); };
let audio = null;
function chime() {
  try { audio = audio || new AudioContext(); const t = audio.currentTime;
    [660, 880].forEach((f, i) => { const o = audio.createOscillator(), g = audio.createGain(); o.frequency.value = f; o.connect(g); g.connect(audio.destination);
      g.gain.setValueAtTime(0.0001, t + i * 0.18); g.gain.exponentialRampToValueAtTime(0.2, t + i * 0.18 + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + i * 0.18 + 0.3);
      o.start(t + i * 0.18); o.stop(t + i * 0.18 + 0.32); }); } catch (e) {}
}
$("#alertBtn").onclick = async () => {
  const on = !alertsOn(); try { localStorage.setItem("workshop-alerts", on ? "1" : "0"); } catch (e) {}
  if (on) { chime(); if (window.Notification && isSecureContext && Notification.permission === "default") await Notification.requestPermission(); }
  showAlertBtn(); toast(on ? "Alerts on: a chime here when a print finishes or pauses" + (window.Notification && isSecureContext ? "." : ". Pop-ups need the https address; the phone push still covers you.") : "Alerts off on this computer.");
};
showAlertBtn();
function stateChanged(from, to, file) {
  if (["complete", "cancelled", "error", "standby"].includes(to)) loadLast();
  if (to === "printing" || to === "paused") $("#lastCard").hidden = true;
  const said = {paused: "paused", complete: "finished", error: "stopped with an error", cancelled: "was cancelled"}[to];
  if (!said || !alertsOn()) return;
  chime();
  const text = `${(file || "The print").replace(/\.gcode$/, "")} ${said}`;
  if (window.Notification && isSecureContext && Notification.permission === "granted") new Notification("Workshop", {body: text, tag: "workshop"});
  toast(text);
}

/* ---------- full control: jog, heat, fans, calibrate, console, live charts, watch ---------- */
let jogStep = 10;
$(".jog .steps").innerHTML = [1, 10, 50].map(n => `<button class="btn sm" data-step="${n}" aria-pressed="${n === jogStep}">${n} mm</button>`).join("");
const ctl = async (body, ok) => { try { const r = await post("/api/control", body); toast(ok || r.done); poll(); return r; } catch (e) { toast(e.message, true); } };
$(".jog").addEventListener("click", e => {
  const st = e.target.closest("[data-step]");
  if (st) { jogStep = +st.dataset.step; $(".jog .steps").querySelectorAll("[data-step]").forEach(b => b.setAttribute("aria-pressed", +b.dataset.step === jogStep)); return; }
  const b = e.target.closest("[data-jog]"); if (!b) return;
  if (b.dataset.jog === "home") return confirmSheet("Home the printer?", "The head moves to its corner and the bed goes down first, away from the head.", "Home", () => gcode("G28"));
  const [ax, dir] = b.dataset.jog.split(",");
  ctl({action: "move", relative: true, [ax]: jogStep * +dir});
});
$("#hSet").onclick = () => ctl({action: "heat", heater: $("#hHeater").value, celsius: +$("#hTemp").value});
$("#hOff").onclick = () => ctl({action: "heat", heater: $("#hHeater").value, celsius: 0});
document.querySelectorAll("[data-preset]").forEach(b => b.onclick = () => {   // it only filled the box, and PETG 245 after Bed 80 left Bed chosen
  const h = $("#hHeater"); if (b.dataset.bed) h.value = "bed"; else if (h.value === "bed") h.value = "T0";
  $("#hTemp").value = b.dataset.preset; $("#hSet").focus(); toast(`${b.dataset.preset} °C for ${h.value === "bed" ? "the bed" : h.value}: press Set to heat`); });
function headColourName(hex) {   // a plain colour name for a head, from its loaded colour (pink and brown too: for labels; spool checks use colourWord in now.js)
  const n = parseInt(hex, 16); if (isNaN(n)) return "";
  const r = (n >> 16 & 255) / 255, g = (n >> 8 & 255) / 255, b = (n & 255) / 255, mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
  if (d < 0.12) return l > 0.8 ? "white" : l < 0.2 ? "black" : "grey";
  const h = (mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60;
  return h < 15 || h >= 340 ? (l > 0.7 ? "pink" : "red") : h < 40 ? (l < 0.35 ? "brown" : "orange") : h < 70 ? "yellow" : h < 170 ? "green" : h < 255 ? "blue" : h < 290 ? "purple" : "pink";
}
function heaterNames(tc) {   // "T1 PETG black" instead of a bare T1
  const sel = $("#hHeater"); if (document.activeElement === sel) return;
  [0, 1, 2, 3].forEach(i => { const o = sel.options[i], hex = ((tc.filament_color_rgba || [])[i] || "").slice(0, 6);
    const t = [(tc.filament_type || [])[i], (tc.filament_sub_type || [])[i]].filter(v => v && v !== "NONE").join(" ");
    const txt = `T${i}${t ? " " + t : ""}${hex ? " " + headColourName(hex) : ""}`; if (o.textContent !== txt) o.textContent = txt; o.value = "T" + i; });
}
const FAN_NAMES = {part: "Part", cavity: "Cavity", exhaust: "Exhaust", circulation: "Circulation"};
$("#fanRow").innerHTML = Object.entries(FAN_NAMES).map(([k, n]) => `<div class="fanline"><span>${n}</span><span class="seg" role="group" aria-label="${n} fan">` + [0, 50, 100].map(p => `<button class="btn sm" data-fan="${k}" data-pct="${p}" aria-label="${n} fan ${p}%">${p}%</button>`).join("") + `</span></div>`).join("");
$("#fanRow").addEventListener("click", e => { const b = e.target.closest("[data-fan]"); if (b) ctl({action: "fan", fan: b.dataset.fan, percent: +b.dataset.pct}); });
const CAL = {shaper: ["Input shaping", "The head shakes in X and Y for a few minutes to measure vibration."], offsets: ["Head offsets", "Each head touches the calibration point so the four line up."],
             mesh: ["Bed mesh", "The probe touches the whole bed."], screws: ["Bed tilt", "Probes the screw corners and says how far to turn each."]};
$("#calBtns").innerHTML = Object.entries(CAL).map(([k, [n]]) => `<button class="btn" data-cal="${k}">${n}</button>`).join("");
$("#calBtns").addEventListener("click", e => { const b = e.target.closest("[data-cal]"); if (!b) return; const [n, what] = CAL[b.dataset.cal];
  confirmSheet(n + "?", what + " Take everything off the plate first. It runs to the end; watch the console.", "Start " + n.toLowerCase(), () => { $("#conCard").open = true; loadConsole(); return ctl({action: "calibrate", which: b.dataset.cal, nothing_in_the_way: true}, n + " finished: see the console"); }); });
$("#wCam").onclick = () => (S.info || {}).live_camera ? window.open(S.info.live_camera, "_blank") : $("#camFull").click();
$("#wScreen").onclick = () => (S.info || {}).printer_screen ? $("#screenBtn").click() : toast("The printer's screen isn't available", true);
$("#wLapse").onclick = () => { go("history"); setTimeout(() => { $("#tlCard").open = true; $("#tlCard").scrollIntoView({behavior: "smooth"}); }, 200); };
// console: the printer's own messages, newest last; one command at a time through the guard
let conSeen = 0;
const JOG_ONLY = /^(\s*(G9[01]|G[01]( [XYZEF]-?[\d.]+)+|M400)\s*(\n|$))+$/;   // the Move pad's G90/G1 pairs filled the console (29 Nov)
$("#conCard").addEventListener("toggle", () => { if ($("#conCard").open) { conSeen = 0; loadConsole(); } });
async function loadConsole() {
  let r; try { r = await api(M("/server/gcode_store?count=80")); } catch (e) { return; }
  const rows = (r.gcode_store || r.result?.gcode_store || []).filter(g => !/^B:|^T\d|^ok$/.test(g.message) && !(g.type === "command" && JOG_ONLY.test(g.message)));
  const el = $("#conLog"), atEnd = el.scrollTop + el.clientHeight >= el.scrollHeight - 20;
  el.textContent = rows.map(g => (g.type === "command" ? "> " : "") + g.message).join("\n") || "Nothing yet.";
  if (atEnd || !conSeen) el.scrollTop = el.scrollHeight; conSeen = 1;
}
$("#conForm").onsubmit = async e => { e.preventDefault(); const c = $("#conIn").value.trim(); if (!c) return;
  try { await post("/api/control", {action: "gcode", command: c}); $("#conIn").value = ""; loadConsole(); } catch (err) { toast(err.message, true); } };
// live charts: readings sampled with each poll while the page is open (the firmware's exporter has no printer data)
const LIVE = {}, LIVE_MAX = 240;
const LIVE_KEYS = [["Chamber °C", s => s["temperature_sensor cavity"]?.temperature], ["Bed °C", s => s.heater_bed?.temperature],
  ["Part fan %", s => (s.fan?.speed ?? 0) * 100], ["Cavity fan %", s => (s["fan_generic cavity_fan"]?.speed ?? 0) * 100],
  ["Exhaust fan %", s => (s["fan_generic exhaust_fan"]?.speed ?? 0) * 100], ["Current A", s => s["adc_current_sensor I_AD"]?.current]];
function sampleLive(s) {
  for (const [k, f] of LIVE_KEYS) { const v = f(s); if (v == null || isNaN(v)) continue; (LIVE[k] = LIVE[k] || []).push(+v); if (LIVE[k].length > LIVE_MAX) LIVE[k].shift(); }
  if (tab !== "printer") return;
  const rows = Object.entries(LIVE).filter(([, a]) => a.length > 1);
  if (!rows.length) return;   // each line spans the full width over what it has (the note says how many minutes): a fixed 10-min axis left a 20 px stub on a phone
  $("#liveBox").innerHTML = rows.map(([k, a]) => { const lo = Math.min(...a), hi = Math.max(...a), span = hi - lo || 1;
    const pts = a.map((v, i) => `${(i / (a.length - 1) * 300).toFixed(1)},${(26 - (v - lo) / span * 24).toFixed(1)}`).join(" ");
    return `<div class="spark"><span>${k}</span><svg viewBox="0 0 300 28" preserveAspectRatio="none" aria-hidden="true"><polyline fill="none" stroke="var(--accent)" stroke-width="1.5" vector-effect="non-scaling-stroke" points="${pts}"/></svg><b>${a.at(-1).toFixed(k.includes("°") ? 0 : 1)}</b></div>`; }).join("")
    + (mins => `<p class="note" style="margin:6px 0 0">${mins ? `The last ${mins} min` : "Since you opened this page"}; the lines fill while it stays open.</p>`)(Math.round(Math.min(...rows.map(([, a]) => a.length)) * 2.5 / 60));
}
setInterval(() => { if (!document.hidden && tab === "printer" && $("#conCard").open) loadConsole(); }, 3000);
