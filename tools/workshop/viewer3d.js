"use strict";
/* ---------- 3D: shared viewer ---------- */
function makeViewer(host) {
  if (!window.THREE || !THREE.OrbitControls) { host.innerHTML = '<div class="msg">The 3D viewer could not load. Check the connection.</div>'; return null; }
  const renderer = new THREE.WebGLRenderer({antialias: true, alpha: true}); renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  host.appendChild(renderer.domElement);
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(35, 1, 0.5, 5000); camera.up.set(0, 0, 1);
  const controls = new THREE.OrbitControls(camera, renderer.domElement); controls.enableDamping = true;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x666666, 0.75));
  const sun = new THREE.DirectionalLight(0xffffff, 0.85); sun.position.set(300, -400, 600); scene.add(sun);
  const rim = new THREE.DirectionalLight(0xdfe6ff, 0.35); rim.position.set(-300, 500, 300); scene.add(rim);
  let alive = true;
  function size() { const w = host.clientWidth, h = host.clientHeight; renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); }
  new ResizeObserver(size).observe(host); size();
  (function loop() { if (!alive) return; controls.update(); renderer.render(scene, camera); requestAnimationFrame(loop); })();
  return {scene, camera, controls, renderer, dispose() { alive = false; renderer.dispose(); },
    frame(box) { const c = box.getCenter(new THREE.Vector3()), r = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 10);
      const fit = r / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) / Math.min(1, camera.aspect);   // whole model in view on any screen shape
      const dir = new THREE.Vector3(0.45, -0.8, 0.55).normalize();
      controls.target.copy(c); camera.position.copy(c).addScaledVector(dir, fit * 0.85); camera.near = r / 50; camera.far = fit * 20; camera.updateProjectionMatrix(); },
    bed(mm, cx = 0, cy = 0) { const g = new THREE.Group(); const plate = new THREE.Mesh(new THREE.PlaneGeometry(mm, mm), new THREE.MeshBasicMaterial({color: 0x23252b, transparent: true, opacity: 0.85}));
      g.add(plate); const grid = new THREE.GridHelper(mm, mm / 10, 0x34363d, 0x2a2c32); grid.rotation.x = Math.PI / 2; grid.position.z = 0.05; g.add(grid); g.position.set(cx, cy, -0.1); scene.add(g); }};
}

/* ---------- G-code preview ---------- */
async function previewGcode(name) {
  const body = openSheet("Preview: " + name, `<div class="viewer" id="gv"><div class="msg" id="gvMsg">Loading the toolpath...</div></div>
    <div class="layerbar"><span class="note">Layer</span><input type="range" id="gvLayer" min="1" max="1" value="1" aria-label="Layer"><b id="gvLayerN">-</b></div>
    <label class="check" style="margin:8px 0 0"><input type="checkbox" id="gvOnly"> Show only this layer</label>
    <div class="legend" id="gvLegend"></div>
    <div class="swatches" id="gvSwatches" hidden><span class="note">Try a colour on <b id="gvSwT">T0</b>:</span></div><div class="result" id="gvInfo"></div>
    <div class="actions"><button class="btn" id="gvQueue">Add to queue</button><button class="btn primary" id="gvPrint">Print</button></div>`);
  body.querySelector("#gvQueue").onclick = () => addToQueue(name);
  body.querySelector("#gvPrint").onclick = () => { const st = S.status?.print_stats.state; if (st === "printing" || st === "paused") return toast("A print is running. Queue it instead.", true); bedCheck(name); };
  const v = makeViewer(body.querySelector("#gv")); if (!v) return;
  onSheetClose = () => v.dispose();
  ensureMeta([name]).then(() => { const m = S.meta[name] || {};
    body.querySelector("#gvInfo").innerHTML = [m.estimated_time && `About <b>${hm(m.estimated_time)}</b>`, m.filament_weight_total && `<b>${Math.round(m.filament_weight_total)} g</b> of filament`, m.layer_height && `${m.layer_height} mm layers`, m.object_height && `${m.object_height} mm tall`, m.slicer && `sliced in ${esc(m.slicer)}`].filter(Boolean).join(" · ") || "No slicer details in this file."; });
  let g;   // Workshop's compact toolpath with every feature (4.3 MB for the ghost cap, not the 38 MB G-code)
  try { const r = await fetch("/api/toolpath?all=1&file=" + enc(name)); if (!r.ok) throw new Error("HTTP " + r.status); g = decodeToolpath(await r.arrayBuffer()); }
  catch (e) { body.querySelector("#gvMsg").textContent = "Could not load the file: " + e.message; return; }
  if (!g.count) { body.querySelector("#gvMsg").textContent = "No extrusion moves found in this file."; return; }
  body.querySelector("#gvMsg").remove();
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(g.pos, 3)); geo.setAttribute("color", new THREE.BufferAttribute(g.col, 3));
  const lines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({vertexColors: true}));
  const bedMm = (DESIGNS && DESIGNS.bed) || 270;
  v.scene.add(lines); v.bed(bedMm, bedMm / 2, bedMm / 2);
  geo.computeBoundingBox(); v.frame(geo.boundingBox);
  const sl = body.querySelector("#gvLayer"), only = body.querySelector("#gvOnly"), n = g.layers.length;
  sl.max = n; sl.value = n;
  const show = () => { const L = +sl.value, start = only.checked ? g.layers[L - 1].start : 0, end = L < n ? g.layers[L].start : g.count;
    geo.setDrawRange(start * 2, (end - start) * 2); body.querySelector("#gvLayerN").textContent = `${L} / ${n} · ${g.layers[L - 1].z.toFixed(2)} mm`; };
  sl.oninput = show; only.onchange = show; show();
  // colour customiser: each head's swatch opens a picker; the file's own colours first, else what is loaded. Remembered per file on this device.
  const key = "workshop-preview-colours:" + name, meta = S.meta[name] || {};
  const fileCols = (meta.filament_colors || String(meta.filament_colour || "").split(";")).map(c => /^#?[0-9a-f]{6}/i.test(c || "") ? "#" + c.replace("#", "").slice(0, 6) : "");
  const base = t => fileCols[t] || S.colours[t] || DEFAULT_COLOURS[t % 4];
  let saved = {}; try { saved = JSON.parse(localStorage.getItem(key) || "{}"); } catch (e) {}
  const cur = {}; [...g.tools].forEach(t => cur[t] = saved[t] || base(t));
  let pick = Math.min(...g.tools);
  const recolour = () => { const cs = {}; for (const t in cur) cs[t] = new THREE.Color(cur[t]);
    const c = geo.attributes.color.array; for (let k = 0; k < g.count; k++) { const cc = cs[g.segTool[k]]; if (!cc) continue;
      for (let q = 0; q < 6; q += 3) { c[k * 6 + q] = cc.r; c[k * 6 + q + 1] = cc.g; c[k * 6 + q + 2] = cc.b; } }
    geo.attributes.color.needsUpdate = true;
    try { const diff = {}; for (const t in cur) if (cur[t].toLowerCase() !== base(+t).toLowerCase()) diff[t] = cur[t];
      Object.keys(diff).length ? localStorage.setItem(key, JSON.stringify(diff)) : localStorage.removeItem(key); } catch (e) {}
    legend(); };
  const PRESETS = [["White", "#f4f4f2"], ["Black", "#1c1d21"], ["Grey", "#8a8d93"], ["Red", "#c8102e"], ["Orange", "#f07c1f"], ["Yellow", "#f4c032"],
    ["Green", "#3fa34d"], ["Blue", "#1f5fbf"], ["Purple", "#7a4fb5"], ["Pink", "#f2a7b8"], ["Hot pink", "#e04f8e"], ["Brown", "#7a5230"]];
  const sw = body.querySelector("#gvSwatches");
  sw.insertAdjacentHTML("beforeend", PRESETS.map(([n, h]) => `<button class="sw" type="button" data-c="${h}" title="${n}" aria-label="${n}" style="background:${h}"></button>`).join("")
    + `<label class="sw custom" title="Any colour"><input type="color" id="gvAny" aria-label="Any colour"></label><button class="btn" type="button" id="gvReset">Reset</button>`);
  sw.querySelectorAll("button.sw").forEach(b => b.onclick = () => { cur[pick] = b.dataset.c; recolour(); });
  const any = sw.querySelector("#gvAny"); any.oninput = () => { cur[pick] = any.value; recolour(); };
  sw.querySelector("#gvReset").onclick = () => { for (const t in cur) cur[t] = base(+t); recolour(); };
  function legend() {
    const lg = body.querySelector("#gvLegend");
    lg.innerHTML = [...g.tools].sort().map(t => `<button type="button" class="headchip${t === pick ? " on" : ""}" data-t="${t}" aria-pressed="${t === pick}" title="Change the preview colour of head ${t + 1}"><i style="background:${cur[t]}"></i>T${t} <span class="note">head ${t + 1}</span></button>`).join("")
      + (Object.keys(cur).some(t => cur[t].toLowerCase() !== (S.colours[t] || "").toLowerCase()) ? `<span class="note">Preview colours only: the printer prints what is loaded.</span>` : "");
    lg.querySelectorAll(".headchip").forEach(b => b.onclick = () => { pick = +b.dataset.t; sw.hidden = false; any.value = cur[pick]; body.querySelector("#gvSwT").textContent = "T" + pick; legend(); });
  }
  any.value = cur[pick]; body.querySelector("#gvSwT").textContent = "T" + pick;
  ensureMeta([name]).then(() => { const m = S.meta[name] || {}; const fc = (m.filament_colors || String(m.filament_colour || "").split(";"));
    fc.forEach((c, t) => { if (/^#?[0-9a-f]{6}/i.test(c || "")) fileCols[t] = "#" + c.replace("#", "").slice(0, 6); });
    for (const t in cur) if (!saved[t]) cur[t] = base(+t); recolour(); });
  recolour();
}
// Workshop's /api/toolpath (int16 polylines, see toolpath() in workshop.py) as the segment arrays the 3D views draw: {pos, col, count, layers: [{z, start}], tools}. 38 MB of G-code became 0.6 MB (24 Nov 2026).
function decodeToolpath(buf) {
  const dv = new DataView(buf);
  if (String.fromCharCode(...new Uint8Array(buf, 0, 4)) !== "WTP1") throw new Error("not a toolpath");
  const n = dv.getUint32(4, true), nl = dv.getUint32(8, true);
  const xyz = new Int16Array(buf.slice(12, 12 + 6 * n)), tl = new Uint8Array(buf, 12 + 6 * n, n), st = new Uint8Array(buf, 12 + 7 * n, n);
  const lz = new Float32Array(buf.slice(12 + 8 * n, 12 + 8 * n + 4 * nl)), lp = new Uint32Array(buf.slice(12 + 8 * n + 4 * nl, 12 + 8 * n + 8 * nl));
  const cols = S.colours.map(h => new THREE.Color(h || "#888")), segAt = new Uint32Array(n + 1);
  let count = 0;
  for (let i = 0; i < n; i++) { segAt[i] = count; if (i && !st[i]) count++; }
  segAt[n] = count;
  const pos = new Float32Array(count * 6), col = new Float32Array(count * 6), segTool = new Uint8Array(count), tools = new Set();
  for (let i = 1, k = 0; i < n; i++) {
    if (st[i]) continue;
    const o = k * 6, a = (i - 1) * 3, b = i * 3, cc = cols[tl[i]] || cols[0]; tools.add(tl[i]); segTool[k] = tl[i];
    pos[o] = xyz[a] / 100; pos[o + 1] = xyz[a + 1] / 100; pos[o + 2] = xyz[a + 2] / 100;
    pos[o + 3] = xyz[b] / 100; pos[o + 4] = xyz[b + 1] / 100; pos[o + 5] = xyz[b + 2] / 100;
    for (let q = 0; q < 2; q++) { col[o + q * 3] = cc.r; col[o + q * 3 + 1] = cc.g; col[o + q * 3 + 2] = cc.b; }
    k++;
  }
  return {pos, col, count, tools, segTool, layers: [...lz].map((z, j) => ({z, start: segAt[lp[j]]}))};
}

/* ---------- live 3D: the running print's toolpath, printed layers solid, the rest a faint ghost ---------- */
const L3 = {file: null, v: null, g: null, solid: null, ghost: null, head: null, layer: -1, busy: false, box: null};
async function live3d() {
  const s = S.status, ps = s?.print_stats, card = $("#l3Card");
  const active = ps && (ps.state === "printing" || ps.state === "paused") && ps.filename;
  if (!active) { if (!card.hidden) { card.hidden = true; } return; }
  card.hidden = false;
  if (L3.file !== ps.filename && !L3.busy) {
    L3.busy = true; L3.file = ps.filename; L3.layer = -1; $("#l3Stamp").textContent = "3D: loading the toolpath"; card.classList.add("wait");
    if (L3.v) { L3.v.dispose(); $("#l3").innerHTML = ""; L3.v = null; }
    try {
      const r = await fetch("/api/toolpath?file=" + enc(ps.filename));   // Workshop's small outline, not the whole G-code
      if (!r.ok) throw new Error("HTTP " + r.status);
      L3.g = decodeToolpath(await r.arrayBuffer());
      const v = L3.v = makeViewer($("#l3")); if (!v) return;
      const c = L3.g.col.slice();   // black filament on the dark viewer vanishes: lift very dark colours to a readable grey
      for (let k = 0; k < c.length; k += 3) { const l = 0.2126 * c[k] + 0.7152 * c[k + 1] + 0.0722 * c[k + 2];
        if (l < 0.22) { const f = 0.42 - l; c[k] += f; c[k + 1] += f; c[k + 2] += f; } }
      const pos = new THREE.BufferAttribute(L3.g.pos, 3), col = new THREE.BufferAttribute(c, 3);
      const gs = new THREE.BufferGeometry(); gs.setAttribute("position", pos); gs.setAttribute("color", col);
      const gg = new THREE.BufferGeometry(); gg.setAttribute("position", pos);   // same points, its own draw range
      L3.solid = new THREE.LineSegments(gs, new THREE.LineBasicMaterial({vertexColors: true}));
      L3.ghost = new THREE.LineSegments(gg, new THREE.LineBasicMaterial({color: 0x8a8f99, transparent: true, opacity: 0.14, depthWrite: false}));
      L3.head = new THREE.Mesh(new THREE.SphereGeometry(1.6, 16, 12), new THREE.MeshBasicMaterial({color: 0xffb347}));
      v.scene.add(L3.ghost, L3.solid, L3.head);
      const bedMm = (DESIGNS && DESIGNS.bed) || 270; v.bed(bedMm, bedMm / 2, bedMm / 2);
      card.classList.remove("wait");   // the viewer's ResizeObserver picks up the full size
      gs.computeBoundingBox(); L3.box = gs.boundingBox; v.frame(L3.box);
      $("#l3Reset").onclick = () => v.frame(L3.box);
      $("#l3Swap").onclick = () => { const big = $("#l3Card").classList.toggle("full"); $("#l3Swap").textContent = big ? "Video" : "Large";
        $("#l3Swap").setAttribute("aria-pressed", String(big)); $("#l3Swap").setAttribute("aria-label", big ? "Back to the live video" : "Show the 3D view large"); };
    } catch (e) { $("#l3Stamp").textContent = "3D: could not load the toolpath (" + e.message + ")"; L3.g = null; }
    finally { L3.busy = false; }
  }
  if (!L3.g || !L3.v) return;
  // printed so far: every layer at or below the nozzle's height now
  const z = s.gcode_move?.gcode_position?.[2] ?? 0, ls = L3.g.layers;
  let i = -1; for (let k = 0; k < ls.length; k++) { if (ls[k].z <= z + 0.01) i = k; else break; }
  const end = i < 0 ? 0 : (i + 1 < ls.length ? ls[i + 1].start : L3.g.count);
  if (i !== L3.layer) {
    L3.layer = i;
    L3.solid.geometry.setDrawRange(0, end * 2); L3.ghost.geometry.setDrawRange(end * 2, (L3.g.count - end) * 2);
    $("#l3Stamp").textContent = `3D: layer ${Math.max(0, i + 1)} of ${ls.length} printed`;
  }
  const gp = s.gcode_move?.gcode_position; if (gp) L3.head.position.set(gp[0], gp[1], gp[2]);
}
