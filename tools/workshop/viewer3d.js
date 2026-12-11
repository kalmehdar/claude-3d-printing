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
      const sz = box.getSize(new THREE.Vector3()), flat = sz.z < 0.15 * Math.max(sz.x, sz.y);   // a sign or a plate: look down on it, so its face shape reads (11 Dec, the olive Yusuf showed as a thin strip)
      const dir = (flat ? new THREE.Vector3(0.25, -0.55, 0.8) : new THREE.Vector3(0.45, -0.8, 0.55)).normalize();
      controls.target.copy(c); camera.position.copy(c).addScaledVector(dir, fit * 0.85); camera.near = r / 50; camera.far = fit * 20; camera.updateProjectionMatrix(); },
    bed(mm, cx = 0, cy = 0) { const g = new THREE.Group(); const plate = new THREE.Mesh(new THREE.PlaneGeometry(mm, mm), new THREE.MeshBasicMaterial({color: 0x23252b, transparent: true, opacity: 0.85}));
      g.add(plate); const grid = new THREE.GridHelper(mm, mm / 10, 0x34363d, 0x2a2c32); grid.rotation.x = Math.PI / 2; grid.position.z = 0.05; g.add(grid); g.position.set(cx, cy, -0.1); scene.add(g); }};
}

/* ---------- G-code preview ---------- */
async function previewGcode(name) {
  const body = openSheet("Preview: " + name, `<div class="viewer" id="gv"><div class="msg" id="gvMsg">Loading the toolpath...</div></div>
    <div class="layerbar"><span class="note">Layer</span><input type="range" id="gvLayer" min="1" max="1" value="1" aria-label="Layer"><b id="gvLayerN">-</b></div>
    <label class="check" style="margin:8px 0 0"><input type="checkbox" id="gvOnly"> Show only this layer</label>
    <div class="legend" id="gvLegend"></div><div class="result" id="gvInfo"></div>
    <div class="actions"><button class="btn" id="gvQueue">Add to queue</button><button class="btn primary" id="gvPrint">Print</button></div>`);
  body.querySelector("#gvQueue").onclick = () => addToQueue(name);
  body.querySelector("#gvPrint").onclick = () => { const st = S.status?.print_stats.state; if (st === "printing" || st === "paused") return toast("A print is running. Queue it instead.", true); bedCheck(name); };
  const v = makeViewer(body.querySelector("#gv")); if (!v) return;
  onSheetClose = () => v.dispose();
  ensureMeta([name]).then(() => { const m = S.meta[name] || {};
    body.querySelector("#gvInfo").innerHTML = [m.estimated_time && `About <b>${hm(m.estimated_time)}</b>`, m.filament_weight_total && `<b>${Math.round(m.filament_weight_total)} g</b> of filament`, m.layer_height && `${m.layer_height} mm layers`, m.object_height && `${m.object_height} mm tall`, m.slicer && `sliced in ${esc(m.slicer)}`].filter(Boolean).join(" · ") || "No slicer details in this file."; });
  let g;   // Workshop's compact toolpath with every feature (4.3 MB for the ghost cap, not the 38 MB G-code)
  // drawn in the colours the file was sliced for, not what the heads hold now (Khalid, 9 Dec 2026), like the Files dots
  await ensureMeta([name]).catch(() => {});
  const fc = (S.meta[name] || {}).filament_colors || String((S.meta[name] || {}).filament_colour || "").split(";");
  const colours = S.colours.map((c, i) => /^#?[0-9a-f]{6}$/i.test(String(fc[i] || "").trim()) ? "#" + String(fc[i]).trim().replace("#", "") : c);
  try { const r = await fetch("/api/toolpath?all=1&file=" + enc(name)); if (!r.ok) throw new Error("HTTP " + r.status); g = decodeToolpath(await r.arrayBuffer(), colours); }
  catch (e) { body.querySelector("#gvMsg").textContent = "Could not load the file: " + e.message; return; }
  if (!g.count) { body.querySelector("#gvMsg").textContent = "No extrusion moves found in this file."; return; }
  body.querySelector("#gvMsg").remove();
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(g.pos, 3)); geo.setAttribute("color", new THREE.BufferAttribute(g.col, 3));
  const lines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({vertexColors: true}));
  const bedMm = (DESIGNS && DESIGNS.bed) || 270;
  v.scene.add(lines); v.bed(bedMm, bedMm / 2, bedMm / 2);
  // frame the part, not layer 1's prime line along the front edge and its brim, which pulled the view off to one side (11 Dec)
  const zFrom = g.layers.length > 2 ? g.layers[1].z - 1e-3 : -Infinity, box = new THREE.Box3(), p = new THREE.Vector3();
  for (let i = 0; i < g.pos.length; i += 3) if (g.pos[i + 2] >= zFrom) box.expandByPoint(p.set(g.pos[i], g.pos[i + 1], g.pos[i + 2]));
  if (box.isEmpty()) { geo.computeBoundingBox(); box.copy(geo.boundingBox); }
  v.frame(box);
  const sl = body.querySelector("#gvLayer"), only = body.querySelector("#gvOnly"), n = g.layers.length;
  sl.max = n; sl.value = n;
  const show = () => { const L = +sl.value, start = only.checked ? g.layers[L - 1].start : 0, end = L < n ? g.layers[L].start : g.count;
    geo.setDrawRange(start * 2, (end - start) * 2); body.querySelector("#gvLayerN").textContent = `${L} / ${n} · ${g.layers[L - 1].z.toFixed(2)} mm`; };
  sl.oninput = show; only.onchange = show; show();
  body.querySelector("#gvLegend").innerHTML = [...g.tools].sort().map(t => `<span><i style="background:${colours[t] || DEFAULT_COLOURS[t % 4]}"></i>T${t}</span>`).join("");
}
// Workshop's /api/toolpath (int16 polylines, see toolpath() in workshop.py) as the segment arrays the 3D views draw: {pos, col, count, layers: [{z, start}], tools}. 38 MB of G-code became 0.6 MB (24 Nov 2026).
function decodeToolpath(buf, colours = S.colours) {
  const dv = new DataView(buf);
  if (String.fromCharCode(...new Uint8Array(buf, 0, 4)) !== "WTP1") throw new Error("not a toolpath");
  const n = dv.getUint32(4, true), nl = dv.getUint32(8, true);
  const xyz = new Int16Array(buf.slice(12, 12 + 6 * n)), tl = new Uint8Array(buf, 12 + 6 * n, n), st = new Uint8Array(buf, 12 + 7 * n, n);
  const lz = new Float32Array(buf.slice(12 + 8 * n, 12 + 8 * n + 4 * nl)), lp = new Uint32Array(buf.slice(12 + 8 * n + 4 * nl, 12 + 8 * n + 8 * nl));
  const cols = colours.map(h => new THREE.Color(h || "#888")), segAt = new Uint32Array(n + 1);
  let count = 0;
  for (let i = 0; i < n; i++) { segAt[i] = count; if (i && !st[i]) count++; }
  segAt[n] = count;
  const pos = new Float32Array(count * 6), col = new Float32Array(count * 6), tools = new Set();
  for (let i = 1, k = 0; i < n; i++) {
    if (st[i]) continue;
    const o = k * 6, a = (i - 1) * 3, b = i * 3, cc = cols[tl[i]] || cols[0]; tools.add(tl[i]);
    pos[o] = xyz[a] / 100; pos[o + 1] = xyz[a + 1] / 100; pos[o + 2] = xyz[a + 2] / 100;
    pos[o + 3] = xyz[b] / 100; pos[o + 4] = xyz[b + 1] / 100; pos[o + 5] = xyz[b + 2] / 100;
    for (let q = 0; q < 2; q++) { col[o + q * 3] = cc.r; col[o + q * 3 + 1] = cc.g; col[o + q * 3 + 2] = cc.b; }
    k++;
  }
  return {pos, col, count, tools, layers: [...lz].map((z, j) => ({z, start: segAt[lp[j]]}))};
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
