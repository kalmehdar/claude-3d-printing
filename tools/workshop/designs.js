"use strict";
/* ---------- designs ---------- */
let DESIGNS = null;
// the Now tab's "Ready to print" shelf: designs whose status says Ready and that have real slicer numbers, smallest first.
// It only opens the design; starting still goes through the bed check like any other print.
let shelfAsked = false;
function shelfHtml() {
  const ready = ((DESIGNS || {}).designs || []).filter(d => /^ready\b/i.test(d.status || "") && d.slice && d.slice.total_g)
    .sort((a, b) => a.slice.total_g - b.slice.total_g).slice(0, 3);
  if (!ready.length) return "";
  return `<div class="shelf"><p class="note" style="margin:12px 0 6px">Ready to print</p><div class="list">${ready.map(d => issueHtml({icon: "queued", id: "",
    title: `<a href="#designs" data-shelf="${esc(d.bench + ":" + d.id)}">${esc(d.name)}</a>`, detail: esc((d.material || "").split(",")[0]),
    meta: [String(d.slice.time || "").replace(/ \d+s$/, ""), Math.round(d.slice.total_g) + " g"], acts: ""})).join("")}</div></div>`;
}
document.addEventListener("click", e => { const a = e.target.closest("[data-shelf]"); if (!a) return;
  e.preventDefault(); go("designs"); loadDesigns().then(() => { if (DESIGNS) openDesign(a.dataset.shelf); }); });
let dPrefsRead = false;
["dBench", "dState", "dGroup"].forEach(id => document.getElementById(id)?.addEventListener("change", () => {
  try { localStorage.setItem("workshop-dfilters", JSON.stringify(Object.fromEntries(["dBench", "dState", "dGroup"].map(k => [k, $("#" + k).value])))); } catch (e) {} }));
// The family shelf (Khalid, 8 Dec 2026): a few tried and tested prints with a real photo each. Anyone can ask for one;
// whoever is at the printer can print it, through the same bed check as every start.
let FAMSHELF = null, famGallery = [];
async function loadFamShelf() {
  const box = $("#famShelf");
  if (!FAMSHELF) { try { FAMSHELF = (await api("/api/shelf")).items || []; } catch (e) { FAMSHELF = []; } }
  if (!FAMSHELF.length) { box.hidden = true; return; }
  try { famGallery = await api("/api/gallery"); } catch (e) { famGallery = []; }
  await ensureMeta(FAMSHELF.map(i => i.file).filter(Boolean));
  const card = (i, n) => {
    const ph = famGallery.find(g => g.file === i.file), m = (i.file && S.meta[i.file]) || {}, ready = m.estimated_time != null;
    const facts = ready ? [hm(m.estimated_time), m.filament_weight_total ? Math.round(m.filament_weight_total) + " g" : ""].filter(Boolean).join(" · ")
      : i.design ? "Made with your name, about 10 minutes" : "Made to order";
    return `<div class="famcard">${ph ? `<div class="fimg"><img loading="lazy" src="/gallery-photo/${enc(ph.photo)}" alt="${esc(i.title)}, as it came off the printer"></div>` : `<div class="fimg none">No photo yet</div>`}
      <div class="fbody"><b>${esc(i.title)}</b>${i.note ? `<span class="note">${esc(i.note)}</span>` : ""}<span class="facts">${esc(facts)}</span>
      <div class="actions">${i.design ? `<button class="btn primary sm" data-fmake="${n}">Make yours</button><button class="btn sm" data-fask="${n}">Ask for it</button>`
        : `<button class="btn primary sm" data-fask="${n}">Ask for it</button>`}${ready ? `<button class="btn sm" data-fprint="${n}">Print</button>` : ""}</div></div></div>`;
  };
  box.innerHTML = `<div class="chead"><h2>Family shelf</h2><span class="note">Tried and tested. Ask for one, or print it if you are at the printer.</span></div>
    <div class="famgrid">${FAMSHELF.map(card).join("")}</div>`;
  box.hidden = false;
}
$("#famShelf").addEventListener("click", async e => {
  const a = e.target.closest("[data-fask]"), p = e.target.closest("[data-fprint]"), mk = e.target.closest("[data-fmake]");
  if (mk) { const id = FAMSHELF[+mk.dataset.fmake].design; await loadDesigns();
    const d = DESIGNS && DESIGNS.designs.find(x => x.id === id && x.params);
    return d ? openDesign(d.bench + ":" + d.id) : toast("That design is not on this Workshop", true); }
  if (a) { const i = FAMSHELF[+a.dataset.fask];
    try { await post("/api/requests", {what: i.title, qty: 1, colour: "", note: "From the family shelf" + (i.file ? ` (${i.file})` : "")});
      toast(`Asked for ${i.title}. Whoever is home will start it.`); loadRequests(); } catch (err) { toast(err.message, true); } }
  if (p) bedCheck(FAMSHELF[+p.dataset.fprint].file, false);
});
async function loadDesigns() {
  loadFamShelf();
  if (!DESIGNS) { try { DESIGNS = await api("/api/designs"); S.info = await api("/api/info"); } catch (e) { return toast(e.message, true); } }
  $("#dIntro").textContent = `${DESIGNS.designs.length} designs · times and grams are real ${DESIGNS.printer_label} slicer numbers where sliced`;
  const sel = $("#dBench"); if (!sel.options.length) sel.innerHTML = `<option value="">All</option>` + DESIGNS.benches.map((b, i) => `<option value="${i}">${esc(b)}</option>`).join("");
  const n = k => DESIGNS.designs.filter(d => d.state === k).length;   // the state filter says how many sit in each
  const keep = $("#dState").value;
  $("#dState").innerHTML = `<option value="">Any state (${DESIGNS.designs.length})</option>` + [["ready", "Ready"], ["check", "Check first"], ["later", "Later"]].map(([k, w]) => `<option value="${k}">${w} (${n(k)})</option>`).join(""); $("#dState").value = keep;
  if (!dPrefsRead) { dPrefsRead = true;   // the filters come back as they were left, on this device
    try { const p = JSON.parse(localStorage.getItem("workshop-dfilters") || "{}");
      for (const [id, v] of Object.entries(p)) { const el = $("#" + id); if (el && [...el.options].some(o => o.value === v)) el.value = v; } } catch (e) {} }
  renderDesigns();
}
function renderDesigns() {
  const q = $("#dSearch").value.toLowerCase();
  const b = $("#dBench").value;
  const st = $("#dState").value;
  const list = DESIGNS.designs.filter(d => (b === "" || d.bench === +b) && (st === "" || d.state === st) && (d.name + " " + d.for).toLowerCase().includes(q));
  const box = $("#dCards"), asList = dView() === "list";
  box.className = asList ? "list listview" : "cards";
  document.querySelectorAll("[data-view]").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.view === dView())));
  if (asList) {   // Linear-style rows grouped by state, details in the side panel
    const STATES = [["ready", "Ready", "queued"], ["check", "Check first", "progress"], ["later", "Later", "waiting"], ["", "No state", "waiting"]];
    const iconOf = d => (STATES.find(x => x[0] === (d.state || "")) || STATES[3])[2], rank = d => STATES.findIndex(x => x[0] === (d.state || ""));
    const USE = ["Homelab rack", "Cables", "Storage", "Printer and filament", "Test prints", "Home"];
    const byUse = $("#dGroup").value !== "state";
    const groups = byUse
      ? [...USE, ...new Set(list.map(d => d.group || "Other").filter(g => !USE.includes(g)))].map(g => [g, g, "", list.filter(d => (d.group || "Other") === g).sort((a, b) => rank(a) - rank(b))])
      : STATES.map(([k, label, icon]) => [k, label, icon, list.filter(d => (d.state || "") === k)]);
    box.innerHTML = groups.map(([k, label, hicon, g]) => { if (!g.length) return "";
      return ghead(hicon, label, g.length) + g.map(d => { const icon = iconOf(d), s = d.slice || {}, key = d.bench + ":" + d.id, c = s.total_g ? cost(s.total_g, d.material) : "";
        return issue({icon, id: "D-" + (DESIGNS.designs.indexOf(d) + 1), title: esc(d.name), detail: esc(d.status || ""),
          tip: {ready: "Ready to print", check: "Check first: a measurement or fit test before the real print", later: "Later: not in the plan now"}[d.state] || "",
          meta: [s.time ? esc(s.time.replace(/ \d+s$/, "")) : "not sliced", s.total_g ? Math.round(s.total_g) + " g" : "", c,
                 d.parts.filter(p => p.printed).map(p => `<i class="mini" style="width:10px;height:10px;border-radius:50%;background:${esc(p.colour)}"></i>`).join(" "),
                 `<i class="mini" data-mini="${esc(key)}"></i>`],
          acts: `<button class="btn sm" data-open="${esc(key)}">Open</button>`,
          panel: `<div class="pimg" data-copy="${esc(key)}"></div><p style="margin:0 0 14px">${esc(d.for)}</p>` +
            pkv([["State", {ready: "Ready", check: "Check first", later: "Later"}[d.state] || "-"], ["Status", esc(d.status || "")], ["Material", esc(d.material || "")],
                 ["Slicer time", s.time ? esc(s.time) : "not sliced yet"], ["Filament", s.total_g ? `${s.total_g} g${c ? " · " + c : ""}` : ""], ["Colour changes", s.changes ?? ""],
                 ["Parts", d.parts.map(p => esc(p.name) + (p.printed ? "" : " (not printed)")).join(", ")], ["Credit", esc(d.credit || "")]])}); }).join(""); }).join("")
      || `<div class="empty">No designs match.</div>`;
    list.forEach(d => miniRender(d)); return;
  }
  box.innerHTML = list.map(d => { const s = d.slice || {};
    return `<div class="fcard"><div class="img" data-mini="${d.bench}:${esc(d.id)}"><div class="sw">${d.parts.filter(p => p.printed).map(p => `<i style="background:${esc(p.colour)}"></i>`).join("")}</div></div><div class="body">
      <div class="t">${esc(d.name)} ${d.state ? `<span class="chip ${esc(d.state)}">${d.state === "ready" ? "Ready" : d.state === "check" ? "Check first" : esc(d.state)}</span>` : ""}</div>
      <div class="s">${s.time ? `${esc(s.time)} · ${s.total_g} g${cost(s.total_g, d.material) ? " · " + cost(s.total_g, d.material) : ""} · ${s.changes} colour changes` : s.error ? "Not sliced yet" : ""}</div>
      <div class="acts"><button class="btn sm primary" data-open="${d.bench}:${esc(d.id)}">Open</button></div></div></div>`; }).join("") || `<div class="empty">No designs match.</div>`;
  list.forEach(d => miniRender(d));
}
const dView = () => { try { return localStorage.getItem("workshop-dview") || "list"; } catch (e) { return "list"; } };
$("#dSearch").oninput = renderDesigns; $("#dBench").onchange = renderDesigns; $("#dState").onchange = renderDesigns; $("#dGroup").onchange = renderDesigns;
document.querySelectorAll("[data-view]").forEach(x => x.onclick = () => { try { localStorage.setItem("workshop-dview", x.dataset.view); } catch (e) {} renderDesigns(); });
$("#dCards").addEventListener("click", e => { const b = e.target.closest("[data-open]"); if (b) openDesign(b.dataset.open); });
const stlCache = {};
function loadStl(url) { return stlCache[url] ||= new Promise((ok, bad) => new THREE.STLLoader().load(url, ok, undefined, bad)); }
async function partsGroup(d) {
  const g = new THREE.Group();
  for (const p of d.parts) { if (!p.stl) continue;
    const geo = await loadStl(p.stl); geo.computeVertexNormals();
    const mat = new THREE.MeshStandardMaterial({color: p.colour, roughness: 0.55, metalness: 0.05, transparent: !p.printed, opacity: p.printed ? 1 : 0.6});
    g.add(new THREE.Mesh(geo, mat)); }
  return g;
}
let miniRenderer = null;
async function miniRender(d) {   // a still picture per card from one shared offscreen renderer
  if (!window.THREE || !THREE.STLLoader) return;
  const host = document.querySelector(`[data-mini="${CSS.escape(d.bench + ":" + d.id)}"]`); if (!host) return;
  try {
    miniRenderer ||= new THREE.WebGLRenderer({antialias: true, alpha: true, preserveDrawingBuffer: true});
    miniRenderer.setSize(480, 360, false);
    const scene = new THREE.Scene(); scene.add(new THREE.HemisphereLight(0xffffff, 0x666666, 0.8)); const sun = new THREE.DirectionalLight(0xffffff, 0.8); sun.position.set(300, -400, 600); scene.add(sun);
    const g = await partsGroup(d); scene.add(g);
    const box = new THREE.Box3().setFromObject(g), c = box.getCenter(new THREE.Vector3()), s = box.getSize(new THREE.Vector3()), r = Math.max(s.x, s.y, s.z, 10);
    const cam = new THREE.PerspectiveCamera(30, 4 / 3, r / 100, r * 50); cam.up.set(0, 0, 1); cam.position.set(c.x + r * 1.1, c.y - r * 1.8, c.z + r * 1.3); cam.lookAt(c);
    miniRenderer.render(scene, cam);
    host.style.backgroundImage = `url(${miniRenderer.domElement.toDataURL("image/png")}), radial-gradient(circle at 50% 40%, var(--stage), var(--stage-2) 75%)`;
  } catch (e) { /* card keeps its swatches */ }
}
// Make it yours (8 Dec 2026): a design with settings (a name, the lettering) and a colour per part, chosen from what is
// loaded on the heads. Workshop renders it with those values, then slices it like any design (make_yours in workshop.py).
function yoursHtml(d) {
  const tc = (S.status && S.status.print_task_config) || {}, rgba = tc.filament_color_rgba || [], types = tc.filament_type || [];
  const heads = rgba.map((c, i) => ({hex: "#" + String(c).slice(0, 6), label: `T${i} ${types[i] || ""} ${headColourName(String(c).slice(0, 6))}`.replace(/\s+/g, " ")}));
  const field = p => p.type === "choice"
    ? `<div class="field"><label for="yp-${esc(p.key)}">${esc(p.label)}</label><select id="yp-${esc(p.key)}" data-yp="${esc(p.key)}">${p.choices.map(([v, t]) => `<option value="${esc(v)}" ${v === p.default ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></div>`
    : `<div class="field"><label for="yp-${esc(p.key)}">${esc(p.label)}</label><input id="yp-${esc(p.key)}" data-yp="${esc(p.key)}" maxlength="${+p.max || 16}" dir="auto" autocomplete="off" placeholder="${esc(p.default || "")}"></div>`;
  const rgb = h => [1, 3, 5].map(k => parseInt(String(h).slice(k, k + 2), 16) || 0);
  const near = want => heads.reduce((best, h) => { const a = rgb(h.hex), b = rgb(want), dist = a.reduce((t, v, k) => t + (v - b[k]) ** 2, 0);
    return !best || dist < best.dist ? {hex: h.hex, dist} : best; }, null)?.hex;   // the loaded colour closest to the design's own
  const colour = (part, i) => { if (!heads.length) return ""; const pick = near(part.colour);
    return `<div class="field"><label for="yc-${i}">${esc(part.name)} colour</label><select id="yc-${i}" data-yc="${i}">${heads.map(h => `<option value="${esc(h.hex)}" ${h.hex === pick ? "selected" : ""}>${esc(h.label)}</option>`).join("")}</select></div>`; };
  return `<div class="yours"><h4 style="margin:18px 0 6px">Make it yours</h4>
    <p class="note" style="margin:0 0 10px">The 3D view shows an example. Yours is made with what you type here when you press the button below.</p>
    ${d.params.map(field).join("")}${d.parts.map(colour).join("")}</div>`;
}
function yoursBody(body, d) {
  const params = {}; body.querySelectorAll("[data-yp]").forEach(x => { const v = x.value.trim(); if (v) params[x.dataset.yp] = v; });
  const cs = [...body.querySelectorAll("[data-yc]")].map(x => x.value);
  return {params, ...(cs.length === d.parts.length ? {colours: cs} : {})};
}
async function openDesign(key) {
  const d = DESIGNS.designs.find(x => x.bench + ":" + x.id === key), s = d.slice || {}, id = d.id;
  const presets = Object.entries(S.info.presets || {standard: "the printer's own profile"});
  const body = openSheet(d.name, `<div class="two"><div><div class="viewer" id="dv"><div class="msg" id="dvMsg">Loading the model...</div></div>
      <div class="legend">${d.parts.map(p => `<span><i style="background:${esc(p.colour)}"></i>${esc(p.name)}${p.printed ? "" : " (not printed)"}</span>`).join("")}</div></div>
    <div><p>${esc(d.for)}</p>
      ${d.material ? `<p class="note"><b>Material:</b> ${esc(d.material)}</p>` : ""}${d.status ? `<p class="note"><b>Status:</b> ${esc(d.status)}</p>` : ""}
      ${s.time ? `<div class="result">Last slice for the ${esc(DESIGNS.printer_label)}: <b>${esc(s.time)}</b>, <b>${s.total_g} g</b>, ${s.changes} colour changes</div>` : ""}
      ${d.params ? yoursHtml(d) : ""}
      <h4 style="margin:18px 0 10px">${d.params ? "Make it and send it to the printer" : "Slice and send to the printer"}</h4>
      <div class="field"><label for="sPreset">Preset</label><select id="sPreset">${presets.map(([k, t]) => `<option value="${esc(k)}" ${k === (S.info.presets?.quality ? "quality" : "standard") ? "selected" : ""}>${esc(k)}: ${esc(t)}</option>`).join("")}</select></div>
      <div class="field"><label for="sInfill">Infill %, blank for the preset's</label><input id="sInfill" inputmode="numeric" placeholder="e.g. 20"></div>
      <label class="check"><input type="checkbox" id="sSupports"> Supports</label>
      <label class="check"><input type="checkbox" id="sQueue" checked> Add to the queue when it is on the printer</label>
      <div class="actions"><button class="btn primary" id="sGo" ${S.info.slicer ? "" : "disabled"}>Slice and send</button>${d.source ? `<a class="btn" href="${esc(d.source)}" target="_blank" rel="noopener">Source</a>` : ""}</div>
      ${S.info.slicer ? "" : `<p class="note">Slicing is off on this machine: OrcaSlicer or the printer setup '${esc(S.info.profile)}' is missing (see tools/orca.py). Ask Claude to slice it, or slice in the app and drop the .gcode in Files.</p>`}
      <div id="sOut"></div></div></div>`);
  const v = makeViewer(body.querySelector("#dv"));
  if (v) { onSheetClose = () => v.dispose();
    try { const g = await partsGroup(d); v.scene.add(g); const box = new THREE.Box3().setFromObject(g); v.bed(DESIGNS.bed, (box.min.x + box.max.x) / 2, (box.min.y + box.max.y) / 2); v.frame(box); body.querySelector("#dvMsg")?.remove(); }
    catch (e) { const m = body.querySelector("#dvMsg"); if (m) m.textContent = "Could not load the model files."; } }
  const runSlice = async (allow) => {
    const btn = body.querySelector("#sGo"), out = body.querySelector("#sOut"); btn.disabled = true;
    out.innerHTML = `<div class="result">${d.params ? "Making it, then slicing in OrcaSlicer" : "Slicing in OrcaSlicer"}. This takes a minute or two...</div>`;
    const set = []; const inf = body.querySelector("#sInfill").value.trim(); if (/^\d{1,3}$/.test(inf)) set.push("infill=" + inf);
    if (body.querySelector("#sSupports").checked) set.push("supports=on");
    try {
      const r = await post("/api/slice", {bench: d.bench, id, preset: body.querySelector("#sPreset").value, set, upload: true, queue: body.querySelector("#sQueue").checked, allow_substitute: !!allow,
        ...(d.params ? yoursBody(body, d) : {})});
      const heads = (r.heads || []).map(h => `<li><i style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${esc(h.colour)}"></i> ${esc(h.part)} on <b>${esc(h.head)}</b> (${esc(h.loaded)})</li>`).join("");
      out.innerHTML = `<div class="result"><b>${esc(r.file)}</b> is on the printer${r.queued ? " and in the queue" : ""}${r.queue_note ? ` (${esc(r.queue_note)})` : ""}: ${esc(r.time)}, ${r.total_g} g, ${r.changes} colour changes.
        ${heads ? `<ul style="margin:8px 0 0;padding-left:18px">${heads}</ul>` : ""}
        <div class="actions"><button class="btn sm" id="sPrev">Preview toolpath</button></div></div>`;
      out.querySelector("#sPrev").onclick = () => previewGcode(r.file);
      S.meta = {}; loadQueue();
    } catch (e) {
      const notLoaded = /Not loaded on any head/.test(e.message);
      out.innerHTML = `<div class="result" style="color:var(--bad)">${esc(e.message)}${notLoaded ? `<div class="actions"><button class="btn sm" id="sAnyway">Slice anyway with the nearest colours</button></div>` : ""}</div>`;
      if (notLoaded) out.querySelector("#sAnyway").onclick = () => runSlice(true);
    }
    btn.disabled = false;
  };
  body.querySelector("#sGo").onclick = () => runSlice(false);
}
