"use strict";
/* ---------- start ---------- */
api("/api/info").then(i => { S.info = i; if (tab === "files" && S.files) renderFiles();   // the re-slice buttons need the kept models
  if (location.protocol === "https:") for (const k of ["live_camera", "printer_screen"])   // behind Caddy: the same https name serves /webcam and /screen
    if (i[k] && i[k].startsWith("http:")) { const u = new URL(i[k]); i[k] = u.pathname + u.search; }
  if (location.protocol === "https:" && i.live_relay) i.live_camera = i.live_relay;   // the relay serves many viewers; the printer itself serves one
  let pushDone = false; try { pushDone = localStorage.getItem("workshop-push-done-v2") === "1"; } catch (e) {}
  if (i.push && !pushDone) { $("#pushCard").hidden = false; $("#pushLink").href = i.push; }
  S.boot = i.boot;
  if (i.live_camera) { $("#camMode").hidden = false; camSet(camPref()); }
  if (i.printer_screen) {   // the U1's touchscreen, shown read-only: a tap there could start or change a print
    $("#screenBtn").hidden = false;
    $("#screenBtn").onclick = () => openSheet("Printer screen", `<div style="position:relative;aspect-ratio:16/10;border-radius:10px;overflow:hidden;background:#000">
        <iframe src="${esc(i.printer_screen)}" title="The printer's touchscreen" style="width:100%;height:100%;border:0;pointer-events:none"></iframe></div>
      <p class="note" style="margin:10px 0 0">What the printer's own screen shows right now. View only: use the printer itself to tap.</p>`);
  } }).catch(() => {});
poll(); setInterval(() => { if (!document.hidden) poll(); }, 2500);
loadQueue(); setInterval(() => { if (!document.hidden) loadQueue(); }, 15000);
loadAlerts(); loadActivity(); setInterval(() => { if (!document.hidden) { loadAlerts(); loadActivity(); } }, 10000);
loadSpools(); loadBed(); setInterval(() => { if (!document.hidden) { loadSpools(); loadBed(); } }, 15000);
loadAccuracy(); loadFrames(); setInterval(() => { if (!document.hidden && !$("#tab-now").hidden) loadFrames(); }, 30000);
askWho(false);
// a visitor from away (the family's tailnet seats) can watch and ask; Workshop refuses the rest, so say so up front
api("/api/boot").then(b => { $("#awayCard").hidden = !b.away; document.body.classList.toggle("away", !!b.away); }).catch(() => {});
camLoop(); loadLast();
setInterval(() => api("/api/boot").then(b => { if (S.boot && b.boot !== S.boot) location.reload(); }).catch(() => {}), 30000);   // Workshop restarted: start clean
go(location.hash.slice(1) in TITLES ? location.hash.slice(1) : "now");
addEventListener("hashchange", () => { const t = location.hash.slice(1); if (t in TITLES && t !== tab) go(t); });
