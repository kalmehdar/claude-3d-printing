"use strict";
/* ---------- queue ---------- */
/* ---------- print requests ---------- */
const RQ_WORD = {open: "waiting", taken: "being done", done: "done", dropped: "dropped"};
async function loadRequests() {
  let rows; try { rows = await api("/api/requests"); } catch (e) { return; }
  if (!$("#rqDesigns").options.length) { try { const d = DESIGNS || await api("/api/designs"); $("#rqDesigns").innerHTML = d.designs.map(x => `<option value="${esc(x.name)}">`).join(""); } catch (e) {} }
  const live = rows.filter(r => r.state === "open" || r.state === "taken"), past = rows.filter(r => r.state === "done" || r.state === "dropped").slice(0, 5);
  const RQ_GROUP = [["taken", "Being done", "progress"], ["open", "Waiting", "waiting"], ["past", "Done lately", "done"]];
  const row = r => issue({icon: {open: "waiting", taken: "progress", done: "done", dropped: "cancelled"}[r.state], id: "R-" + r.id,
    title: `${r.qty} × ${esc(r.what)}${r.colour ? ` in ${esc(r.colour)}` : ""}`, detail: r.note ? esc(r.note) : "",
    meta: [esc(r.who) + (r.by && r.state !== "open" && r.by !== r.who ? " → " + esc(r.by) : ""), RQ_WORD[r.state], short(r.t)],
    panel: pkv([["What", esc(r.what)], ["How many", r.qty], ["Colour", esc(r.colour || "any")], ["Asked by", esc(r.who)], ["Asked", day(r.t)],
                ["State", RQ_WORD[r.state] + (r.by && r.state !== "open" ? " (" + esc(r.by) + ")" : "")]]) + (r.note ? `<div class="pnote">${esc(r.note)}</div>` : ""),
    acts: (r.state === "open" ? `<button class="btn sm" data-rq="${r.id}" data-to="taken">I'll do it</button>` : "") +
      (r.state === "open" || r.state === "taken" ? `<button class="btn sm ghost" data-rq="${r.id}" data-to="done">Done</button><button class="btn sm ghost" data-rq="${r.id}" data-to="dropped">Drop</button>` : "")});
  $("#rqList").innerHTML = RQ_GROUP.map(([k, label, icon]) => { const g = k === "past" ? past : live.filter(r => r.state === k);
      return g.length ? ghead(icon, label, g.length) + g.map(row).join("") : ""; }).join("") || `<div class="empty">No requests yet.</div>`;
}
$("#rqAdd").onclick = async () => {
  try { await post("/api/requests", {what: $("#rqWhat").value, qty: +$("#rqQty").value, colour: $("#rqColour").value, note: $("#rqNote").value});
    toast("Asked"); $("#rqWhat").value = $("#rqNote").value = ""; $("#rqQty").value = 1; loadRequests(); } catch (e) { toast(e.message, true); }
};
$("#rqList").addEventListener("click", async e => { const b = e.target.closest("[data-rq]"); if (!b) return;
  try { await post("/api/requests", {id: +b.dataset.rq, state: b.dataset.to}); loadRequests(); } catch (err) { toast(err.message, true); } });
// a phone alert when it is time: the job goes to the front, a person checks the bed and presses Start queue; nothing starts by itself
function remindSheet(jobId, file) {
  const b = openSheet("Remind me to start it", `<p class="note">${esc(file.replace(/\.gcode$/i, ""))}: at this time Workshop moves it to the front of the queue and sends a phone alert. You check the bed is empty and press Start queue. Nothing starts on its own, and if the printer is busy then, the alert waits until it is free.</p>
    <div class="field"><label for="remAt">Time</label><input id="remAt" type="time" value="08:00"></div>
    <div class="actions"><button class="btn primary" id="remSave">Remind me</button><button class="btn" id="remCancel">Cancel</button></div>`);
  b.querySelector("#remCancel").onclick = closeSheet;
  b.querySelector("#remSave").onclick = async () => {
    const [h, m] = (b.querySelector("#remAt").value || "08:00").split(":").map(Number), at = new Date(); at.setHours(h, m || 0, 0, 0);
    if (at <= new Date()) at.setDate(at.getDate() + 1);   // a time already gone today means tomorrow
    try { await post("/api/remind", {job_id: jobId, file, at: at.getTime() / 1000}); toast(`Reminder ${at.toLocaleString("en-GB", {weekday: "short", hour: "2-digit", minute: "2-digit"})}`); closeSheet(); loadQueue(); }
    catch (e) { toast(e.message, true); } };
}
async function loadQueue() {
  loadPlan();
  loadRequests();
  try {
    const q = await api(M("/server/job_queue/status")); S.queue = q.queued_jobs || [];
    const qc = $("#qCount"); qc.textContent = S.queue.length; qc.hidden = !S.queue.length;
    $("#qState").textContent = `${q.queue_state === "ready" ? "Running" : q.queue_state === "paused" ? "On hold" : q.queue_state} · ${S.queue.length} job${S.queue.length === 1 ? "" : "s"}`;
    $("#qStart").hidden = q.queue_state === "ready" || !S.queue.length; $("#qPause").hidden = q.queue_state !== "ready";
    if (tab !== "queue") return;
    const [, qwho, rem] = await Promise.all([ensureMeta(S.queue.map(j => j.filename)), api("/api/queue-who").catch(() => ({})), api("/api/remind").catch(() => [])]);   // who added each job; start reminders
    const remOf = id => (rem || []).find(x => x.job_id === id);
    $("#qList").innerHTML = S.queue.length ? S.queue.map((j, i) => { const m = S.meta[j.filename] || {};
      return (i ? "" : ghead("queued", "Up next", S.queue.length)) + issue({icon: "queued", id: "Q-" + (i + 1), title: esc(j.filename.replace(/\.gcode$/i, "")), tip: j.filename,
        meta: [remOf(j.job_id) ? `<span class="hneed">reminder ${new Date(remOf(j.job_id).at * 1000).toDateString() === new Date().toDateString() ? "" : new Date(remOf(j.job_id).at * 1000).toLocaleDateString("en-GB", {weekday: "short"}) + " "}${clock(new Date(remOf(j.job_id).at * 1000))}</span>` : "", S.plan && S.plan[i] && S.plan[i].file === j.filename ? `<span class="ptime">${clock(new Date(S.plan[i].start))} to ${clock(new Date(S.plan[i].end))}</span>` : "", m.estimated_time ? hm(m.estimated_time) : "time unknown", m.filament_weight_total ? Math.round(m.filament_weight_total) + " g" : "", cost(m.filament_weight_total, m.filament_type), short(j.time_added) + (qwho[j.job_id] ? " · " + esc(qwho[j.job_id]) : ""),
               thumbUrl(j.filename, m) ? `<i class="mini" style="background-image:url('${thumbUrl(j.filename, m)}')"></i>` : ""],
        panel: (thumbUrl(j.filename, m) ? `<div class="pimg" style="background-image:url('${thumbUrl(j.filename, m)}'),radial-gradient(circle at 50% 40%,var(--stage),var(--stage-2) 75%)"></div>` : "") + pkv([["Position", `${i + 1} of ${S.queue.length}`], ["Slicer time", m.estimated_time ? hm(m.estimated_time) : "unknown"],
          ["Filament", m.filament_weight_total ? Math.round(m.filament_weight_total) + " g" + (cost(m.filament_weight_total, m.filament_type) ? " · " + cost(m.filament_weight_total, m.filament_type) : "") : ""],
          ["Material", esc(mats(m.filament_type))], ["Layer height", m.layer_height ? m.layer_height + " mm" : ""], ["Height", m.object_height ? Math.round(m.object_height) + " mm" : ""],
          ["Added", day(j.time_added) + (qwho[j.job_id] ? " by " + esc(qwho[j.job_id]) : "")]]),
        acts: `${i ? `<button class="btn sm" data-mv="${i}" data-by="-1" title="Move up one place">Up</button>` : ""}${i < S.queue.length - 1 ? `<button class="btn sm" data-mv="${i}" data-by="1" title="Move down one place">Down</button>` : ""}${i > 1 ? `<button class="btn sm" data-jump="${esc(j.job_id)}">Print next</button>` : ""}${remOf(j.job_id) ? `<button class="btn sm ghost" data-unremind="${esc(j.job_id)}">Cancel reminder</button>` : `<button class="btn sm" data-remind="${esc(j.job_id)}" data-file="${esc(j.filename)}">Remind me</button>`}<button class="btn sm" data-prev="${esc(j.filename)}">Preview</button><button class="btn sm danger" data-rm="${esc(j.job_id)}">Drop</button>`}); }).join("")
      : `<div class="empty">Nothing waiting. Add jobs from <a href="#files" onclick="go('files');return false">Files</a> or <a href="#designs" onclick="go('designs');return false">Designs</a>.</div>`;
  } catch (e) { toast(e.message, true); }
}
$("#qList").addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.prev) return previewGcode(b.dataset.prev);
  if (b.dataset.remind) return remindSheet(b.dataset.remind, b.dataset.file);
  if (b.dataset.unremind) return api("/api/remind?job_id=" + enc(b.dataset.unremind), {method: "DELETE"}).then(() => { toast("Reminder cancelled"); loadQueue(); }).catch(err => toast(err.message, true));
  if (b.dataset.jump) {   // Moonraker's jump moves one job to the front by its id: a stale page gets an error, never a lost or repeated job
    try { await post(M("/server/job_queue/jump?job_id=" + enc(b.dataset.jump))); toast("Prints next"); } catch (err) { toast(err.message, true); }
    return loadQueue(); }
  if (b.dataset.mv) {   // swap with the neighbour; the server checks the page saw the queue as it is now
    const i = +b.dataset.mv, k = i + +b.dataset.by, ids = S.queue.map(j => j.job_id); [ids[i], ids[k]] = [ids[k], ids[i]];
    try { await post("/api/queue-order", {order: ids}); toast("Queue order changed"); } catch (err) { toast(err.message, true); }
    return loadQueue(); }
  if (b.dataset.rm) { try { await api(M("/server/job_queue/job?job_ids=" + enc(b.dataset.rm)), {method: "DELETE"}); toast("Dropped from the queue"); loadQueue(); } catch (err) { toast(err.message, true); } }
});
$("#qStart").onclick = () => bedCheck(null, true);
$("#qPause").onclick = async () => { try { await post(M("/server/job_queue/pause")); toast("Queue on hold"); loadQueue(); } catch (e) { toast(e.message, true); } };
async function addToQueue(name) { try { await post(M("/server/job_queue/job?filenames=" + enc(name))); toast("Added to queue: " + name); loadQueue(); } catch (e) { toast(e.message, true); } }
