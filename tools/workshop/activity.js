"use strict";
/* ---------- who, head states, banner, alerts, activity ---------- */
function who() { try { return localStorage.getItem("workshop-user") || ""; } catch (e) { return ""; } }
let PEOPLE = null;   // first names from Workshop's --people, one tap each (the names stay out of the page's code)
const people = async () => PEOPLE || (PEOPLE = await api("/api/boot").then(b => b.people || []).catch(() => []));
const nameButtons = (list, attr) => list.map(n => `<button class="btn" ${attr}="${esc(n)}">${esc(n)}</button>`).join("");
function setWhoBtn() { const n = who(); $("#whoBtn").textContent = n ? "You: " + n : "Who are you?"; $("#whoBtn").classList.toggle("ask", !n); }
async function askWho(force) {
  setWhoBtn();
  if (who() && !force) return;
  const list = await people();
  const b = openSheet("Who's using Workshop?", `<p class="note" style="margin-top:0">Tap your name, so the family can see who asked for or started a print. It is saved on this phone or computer only.</p>
    ${list.length ? `<div class="actions names">${nameButtons(list, "data-w")}</div>` : ""}
    <div class="field" style="margin-top:12px"><label for="wOther">${list.length ? "Not on the list? Type your first name" : "Your first name"}</label><input id="wOther" maxlength="24" autocomplete="given-name"></div>
    <div class="actions"><button class="btn primary" id="wSave">Save</button></div>`);
  const save = n => { n = (n || "").trim().slice(0, 24); if (!n) return; try { localStorage.setItem("workshop-user", n); } catch (e) {} setWhoBtn(); closeSheet(); welcome(); };
  b.querySelectorAll("[data-w]").forEach(x => x.onclick = () => save(x.dataset.w));
  b.querySelector("#wSave").onclick = () => save(b.querySelector("#wOther").value);
  b.querySelector("#wOther").onkeydown = e => { if (e.key === "Enter") save(e.target.value); };
}
$("#whoBtn").onclick = () => askWho(true);
// a first visit on a device: what each tab is for and the one rule that matters, once; "New here?" in the sidebar shows it again
function welcome(force) {
  try { if (!force && localStorage.getItem("workshop-welcomed")) return; localStorage.setItem("workshop-welcomed", "1"); } catch (e) { if (!force) return; }
  const b = openSheet("Welcome to Workshop", `<p style="margin:0 0 12px">Workshop runs the 3D printer at home from any phone or laptop.</p>
    <p style="margin:0 0 6px"><b>To get something made</b></p>
    <ol class="steps"><li>Press <b>Ask for a print</b> on Now and say what you want, for example a hook, a name tag or a replacement clip.</li>
      <li>Whoever is home checks the bed and starts it. Phones with alerts on hear when it is ready.</li>
      <li>When it is done, let it cool for a few minutes, flex the plate, take it off and press <b>I took it off</b>.</li></ol>
    <p class="note" style="margin:12px 0 8px">Each tab does one job:</p>
    ${pkv([["Now", "what is printing, the camera, and the four heads with their filament"], ["Queue", "prints waiting their turn, and Requests: ask for something with your name on it"],
      ["Files", "everything already sliced on the printer; Print or Queue from here"], ["Designs", "the family's designs with real print times and grams; Ready ones can go straight on"],
      ["Printer", "maintenance, fans, the light and the bed mesh"], ["History", "every print, how it went, who started it"]])}
    <p class="note" style="margin:14px 0 6px"><b>The one rule:</b> a print starts only when someone says the bed is empty and the camera agrees. When a print finishes, let it cool, flex the plate, take the part off and press <b>I took it off</b> so the next person knows.</p>
    <p class="note" style="margin:0 0 12px">Workshop never moves the printer on its own. Moving, heating and homing are for whoever is standing at it.</p>
    <div class="actions"><button class="btn primary" id="wcOk">Got it</button></div>`);
  b.querySelector("#wcOk").onclick = closeSheet;
}
// v2 (30 Nov): the card comes back once on every device; the phone that hid it had never subscribed. Subscribe or Hide ends it.
const pushSeen = () => { try { localStorage.setItem("workshop-push-done-v2", "1"); } catch (e) {} $("#pushCard").hidden = true; };
$("#pushHide").onclick = pushSeen; $("#pushLink").addEventListener("click", () => setTimeout(pushSeen, 500));
const FEED = {load_finish: ["in", "In the head"], preload_finish: ["parked", "Parked at feeder"], unload_finish: ["empty", "Empty"],
  load_flushing: ["parked", "Loading..."], unload_fail: ["parked", "Unload failed"], load_fail: ["parked", "Load failed"]};
const FEED_TIP = {load_flushing: "The printer is loading this head now and pushing out the old colour. Wait for it to say In the head.",
  parked: "The filament sits at the feeder but not in the head, so a print that needs this head stops. Press Load (when nothing is printing), or load it from the printer's screen. If it says failed, cut the end clean at an angle and try again.",
  empty: "No filament in this head. Put a spool on the back, feed the end in until the feeder grabs it, then press New spool here with its weight."};
function feedState(i) {
  const s = S.status || {}, ch = (s["filament_feed left"] || {})["extruder" + i] || (s["filament_feed right"] || {})["extruder" + i];
  if (!ch) return null;
  const [cls, word] = FEED[ch.channel_state] || (ch.filament_detected ? ["parked", String(ch.channel_state || "unknown").replace(/_/g, " ")] : ["empty", "Empty"]);
  return {cls, word, raw: ch.channel_state};
}
let ALERTS = [];
function renderBanner() {
  const s = S.status, ps = s.print_stats, b = $("#banner"), tc = s.print_task_config || {};
  const fresh = ALERTS.filter(a => Date.now() / 1000 - a.t < 1800);
  let cls = "", text = "", sub = "", showMaint = false;
  if (s.webhooks.state !== "ready") { cls = "bad"; text = "The printer isn't ready"; sub = s.webhooks.state_message || ""; }
  else if (ps.state === "printing") {
    // a normal print needs no banner: the header line says what is printing and when it ends
    if (s.heater_bed.target === 0 && (ps.info || {}).current_layer > 0) { cls = "bad"; text = "Printing with the bed heater off"; sub = "Pause it and restart: the first layers won't stick."; }
  } else if (ps.state === "paused") { cls = "warn"; text = `Paused: ${ps.filename}`; sub = (ps.exception || {}).id === 532 ? "The printer's camera thinks something went wrong. Look at the camera, then Continue below if the part is fine, or cancel."
    : fresh[0] ? fresh[0].advice || fresh[0].text : "Look at the camera, then Continue below or cancel."; }
  else {
    const parked = [0, 1, 2, 3].filter(i => { const f = feedState(i); return f && f.cls === "parked"; });
    const waiting = S.bed && S.bed.state === "part waiting";
    if (ps.state === "complete" || waiting) { cls = "warn"; text = waiting ? `${(S.bed.file || "A print").replace(/\.gcode$/i, "")} is waiting on the bed` : `Finished ${ps.filename.replace(/\.gcode$/i, "")}`;
      const bm = S.meta[(S.bed && S.bed.file) || ps.filename] || {}, bc = cost(bm.filament_weight_total, bm.filament_type);
      sub = `${bc ? `Cost about ${bc}. ` : ""}Since ${clock(new Date((S.bed && S.bed.t || Date.now() / 1000) * 1000))}. Let it cool, flex the plate, then tap "I took it off" so the other person knows.`; }
    else if (S.bed && S.bed.state === "clear" && S.bed.who) { sub = `Bed cleared by ${S.bed.who} at ${clock(new Date(S.bed.t * 1000))}.`; }
    else if (ps.state === "error") { cls = "bad"; text = "The last print stopped with an error"; sub = ps.message || (fresh[0] && fresh[0].text) || ""; }
    else { cls = ""; text = S.queue.length ? `Ready. Next in the queue: ${S.queue[0].filename}` : "Ready for a print"; }
    const due = (S.maint || []).filter(m => m.due);   // maintenance only nags when the printer is idle
    if (due.length && ps.state !== "complete") { sub = (sub ? sub + " " : "") + `Due: ${due.map(m => m.what.split(":")[0]).join("; ")}.`; if (!cls) cls = "warn"; showMaint = true; }
    if (S.plate) sub = (sub ? sub + " " : "") + (S.plate !== "smooth" ? "Textured plate on." : (() => { const tc = S.status.print_task_config || {}; return (tc.filament_type || []).some((t, i) => /PETG/i.test(t) && (!tc.filament_exist || tc.filament_exist[i])); })() ? "Smooth plate on: PETG needs a thin layer of glue stick first." : "Smooth plate on.");
    if (parked.length) { sub = (sub ? sub + " " : "") + `${parked.map(i => "T" + i).join(", ")} ${parked.length > 1 ? "are" : "is"} only parked at the feeder: load from the printer's screen before printing with ${parked.length > 1 ? "them" : "it"}.`; if (!cls) cls = "warn"; }
  }
  const takeOff = S.bed && S.bed.state === "part waiting" && ps.state !== "printing" && ps.state !== "paused";
  // after a drying run (dry-petg-...): one tap marks the spools that were in it as dried today, so the open-days warnings reset
  const dryFile = takeOff && /^dry(ing)?[-_ ]/i.test((S.bed.file || "").split("/").pop()) ? S.bed.file : "";
  const dryMat = (dryFile.match(/pla|petg|tpu|abs|asa/i) || [""])[0].toUpperCase(), types = (S.status.print_task_config || {}).filament_type || [];
  // a head counts when its loaded type or Workshop's spool on it names the material: the spools dry on the bed, out of
  // the heads, so the printer's own type can read PLA for a PETG spool (1 Dec: SUNLU PETG on T0 and T1, no buttons)
  const dryHeads = dryFile ? [0, 1, 2, 3].filter(i => { const sp = ((S.spools || {}).heads || {})["T" + i];
    return sp && (!dryMat || String(types[i] || "").toUpperCase() === dryMat || new RegExp("\\b" + dryMat + "\\b", "i").test(sp.spool || "")); }) : [];
  if (dryFile) { text = `Drying done: ${dryFile.replace(/\.gcode$/i, "")}`; sub = `Let the spools cool, take them off the bed, then tap "I took it off".${dryHeads.length ? " Mark the ones you dried:" : ""}`; }
  const doneFile = ps.state === "complete" || takeOff ? (S.bed && S.bed.state === "part waiting" && S.bed.file) || ps.filename : "";
  if (doneFile && (!S.done || S.done.file !== doneFile || Date.now() - S.done.t > 120000)) loadDone(doneFile);   // the photo lands minutes after the end
  const dn = doneFile && S.done && S.done.file === doneFile ? S.done : null, rec = dn && dn.rec, chk = dn && dn.chk;
  const doneHtml = rec || chk ? `<div class="donecard">${rec && rec.photo ? `<img src="/gallery-photo/${enc(rec.photo)}" alt="The finished part on the bed">` : ""}<div>${[
      rec ? `${rec.drying ? "Dried for" : "Took"} ${hm(rec.drying ? rec.duration_s : rec.printing_s)}${rec.who ? ", started by " + esc(rec.who) : ""}` : "",
      rec && Object.keys(rec.grams || {}).length ? "Used " + Object.entries(rec.grams).map(([k, g]) => `${esc(k)}&nbsp;${Math.round(g)}&nbsp;g`).join(", ") : "",
      chk ? `Claude's look: <b>${esc(chk.quality)}</b>${chk.flaws && chk.flaws.length ? " (" + esc(chk.flaws.join(", ").replace(/_/g, " ")) + ")" : ""}. ${esc(chk.reason || "")}` : ""].filter(Boolean).join("<br>")}</div></div>` : "";
  const idle = ps.state !== "printing" && ps.state !== "paused", other = S.plate === "smooth" ? "textured" : "smooth";
  if (!text && !sub) { b.hidden = true; return; }
  b.hidden = false; b.className = "banner " + cls; const html = `<div>${esc(text)}${sub ? `<small>${esc(sub)}</small>` : ""}${doneHtml}</div>${takeOff ? `<button class="btn sm" id="tookOff">I took it off</button>` : ""}${idle && S.plate ? `<button class="btn sm" id="plateSw">I put the ${other} plate on</button>` : ""}${showMaint ? `<button class="btn sm" id="maintGo">What's due</button>` : ""}${dryHeads.map(i => `<button class="btn sm" data-bdried="${i}">T${i} dried</button>`).join("")}`;
  if (b._html !== html) { b.innerHTML = html; b._html = html; }   // unchanged: keep the nodes, so the finished photo does not reload every poll
  if (showMaint) $("#maintGo").onclick = () => { go("printer"); setTimeout(() => $("#maintCard").scrollIntoView({behavior: "smooth", block: "start"}), 100); };
  if (idle && S.plate) $("#plateSw").onclick = async () => { try { S.plate = (await post("/api/plate", {plate: other})).plate; toast(`The ${S.plate} plate is on`); render(); } catch (e) { toast(e.message, true); } };
  b.querySelectorAll("[data-bdried]").forEach(x => x.onclick = async () => { try { await post("/api/spools", {head: "T" + x.dataset.bdried, dried: true}); toast(`T${x.dataset.bdried} marked dried today`); x.disabled = true; await loadSpools(); } catch (e) { toast(e.message, true); } });
  if (takeOff) $("#tookOff").onclick = async () => { try { S.bed = await post("/api/bed"); toast("Bed marked clear"); render(); } catch (e) { toast(e.message, true); } };
}
// the finished print for the Now banner: the gallery photo, real time and grams per head (History's record), Claude's final look
async function loadDone(file) {
  S.done = {file, t: Date.now(), rec: S.done && S.done.file === file ? S.done.rec : null, chk: S.done && S.done.file === file ? S.done.chk : null};
  const [h, pc] = await Promise.all([api("/api/history?limit=3").catch(() => []), api("/api/photo-checks").catch(() => ({checks: []}))]);
  if (!S.done || S.done.file !== file) return;
  const last = (h || []).find(r => r.file === file);   // the newest run of this file: a cancelled reprint must not show the earlier good run
  S.done.rec = last && last.result === "done" ? last : null;
  S.done.chk = S.done.rec ? (pc.checks || []).find(c => c.final && c.quality && c.file === file && c.t >= (S.done.rec.start || 0)) || null : null;
  renderBanner();
}
/* ---------- layer photos (saved by printer.py watch) ---------- */
const FR = {job: "", list: [], follow: true};
// cost from the filament register's price per kg (Workshop --register); unknown price -> nothing shown, never a guess
function priceFor(material) { const p = (S.info || {}).prices || {}; const m = String(material || "").toUpperCase();
  const k = Object.keys(p).find(k => m.includes(k)); return k ? p[k] : null; }
function cost(grams, material) { const p = priceFor(material); return p && grams ? "£" + (grams * p / 1000).toFixed(2) : ""; }
const gramsFromMetres = (m, material) => m * 2.405 * (String(material).toUpperCase().includes("PLA") ? 1.24 : 1.25);   // 1.75 mm filament
const runName = j => j.replace(/-0*(\d+)$/, " (print $1)");
function openPhotos(job) { FR.job = job; FR.pinned = true; FR.list = []; FR.follow = true; go("now"); loadFrames().then(() => { $("#framesCard").open = true; $("#framesCard").scrollIntoView({behavior: "smooth"}); }); }
function showFrame() {
  const f = FR.list[+$("#frRange").value]; if (!f) return;
  if ($("#frImg").getAttribute("src") !== f.url) $("#frImg").src = f.url;
  $("#frImg").alt = `Layer ${f.layer ?? "?"} photo`;
  $("#frInfo").textContent = `${runName(FR.job)} · layer ${f.layer ?? "?"} at ${f.time} · photo ${+$("#frRange").value + 1} of ${FR.list.length}`;
}
async function loadPhotoWatch() {
  let r; try { r = await api("/api/photo-checks"); } catch (e) { return; }
  const el = $("#pwInfo"), c = r.checks.find(x => x.verdict || x.error || x.quality);
  el.hidden = !r.enabled; if (!r.enabled) return;
  el.textContent = !c ? `Claude checks a photo at layer 2 and every ${r.every} layers.`
    : c.final && c.quality ? `Claude looked at the finished ${runName(c.file || "print")} at ${clock(new Date(c.t * 1000))}: ${c.quality}${c.flaws.length ? " (" + c.flaws.join(", ").replace(/_/g, " ") + ")" : ""}. ${c.reason} ${c.advice}`
    : c.error ? `Claude's last photo check failed (${c.error}); it tries again at the next check.`
    : `Claude checked layer ${c.layer} at ${clock(new Date(c.t * 1000))}: ${c.verdict === "ok" ? "looks fine" : "PAUSED, " + c.problem.replace("_", " ")}. ${c.reason || ""}`;
}
async function loadFrames() {
  loadPhotoWatch();
  let r; try { r = await api("/api/frames" + (FR.pinned ? "?job=" + enc(FR.job) : "")); } catch (e) { return; }   // unpinned: the newest print
  FR.jobs = r.jobs;
  if (r.job !== FR.job) { FR.list = []; FR.follow = true; }
  $("#framesCard").hidden = !r.frames.length; if (!r.frames.length) return;
  const sel = $("#frJob"); sel.hidden = r.jobs.length < 2;
  sel.innerHTML = r.jobs.slice(0, 20).map(j => `<option value="${esc(j)}" ${j === r.job ? "selected" : ""}>${esc(runName(j))}</option>`).join("");
  const rng = $("#frRange"), atEnd = +rng.value >= FR.list.length - 1;
  FR.job = r.job; FR.list = r.frames; FR.video = r.video; rng.max = FR.list.length - 1;
  $("#frPlay").hidden = $("#frSave").hidden = !r.video;
  if (r.video) { $("#frSave").href = r.video; $("#frSave").setAttribute("download", r.job + ".mp4"); }
  if (FR.follow && atEnd) rng.value = rng.max;   // keep showing the newest unless someone is scrolling back
  showFrame();
}
$("#frRange").oninput = () => { FR.follow = +$("#frRange").value >= FR.list.length - 1; showFrame(); };
$("#frJob").onchange = () => openPhotos($("#frJob").value);
$("#frPlay").onclick = () => { openSheet(runName(FR.job), `<video src="${esc(FR.video)}" controls autoplay playsinline muted loop style="width:100%;border-radius:12px;background:#000"></video>`); };
async function loadAlerts() {
  try { ALERTS = await api("/api/alerts"); } catch (e) { return; }
  const ps = S.status?.print_stats, since = ps && (ps.state === "printing" || ps.state === "paused") ? Date.now() / 1000 - (ps.total_duration || 0) : 0;
  const hour = ALERTS.filter(a => Date.now() / 1000 - a.t < 3600 && a.t >= since);   // the last hour, and only this print's while one runs
  const same = a => a.text.replace(/\b[0-9A-F]{6,}\b/g, "#").replace(/\bE\d\b/g, "E#");   // the same warning for another card or head counts as a repeat
  const groups = [];
  for (const a of hour) { const g = groups.find(x => same(x.a) === same(a)); g ? g.n++ : groups.push({a, n: 1}); }   // newest first, so each group keeps its newest
  const recent = groups.slice(0, 3);
  $("#alertsCard").hidden = !recent.length;
  $("#alerts").innerHTML = recent.map(({a, n}) => `<div class="alert">${a.advice ? `<button type="button" class="tip" data-tip="${esc(a.advice)}"><b>${esc(a.text)}</b></button>` : `<b>${esc(a.text)}</b>`}<span>${clock(new Date(a.t * 1000))}${n > 1 ? ` · ${n} times in the last hour` : ""}${a.advice ? " · tap it for what to do" : ""}</span></div>`).join("");
}
/* The feed in plain words: raw printer commands read as what they did, back-to-back light or speed changes by one
   person fold into the newest one, "via Workshop" (the usual way) is left out, and six rows show until "Show all". */
let actAll = false;
function plainActivity(r) {
  const what = r.what || "", d = r.detail || "";
  if (what === "sent") {
    const led = d.match(/^SET_LED\b.*\bWHITE=([\d.]+)/i);
    if (led) return {what: +led[1] > 0 ? "turned the light on" : "turned the light off", detail: "", fold: "light"};
    const sp = d.match(/^M220 S(\d+)/i);
    if (sp) return {what: `set the speed to ${sp[1]}%`, detail: "", fold: "speed"};
    if (/\.gcode$/i.test(d)) return {what: "sent a file to the printer", detail: d, fold: ""};
  }
  const sp = what.match(/^speed set to (\d+)%/);
  if (sp) return {what: `set the speed to ${sp[1]}%`, detail: d, fold: "speed"};
  return {what, detail: d, fold: ""};
}
const VIA = {"Workshop": "", "printer.py": "from the command line"};
async function loadActivity() {
  let rows; try { rows = await api("/api/activity"); } catch (e) { return; }
  const name = w => (w || "?").replace(/^./, c => c.toUpperCase()), hue = w => [...name(w)].reduce((h, c) => h + c.charCodeAt(0), 0) % 360;
  const items = [];
  for (const r of rows) {   // newest first: a repeat folds into the newer row above it
    const p = plainActivity(r), last = items[items.length - 1];
    if (p.fold && last && last.p.fold === p.fold && name(last.r.who) === name(r.who)) { last.more++; continue; }
    items.push({r, p, more: 0});
  }
  const shown = items.slice(0, actAll ? 40 : 6);
  let lastDay = "";
  $("#activity").innerHTML = items.length ? `<div class="feed">${shown.map(({r, p, more}) => { const d = dayLabel(r.t), head = d !== lastDay ? `<div class="fday">${esc(d)}</div>` : ""; lastDay = d;
    const via = r.via in VIA ? VIA[r.via] : `via ${r.via}`;
    return head + `<div class="fitem"><span class="av" style="--h:${hue(r.who)}" aria-hidden="true">${esc(name(r.who)[0])}</span>
      <div class="ftext"><b>${esc(name(r.who))}</b> ${esc(p.what)}${p.detail ? ` <span class="fdet">${esc(p.detail)}</span>` : ""}${more ? `<span class="fvia"> (and ${more} more like it)</span>` : ""}${via ? `<span class="fvia"> ${esc(via)}</span>` : ""}</div>
      <time>${clock(new Date(r.t * 1000))}</time></div>`; }).join("")}</div>`
    + (items.length > 6 ? `<button class="btn sm ghost" id="actMore" style="margin-top:8px">${actAll ? "Show fewer" : `Show all (${items.length})`}</button>` : "") : "Nothing yet.";
  const more = $("#actMore");
  if (more) more.onclick = () => { actAll = !actAll; loadActivity(); };
}
