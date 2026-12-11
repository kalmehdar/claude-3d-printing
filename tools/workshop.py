"""Workshop: one page to watch, queue, preview and print on a Klipper/Moonraker printer, with the designs from this repo.

    python tools/workshop.py --printer 192.168.1.50                 serves http://<this machine>:8090
    python tools/workshop.py --printer 192.168.1.50 --bench examples/bench.json --bench ~/my-designs/bench.json --profile u1

What it serves:
    /                     the Workshop page (tools/workshop/index.html, its .css and .js beside it)
    /moonraker/<path>     the printer's Moonraker API, passed through (so the page works from a phone, and later over a VPN)
    /cam.jpg              the printer's camera still (Snapmaker U1 stock firmware: /server/files/camera/monitor.jpg)
    /bench/<n>/<path>     the designs' STLs and sources from bench n, read only
    /api/calibration      GET the recorded calibration results; POST {test, value, filament, note} records one with a photo
    /api/frames[?job=]    the layer photos printer.py watch saved, per job; /frames/<job>/<file>.jpg serves one
    /api/designs          every bench's designs with file links and real slicer numbers for --profile
    /api/slice  (POST)    {"bench": n, "id": design, "preset": "standard", "set": ["infill=30"], "upload": true, "queue": false}
                          packs the design's colour parts into a 3MF, slices it with tools/orca.py and uploads the G-code

Photo watch: with a Claude API key in ANTHROPIC_API_KEY or ~/.config/claude-3d-printing/anthropic-key (mode 600), Claude
looks at the layer photo at layer 2 and every 25 layers. It pauses the print and sends the phone alert only on spaghetti, a
part off the plate or a blob round the nozzle, when it is sure and a second fresh photo agrees; every check is logged in
photo-checks.jsonl beside it. No key, no checks.

Moonraker on many printers has no password. Run this only on a home network or behind a VPN such as Tailscale,
never on an open port. Standard library only; the page loads three.js from a CDN.
"""
import argparse
import ipaddress
import shutil
import http.server
import datetime
import collections
import json
import os
import re
import sys
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

TOOLS = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(TOOLS, "workshop")   # the page: index.html, its stylesheets and scripts (docs/workshop-ui.md)
_PAGE_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}


def page_asset(path):
    """(file, content type) for /<name>.css or /<name>.js in tools/workshop/, else None. One flat folder, no
    subpaths, so nothing outside it can be named."""
    name = path.lstrip("/")
    ext = os.path.splitext(name)[1]
    if ext not in _PAGE_TYPES or "/" in name or "\\" in name or name.startswith("."):
        return None
    f = os.path.join(PAGE, name)
    return (f, _PAGE_TYPES[ext]) if os.path.isfile(f) else None


REPO = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)

CFG = {}
BOOT = int(time.time())   # the page reloads itself when this changes (Workshop restarted; an old tab can wedge)
SERVE = {".stl", ".scad", ".3mf", ".glb", ".json", ".png", ".jpg"}   # what /bench may hand out: design files only
SLICE_SETS = {"infill": r"\d{1,3}", "walls": r"\d{1,2}", "supports": r"on|off", "prime-tower": r"on|off", "brim": r"auto_brim|outer_only|no_brim",
              "brim-width": r"\d{1,2}(\.\d{1,2})?", "flush-infill": r"on|off", "flush-objects": r"on|off", "flush-support": r"on|off",
              "layer": r"0\.(08|12|16|2|20|24|28)", "wall-speed": r"[2-9]\d|1[0-9]\d|200", "wall-accel": r"[5-9]\d\d|[1-9]\d{3}"}
# layer heights are whole Z steps on the U1 (1/75 mm): every one listed above is
SKIP = {"host", "connection", "transfer-encoding", "content-length", "keep-alive", "content-encoding"}


def root_of(bench_path):
    """Files a bench may serve: the whole repo for a bench inside it (examples point at ../hardware), else its own folder."""
    return REPO if bench_path.startswith(REPO + os.sep) else os.path.dirname(bench_path)


def bench_title(path):
    if path.startswith(REPO + os.sep):
        return "claude-3d-printing examples"
    return json.load(open(path, encoding="utf-8")).get("name") or os.path.basename(os.path.dirname(path))


def designs():
    out, label = [], CFG["profile"]
    for n, bench_path in enumerate(CFG["benches"]):
        bench = json.load(open(bench_path, encoding="utf-8"))
        base, root = os.path.dirname(bench_path), root_of(bench_path)
        stats_path = os.path.join(base, "slice-stats.json")
        every = json.load(open(stats_path, encoding="utf-8")) if os.path.exists(stats_path) else {}
        # keyed by printer name; a --profile given as a folder path falls back to the file's only printer
        stats = every.get(CFG["profile"]) or (next(iter(every.values())) if len(every) == 1 else {})
        label = stats.get("label", label)
        out += bench_designs(n, bench, base, root, stats)
    return {"benches": [bench_title(b) for b in CFG["benches"]],
            "bed": CFG["bed"], "printer_label": label, "designs": out}


def bench_designs(n, bench, base, root, stats):
    def link(p):
        full = os.path.normpath(os.path.join(base, p))
        return f"/bench/{n}/" + os.path.relpath(full, root).replace(os.sep, "/") if full.startswith(root + os.sep) else None

    out = []
    for m in bench["models"]:
        parts = [{"name": e[0], "stl": link(e[1]), "colour": e[2],
                  "printed": not (len(e) > 3 and e[3] == "not printed")} for e in m["parts"]]
        out.append({"bench": n, "id": m["id"], "name": m["name"], "for": m.get("for", ""), "material": m.get("material", ""),
                    "status": m.get("status", ""), "state": m.get("state", ""), "group": m.get("group", ""),
                    "params": m.get("params") if m.get("scad") else None,
                    "source": link(m["source"]) if m.get("source") else None, "parts": parts,
                    "slice": stats.get("designs", {}).get(m["id"])})
    return out


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-") or "print"


def upload_gcode(path, name):
    boundary = "workshop" + str(int(time.time() * 1000))
    data = open(path, "rb").read()
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(CFG["moonraker"] + "/server/files/upload", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def preset_bad(p):
    import orca
    return p is not None and p not in orca.PRESETS


def slice_design(req):
    """Returns (http status, dict). Never raises for a slicer problem: the page shows the message."""
    import make_3mf
    import orca
    try:
        bench_path = CFG["benches"][int(req.get("bench", 0))]
    except (ValueError, IndexError, TypeError):
        return 404, {"error": "no such bench"}
    d = next((m for m in json.load(open(bench_path, encoding="utf-8"))["models"] if m["id"] == req.get("id")), None)
    if not d:
        return 404, {"error": f"no design {req.get('id')!r}"}
    base = os.path.dirname(bench_path)
    if d.get("scad") and req.get("params") is not None:   # Make it yours: render this person's version first
        return make_yours(d, base, req)
    parts = [(e[0], os.path.join(base, e[1]), e[2]) for e in d["parts"] if not (len(e) > 3 and e[3] == "not printed")]
    if not parts:
        return 400, {"error": "this design has nothing to print"}
    return slice_parts(d, parts, req)


# Make it yours (Khalid, 8 Dec 2026: the family plan's "type a name, pick a colour, no design software"). A bench design
# with "scad" (its OpenSCAD file), "params" (what a person may set) and "scad_parts" (the `part` value for each entry in
# "parts", in order) is rendered with that person's values on this machine, then sliced like any design.
PARAM_TEXT = re.compile(r"^[^\W_](?:[\w .'&-]*[^\W_.])?$")   # letters and digits of any script, inner spaces . ' & -
OPENSCAD_TIMEOUT = 240


def yours_values(d, given):
    """The values to render with, each checked against the design's own params. Raises ValueError with a plain reason.
    Nothing reaches OpenSCAD but a short text of letters (any script), digits, spaces and . ' & -, or one of the
    design's own choices."""
    if not isinstance(given, dict):
        raise ValueError("params is an object of the design's settings")
    out = {}
    for prm in d.get("params", []):
        k, kind = prm["key"], prm.get("type", "text")
        v = given.get(k, prm.get("default"))
        if kind == "text":
            v = re.sub(r"\s+", " ", str(v or "")).strip()
            top = int(prm.get("max", 16))
            if not v:
                raise ValueError(f"{prm.get('label', k)}: type something")
            if len(v) > top:
                raise ValueError(f"{prm.get('label', k)}: {top} characters at most")
            if not PARAM_TEXT.match(v):
                raise ValueError(f"{prm.get('label', k)}: letters, numbers and spaces only")
        elif kind == "choice":
            allowed = [c[0] for c in prm.get("choices", [])]
            if v not in allowed:
                raise ValueError(f"{prm.get('label', k)}: one of {', '.join(c[1] for c in prm['choices'])}")
        else:
            raise ValueError(f"unknown setting type {kind!r} in the design")
        out[k] = v
    extra = set(given) - {p["key"] for p in d.get("params", [])}
    if extra:
        raise ValueError(f"this design has no setting {', '.join(sorted(extra))}")
    return out


def make_yours(d, base, req):
    """Render the design's parts with the person's values (OpenSCAD), then slice them (slice_parts). Returns
    (status, dict); never raises for a person's input."""
    exe = shutil.which("openscad")
    if not exe:
        return 422, {"error": "Make it yours needs OpenSCAD on the Workshop machine (apt install openscad)."}
    try:
        vals = yours_values(d, req.get("params"))
    except ValueError as e:
        return 400, {"error": str(e)}
    cols = req.get("colours") or [e[2] for e in d["parts"]]
    if not isinstance(cols, list) or len(cols) != len(d["parts"]) or not all(isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c) for c in cols):
        return 400, {"error": f"colours: one #rrggbb per part ({len(d['parts'])})"}
    scad = os.path.realpath(os.path.join(base, d["scad"]))
    if not scad.startswith(os.path.realpath(base) + os.sep) or not os.path.isfile(scad):
        return 404, {"error": "the design's OpenSCAD file is missing"}
    heads = loaded_heads()
    if heads and len(set(c.lower() for c in cols)) > 1 and not req.get("allow_mixed"):
        import make_3mf
        mapping, missing = make_3mf.match_heads(cols, [h["colour"] for h in heads])
        # the material family: "pla" and "pla-snapspeed" are both PLA (8 Dec: the first real run refused them)
        mats = {re.split(r"[-_ ]", str(heads[mapping[c.lower()]]["material"]).strip().upper())[0] for c in cols if c.lower() in mapping}
        if len(mats) > 1:   # PLA letters on a PETG tag (or the reverse) hardly stick to each other
            return 409, {"error": "Those colours are on heads with different materials (" + " and ".join(sorted(mats)) +
                         "). Pick two colours of the same material.", "mixed": sorted(mats)}
    work = tempfile.mkdtemp(prefix="yours-")
    try:
        parts = []
        for (label, _, _), part, colour in zip(d["parts"], d["scad_parts"], cols):
            out = os.path.join(work, safe_name(part) + ".stl")
            args = [exe, "-o", out, "-D", f"part={json.dumps(part)}"]
            for k, v in vals.items():
                args += ["-D", f"{k}={json.dumps(v, ensure_ascii=False)}"]
            try:
                run = subprocess.run(args + [scad], capture_output=True, text=True, timeout=OPENSCAD_TIMEOUT)
            except subprocess.TimeoutExpired:
                return 422, {"error": f"OpenSCAD took longer than {OPENSCAD_TIMEOUT // 60} minutes on {label}"}
            if run.returncode or not os.path.isfile(out) or os.path.getsize(out) < 100:
                return 422, {"error": f"OpenSCAD could not make {label}: " + (run.stderr.strip().splitlines() or ["no output"])[-1][:200]}
            parts.append((label, out, colour))
        words = " ".join(str(v) for k, v in vals.items() if next(p for p in d["params"] if p["key"] == k).get("type") != "choice")
        tag = re.sub(r"[^A-Za-z0-9._-]+", "-", words).strip("-")
        if words and len(tag) < len(words.replace(" ", "")) // 2:   # mostly another script (Arabic): a short stable tag instead
            import hashlib
            tag = "n" + hashlib.sha1(words.encode()).hexdigest()[:6]
        mine = dict(d, id=f"{d['id']}-{tag}" if tag else d["id"], name=f"{d['name']}: " + ", ".join(
            str(v) for k, v in vals.items() if next(p for p in d["params"] if p["key"] == k).get("type") != "choice"))
        code, res = slice_parts(mine, parts, req)
        if code == 200:
            res["made_for"] = vals
        return code, res
    finally:
        shutil.rmtree(work, ignore_errors=True)


UPLOADS = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "uploads")
MODEL_MAX = 100_000_000


def slice_upload(name, data, req):
    """Slice a model sent from the page (STL on one head, picked by colour; 3MF as the file assigns its parts).
    Saved under ~/.config/claude-3d-printing/uploads, then the same path as a bench design: never starts a print."""
    stem, ext = os.path.splitext(os.path.basename(name or ""))
    ext = ext.lower()
    if ext not in (".stl", ".3mf") or not stem:
        return 400, {"error": "send an .stl or .3mf file"}
    if not data or len(data) > MODEL_MAX:
        return 400, {"error": "the file is empty or bigger than 100 MB"}
    os.makedirs(UPLOADS, exist_ok=True)
    path = os.path.join(UPLOADS, safe_name(stem) + ext)
    with open(path, "wb") as f:
        f.write(data)
    colour = req.get("colour") or "#888888"
    if not re.fullmatch(r"#?[0-9A-Fa-f]{6}", str(colour)):
        return 400, {"error": "colour is a hex code like #1c1c1c"}
    d = {"id": safe_name(stem), "name": stem}
    return slice_parts(d, [(stem, path, "#" + str(colour).lstrip("#"))], req)


def reslice_source(file, presets, uploads=None):
    """(model path, design id, preset) for a G-code file made from a model sent from the page ("<name>-<preset>.gcode"
    from uploads/<name>.stl or .3mf), else None: what lets an old PETG job be sliced again for what is loaded now."""
    uploads = uploads or UPLOADS
    stem = re.sub(r"\.gcode$", "", os.path.basename(file or ""), flags=re.I)
    for preset in sorted(presets, key=len, reverse=True):   # "fine-text" before "fine"
        if stem.endswith("-" + preset) and len(stem) > len(preset) + 1:
            base = stem[:-len(preset) - 1]
            found = [p for p in (os.path.join(uploads, base + e) for e in (".3mf", ".stl")) if os.path.isfile(p)]
            if found:   # both kept: the one sent last made this file
                return max(found, key=os.path.getmtime), base, preset
    return None


def reslice(req):
    """Slice a file's model again with the filament loaded now; the new G-code replaces the old one of the same name."""
    import orca
    file = str(req.get("file") or "")
    if "/" in file or "\\" in file:   # it goes back on the printer under its bare name: a file in a folder would land elsewhere
        return 400, {"error": "only files at the top of the printer's storage can be sliced again"}
    try:   # never swap the G-code of a job that is waiting or running for one made for other heads
        st = _get("/printer/objects/query?print_stats", timeout=5)["status"]["print_stats"]
        queued = {j.get("filename") for j in _get("/server/job_queue/status", timeout=5).get("queued_jobs") or []}
    except (OSError, ValueError, KeyError) as e:
        return 502, {"error": f"can't check the printer first: {e}"}
    if file in queued or (st.get("state") in ("printing", "paused") and st.get("filename") == file):
        return 409, {"error": "That file is in the queue or printing; take it out of the queue first."}
    src = reslice_source(file, getattr(orca, "PRESETS", {}))
    if not src:
        return 404, {"error": "This file's model is not on the Workshop computer, so it can't be sliced again here."}
    path, base, preset = src
    colour = req.get("colour") or "#888888"
    if not re.fullmatch(r"#?[0-9A-Fa-f]{6}", str(colour)):
        return 400, {"error": "colour is a hex code like #1c1c1c"}
    sub = {"preset": preset, "upload": True, "queue": False, "allow_substitute": req.get("allow_substitute") is True,
           "glue": req.get("glue") is True, "set": []}
    return slice_parts({"id": base, "name": base}, [(base, path, "#" + str(colour).lstrip("#"))], sub)


def pale(colour):
    """White, cream, light grey: the colours a short prime stains."""
    import make_3mf
    r, g, b = make_3mf.rgb(colour)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 200


GLUE = ("PETG on the smooth plate: put a thin layer of glue stick (Pritt Stick) where the part sits, then slice again with "
        "glue=yes. Without it PETG can tear the plate's coating.")


def slice_sets(asked, orca):
    """The plain settings from SLICE_SETS, and the ones refused. OrcaSlicer's own name for one of them works too
    (flush_into_infill=1 is flush-infill=on), with 1 and 0 for on and off."""
    plain = {key: k for k, (key, _) in orca.ALIASES.items() if k in SLICE_SETS}
    sets, bad = [], []
    for s in asked:
        k, _, v = str(s).partition("=")
        k, v = plain.get(k.strip(), k.strip()), v.strip()
        if SLICE_SETS.get(k) == r"on|off":
            v = {"1": "on", "0": "off"}.get(v, v)
        if k in SLICE_SETS and re.fullmatch(SLICE_SETS[k], v):
            sets.append(f"{k}={v}")
        else:
            bad.append(str(s))
    return sets, bad


def slice_parts(d, parts, req):
    import make_3mf
    import orca
    heads, material = loaded_heads(), ""
    head_note = None
    project = len(parts) == 1 and parts[0][1].lower().endswith(".3mf")   # its own colours: orca.rehome_3mf maps them
    if heads and project:
        material = ",".join(h["material"] for h in heads)
    elif heads:   # a tool changer that reports its filament: put each colour on the head holding it
        mapping, missing = make_3mf.match_heads([c for _, _, c in parts], [h["colour"] for h in heads])
        if missing and not req.get("allow_substitute"):
            return 409, {"error": "Not loaded on any head: " + ", ".join(missing) + ". Load it, or slice anyway with the nearest colour.",
                         "missing": missing, "heads": heads}
        material = ",".join(h["material"] for h in heads)
        head_note = [{"part": label, "colour": c, "head": f"T{mapping[c.lower()]}", "loaded": heads[mapping[c.lower()]]["label"]}
                     for label, _, c in parts]
    preset = req.get("preset") or "standard"
    # only the plain settings the page offers: anything else could reach OrcaSlicer keys such as post_process.
    # Anything else is refused, not dropped: set=flush_into_infill=1 used to slice without it (8 Dec 2026).
    sets, bad = slice_sets(req.get("set") or [], orca)
    if bad:
        return 400, {"error": f"Not sliced: Workshop does not take {', '.join(bad)} (an unknown name or a value out of range). "
                     f"It takes {', '.join(SLICE_SETS)}.", "refused": bad}
    # prime 20 mm3 a head change by default (Khalid, 22 Nov); 45 when a pale part shares the plate with another colour,
    # where a short prime leaves specks of the last colour (one maker's ~50 tests, not yet proved on the U1)
    if len({c.lower() for _, _, c in parts}) > 1 and any(pale(c) for _, _, c in parts):
        sets.append("prime-volume=45")
    if preset_bad(req.get("preset")):
        return 400, {"error": "unknown preset"}
    on = plate()["plate"]
    sets.append("curr_bed_type=" + PLATES[on])   # slice for the plate that is really on
    used = {h["material"] for h in heads or [] if h.get("material")} if not head_note else \
           {heads[int(n["head"][1:])]["material"] for n in head_note}
    if on == "smooth" and not project and any("petg" in m.lower() for m in used) and not req.get("glue"):
        return 409, {"error": GLUE, "plate": on}   # a 3MF's own colours are known only after slicing: checked in _slice_into
    out = tempfile.mkdtemp(prefix="workshop-")
    try:
        return _slice_into(out, d, parts, heads, material, head_note, preset, sets, req, make_3mf, orca)
    finally:
        shutil.rmtree(out, ignore_errors=True)


def _slice_into(out, d, parts, heads, material, head_note, preset, sets, req, make_3mf, orca):
    try:
        if len(parts) == 1 and parts[0][1].lower().endswith(".3mf"):   # an uploaded 3MF keeps its own parts and heads
            p3 = parts[0][1]
        else:
            data, _ = make_3mf.build(parts, d["name"], CFG["bed"], heads=[h["colour"] for h in heads] if heads else None)
            p3 = os.path.join(out, safe_name(d["id"]) + ".3mf")
            open(p3, "wb").write(data)
        s = orca.slice_([p3], CFG["profile"], preset=preset, material=material, sets=sets, out=out,
                        heads=[h["colour"] or "" for h in heads] if heads else None,
                        substitute=bool(req.get("allow_substitute")))
    except SystemExit as e:   # orca.py and make_3mf stop with a plain message
        return 422, {"error": str(e.code), "hint": "Slicing needs OrcaSlicer (ORCA_CLI) and a printer setup "
                     f"named {CFG['profile']!r} (see tools/orca.py)."}
    if s.get("error") or not s.get("gcode"):
        return 422, {"error": s.get("error", "no G-code")}
    if heads and len(parts) == 1 and parts[0][1].lower().endswith(".3mf") and not req.get("glue") and plate()["plate"] == "smooth":
        # the heads this 3MF really uses (review, 24 Nov: every loaded head used to count); all of them when it kept its own
        # a 3MF built with parts on set heads reports no model_colours: the per-head grams say which heads print (26 Nov)
        used = ([heads[int(m["head"][1:])] for m in s.get("model_colours") or []]
                or [h for h, g in zip(heads, s.get("grams") or []) if g > 0] or heads)
        if any("petg" in (h.get("material") or "").lower() for h in used):
            return 409, {"error": GLUE, "plate": "smooth"}
    name = f"{safe_name(d['id'])}-{preset}.gcode"
    result = {"time": s["time"], "grams": s["grams"], "total_g": s["total_g"], "changes": s["changes"],
              "preset": preset, "settings": s["settings"], "file": name,
              "heads": head_note or [{"part": "model colour " + m["colour"], "colour": m["colour"], "head": m["head"]} for m in s.get("model_colours", [])] or None}
    if req.get("upload", True):
        upload_gcode(s["gcode"], name)
        result["uploaded"] = True
        if req.get("queue"):
            with moonraker("GET", "/server/job_queue/status", timeout=5) as r:
                running = json.load(r)["result"]["queue_state"] in ("ready", "loading")
            if running:   # a running queue would start it onto the last print
                result["queue_note"] = "Not queued: the queue is running. Hold it, then add."
            else:
                moonraker("POST", "/server/job_queue/job?filenames=" + urllib.request.quote(name)).read()
                result["queued"] = True
    return 200, result


def rgb_gap(a, b):
    """Distance between two colours given as hex (#rrggbb or rrggbb); unknown counts as far."""
    try:
        x, y = (bytes.fromhex(str(v).lstrip("#")[:6]) for v in (a, b))
        return sum((i - j) ** 2 for i, j in zip(x, y))
    except (ValueError, TypeError):
        return 1 << 20


def loaded_heads():
    """[{colour, material, label}] per head when the printer reports its filament (Snapmaker U1), else None.
    material is matched against the slicer setup's filament names (pla-snapspeed, petg-hf...)."""
    try:
        with moonraker("GET", "/printer/objects/query?print_task_config", timeout=5) as r:
            t = json.load(r)["result"]["status"].get("print_task_config")
    except (OSError, ValueError, KeyError):
        return None
    if not t or not t.get("filament_color_rgba"):
        return None
    import orca
    try:
        have = list(orca.materials(orca.printer_dir(CFG["profile"])))
    except SystemExit:
        have = []
    colours = {}
    for n in have:
        try:
            colours[n] = (json.load(open(os.path.join(orca.printer_dir(CFG["profile"]), f"filament-{n}.json"))).get("filament_colour") or [""])[0]
        except (OSError, ValueError, SystemExit):
            pass
    heads = []
    exist = t.get("filament_exist") or [True] * len(t["filament_color_rgba"])
    for ty, sub, c, here in zip(t.get("filament_type", []), t.get("filament_sub_type", []), t["filament_color_rgba"], exist):
        if not here:   # an empty head still reports its last colour: never send a part to it
            heads.append({"colour": None, "material": have[0] if have else "", "label": "empty"})
            continue
        plain = ("generic", "basic")   # "PLA Basic" is the type's own profile (pla), not the nearest-coloured PLA variant
        exact = f"{ty}-{sub}".lower().replace(" ", "-") if sub and sub.lower() not in plain else ty.lower()
        words = [w.lower().replace(" ", "-") for w in (sub, ty) if w and w.lower() not in plain]
        same = [n for w in words for n in have if w in n.split("-")]
        if len(same) > 1 and colours:   # one profile per colour (petg-black, petg-white...): the nearest colour to the head's
            same.sort(key=lambda n: rgb_gap(colours.get(n), c[:6]))
        pick = (exact if exact in have else None) or (same[0] if same else None) or next(
            (n for n in have if ty.lower() in n), have[0] if have else ty.lower())   # PETG generic -> petg, not petg-hf
        heads.append({"colour": "#" + c[:6].lower(), "material": pick, "label": f"{ty} {sub} #{c[:6]}".strip()})
    return heads


ADVICE = [   # printer messages seen on the U1, and what the person should do about them
    (r"failed to return to park position|malfunction after parking", "A head did not go back into its dock after a tool change, so the printer stopped it. Look at the camera and the printer's screen before resuming: plastic caught on that head or its dock keeps it from parking."),
    (r"filament runout", "A head ran out of filament, or its new spool is only parked at the feeder. Load it from the printer's screen, then cancel and restart the print."),
    (r"load_feeding.*wheel_speed|wheel_speed.*load_feeding", "The feeder could not pull the filament in while loading. Cut the end clean at an angle, check it is not tangled or caught on the spool, then load that head again from the printer's screen."),
    (r"state mismatch|unload_fail|load_fail", "A feeder is in an unexpected state. Check that head on the printer's screen."),
    (r"Probe samples exceed tolerance", "The bed probe got uneven readings, often from something on the plate. Check the bed is clear."),
    (r"auto feeding batch has not yet begun", "A feed step was sent outside a batch; harmless."),
    (r"SpoolLink: .*no spool found for card", "That head read a spool's RFID card that Spoolman has no spool for. Printing carries on; to track its grams, add the card number to that spool in Spoolman."),
    (r"PEI coated plate not positioned|plate not positioned", "The printer's camera thinks the build plate is not sitting square on the bed. "
     "When nothing is printing, lift the plate off, check nothing is under it, and put it back flat and lined up with the bed. "
     "If a print is running and its first layers look fine on the camera, it is often a false alarm: let it carry on."),
    (r"detected dirty bed|dirty bed", "The printer's camera saw marks or leftovers on the plate. Before the next print, take it off and wash it "
     "(dish soap and warm water, once it is below 40 C, never acetone), or at least wipe it and check nothing is left from the last print."),
    (r"heater .* not heating|thermal runaway|Heater .* not heating", "A heater fault: switch the printer off and check it before printing again."),
]


def queue_jumps(current, order):
    """The job ids to send to Moonraker's jump, in turn, so the queue reads `order` (Khalid, 11 Dec: "drop and adjust the
    queue"). A jump moves one job to the front, so jumping the wanted order backwards leaves it in that order. Raises
    ValueError when `order` is not exactly the jobs queued now (the page was stale): nothing is moved then."""
    if len(set(order)) != len(order) or sorted(order) != sorted(current):
        raise ValueError("the queue changed meanwhile: reload it and try again")
    return list(reversed(order))


def queue_who(jobs, lines):
    """{job_id: who} for queued jobs: the person whose "queued" (or "sliced and queued") entry for that file is nearest the
    job's time_added, within ten minutes. Adds that went straight to Moonraker (printer.py on a laptop) were never logged."""
    adds = []
    for line in lines:
        try:
            a = json.loads(line)
        except ValueError:
            continue
        if a.get("what") in ("queued", "sliced and queued") and a.get("detail"):
            for f in a["detail"].split(": ", 1)[0].split(","):   # the page may queue several files in one request
                adds.append((f.strip(), a.get("t") or 0, a.get("who") or "someone"))
    out = {}
    for j in jobs:
        near = [(abs(t - j.get("time_added", 0)), who) for f, t, who in adds if f == j.get("filename")]
        near = [x for x in near if x[0] <= 600]
        if near:
            out[j["job_id"]] = min(near)[1]
    return out


def actor(handler):
    who = re.sub(r"[^\w .'-]", "", handler.headers.get("X-Workshop-User") or "")[:24].strip()
    return who or "someone"


def update_dirs():
    """The git checkouts Workshop runs from: its own code, and the repo holding its profiles and bench."""
    out = []
    for p in [REPO, CFG.get("profile") or "", *(CFG.get("benches") or [])]:
        d = p if os.path.isdir(p) else os.path.dirname(p)
        if not d or not os.path.isdir(d):
            continue
        r = subprocess.run(["git", "-C", d, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip() not in out:
            out.append(r.stdout.strip())
    return out


def self_update():
    """Bring every checkout up to its GitHub main (fast-forward only: reviewed, merged code and nothing else).
    [{dir, branch, old, new, error}]; a checkout on another branch is left alone and said so."""
    git = lambda d, *a: subprocess.run(["git", "-C", d, *a], capture_output=True, text=True, timeout=120)
    out = []
    for d in update_dirs():
        branch, old = git(d, "branch", "--show-current").stdout.strip(), git(d, "rev-parse", "--short", "HEAD").stdout.strip()
        row = {"dir": d, "branch": branch, "old": old, "new": old}
        if branch != "main":
            row["error"] = f"on branch {branch or 'none'}, not main: left as it is"
        else:
            r = git(d, "pull", "-q", "--ff-only", "origin", "main")
            row["new"] = git(d, "rev-parse", "--short", "HEAD").stdout.strip()
            if r.returncode:
                row["error"] = (r.stderr or r.stdout).strip()[-300:]
        out.append(row)
    return out


def record(what, detail="", who="someone", via="Workshop"):
    import printer
    printer.record(what, detail, who=who, via=via)


ALERT_LOG = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "alerts.jsonl")
_alerts = []        # every warning seen, oldest first; the printer's own console only keeps a few minutes


_scanned = [0.0]   # when the console was last read for warnings
IDLE_HEAT_MIN = 30   # minutes a heater may hold a target with nothing printing before Workshop says so
_idle_heat = {}      # heater -> when its target went on while idle, or "told" once the warning went out


def idle_heat(s, now, since=_idle_heat, minutes=IDLE_HEAT_MIN):
    """Heaters holding a target while nothing prints, past the limit: [(name, target, minutes)], each once per stretch.
    Only tells: it never switches a heater off (someone may be loading filament or preheating on the printer's screen)."""
    busy = s.get("state") in ("printing", "paused")
    temps = {"bed": s.get("bed") or ""} | {("T" + (k[8:] or "0")): v for k, v in (s.get("heads") or {}).items()}
    out = []
    for name, v in temps.items():
        try:
            target = float(v.split()[0].split("/")[1])
        except (IndexError, ValueError):
            target = 0
        if busy or target <= 0:
            since.pop(name, None)
            continue
        start = since.setdefault(name, now)
        if start != "told" and now - start >= minutes * 60:
            since[name] = "told"
            out.append((name, int(target), int((now - start) // 60)))
    return out


def warn_idle_heat(s):
    import printer
    for name, target, mins in idle_heat(s, time.time()):
        text = f"{name} has been held at {target}\u00b0 for {mins} min with nothing printing"
        a = {"t": time.time(), "text": text, "advice": "If nobody is loading filament or about to print, press Heaters off on the Printer tab.", "kind": "idle_heat"}
        _alerts.append(a)
        try:
            with open(ALERT_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(a) + "\n")
        except OSError:
            pass
        record(f"warned: {text}", who="Workshop")
        printer.push("Heater left on", text + ". " + a["advice"], "warn", click=CFG.get("url"))


BED_NUDGE_H = 2      # hours a finished part may sit on the bed before Workshop reminds the phones
_bed_told = set()    # bed records (their time) already nudged about


def london_time(t):
    """The time at home: the Workshop box runs on UTC, an hour behind London in summer."""
    import datetime
    try:
        import zoneinfo
        return datetime.datetime.fromtimestamp(t, zoneinfo.ZoneInfo("Europe/London"))
    except Exception:   # no time-zone data on the box: its own clock
        return datetime.datetime.fromtimestamp(t)


def london_hour(t):
    return london_time(t).hour


def bed_nudge(b, now, told=_bed_told, hours=BED_NUDGE_H):
    """A reminder when a part has sat on the bed for hours (29 Nov: turbo-granny sat there from 23:02 into the morning and
    nobody could print). Once per part, and only between 08:00 and 22:00 so a late finish is not a push in the night."""
    t = b.get("t") or 0
    if b.get("state") != "part waiting" or t in told or now - t < hours * 3600 or not 8 <= london_hour(now) < 22:
        return None
    told.add(t)
    name = (b.get("file") or "A print").removesuffix(".gcode")
    return f"{name} has been on the bed for {int((now - t) // 3600)} h. Take it off and tap \"I took it off\" so the next print can start."


def warn_bed_waiting():
    import printer
    b = bed()
    if b.get("t") and morning_sent()[1] == b.get("t"):   # the morning summary already said this part is on the bed
        return
    text = bed_nudge(b, time.time())
    if text:
        record("reminded: part still on the bed", who="Workshop")
        printer.push("Part still on the bed", text, "info", click=CFG.get("url"))


MORNING = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "morning.txt")   # the date it last went out (a restart must not send it twice)


def morning_lines(b, maint, heads, queue, low_g=None):
    """What needs a person this morning, one line each; empty when nothing does (then no push at all)."""
    low_g = LOW_G if low_g is None else low_g
    out = []
    if b.get("state") == "part waiting":
        name = re.sub(r"\.gcode$", "", b.get("file") or "A print")
        out.append(f'{name} is still on the bed: take it off and tap "I took it off".')
    due = [m["what"].split(":")[0] for m in maint if m.get("due")]
    if due:
        out.append("Maintenance due: " + "; ".join(due) + ".")
    low = [f'{h} {v.get("spool", "")} about {max(0, v.get("start_g", 0) - v.get("used_g", 0)):.0f} g' for h, v in sorted(heads.items())
           if v.get("start_g", 0) - v.get("used_g", 0) < low_g]
    if low:
        out.append("Running low: " + "; ".join(low) + ".")
    if queue:
        out.append(f'{len(queue)} job{"s" if len(queue) > 1 else ""} waiting in the queue: {queue[0]["filename"]}' + (" and more." if len(queue) > 1 else "."))
    return out


def needs_now(b):
    """morning_lines with the queue and maintenance read now; a slow or odd printer answer just leaves its line out."""
    try:
        queue = [j for j in _get("/server/job_queue/status", timeout=5).get("queued_jobs") or [] if j.get("filename")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        queue = []
    try:
        maint = maintenance()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        maint = []
    heads = {h: v for h, v in spools().items() if isinstance(v, dict)}
    return morning_lines(b, maint, heads, queue)


REMIND = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "remind.json")   # [{job_id, file, at, who}]


def reminders(data=None):
    """Start reminders for queued jobs; data saves. A reminder never starts anything: it moves the job to the front
    and tells the phones it is ready, so a person checks the bed and presses Start (Khalid, 30 Nov: "push, then one tap")."""
    if data is not None:
        os.makedirs(os.path.dirname(REMIND), exist_ok=True)
        with open(REMIND + ".part", "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(REMIND + ".part", REMIND)
        return data
    try:
        d = json.load(open(REMIND, encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


_remind_lock = __import__("threading").Lock()   # the page and the watcher both change remind.json


def due_reminders(rows, now, busy, queued_ids):
    """(fire, keep): at most one reminder (the earliest due) whose job is still queued, while the printer and its queue
    are free; ones for jobs that left the queue are dropped; the rest wait."""
    live = [x for x in rows if x.get("job_id") in queued_ids]
    due = sorted((x for x in live if x.get("at", 0) <= now), key=lambda x: x.get("at", 0))
    fire = due[:1] if due and not busy else []
    return fire, [x for x in live if x not in fire]


def fire_reminders(now=None):
    import printer
    now = time.time() if now is None else now
    rows = reminders()
    if not rows or min(x.get("at", 0) for x in rows) > now:   # nothing due: no printer calls
        return []
    st = _get("/printer/objects/query?print_stats", timeout=5)["status"]["print_stats"].get("state")
    q = _get("/server/job_queue/status", timeout=5)
    queued = q.get("queued_jobs") or []
    busy = st in ("printing", "paused") or q.get("queue_state") in ("ready", "loading")   # a running queue picks its own next job
    with _remind_lock:   # re-read: the page may have added or cancelled one meanwhile
        fire, _ = due_reminders(reminders(), now, busy, {j.get("job_id") for j in queued})
        if not fire:
            reminders([x for x in reminders() if x.get("job_id") in {j.get("job_id") for j in queued}])
            return []
        x = fire[0]
        try:   # to the front, so Start queue starts this one; it never starts here
            with moonraker("POST", "/server/job_queue/jump?job_id=" + urllib.parse.quote(x["job_id"]), timeout=10) as r:
                r.read()
        except OSError as e:   # keep it and try again next pass: an alert for the wrong job is worse than a late one
            print("reminder jump failed:", e, flush=True)
            return []
        reminders([y for y in reminders() if y.get("job_id") != x["job_id"] and y.get("job_id") in {j.get("job_id") for j in queued}])   # saved before the alert: a restart now means no alert, never two
    file = next((j.get("filename") for j in queued if j.get("job_id") == x["job_id"]), "") or x.get("file") or ""
    name = re.sub(r"\.gcode$", "", file or "A job")
    record("reminded: ready to start", file, who="Workshop")
    printer.push(f"{name} is ready to start", f"Asked for by {x.get('who') or 'someone'}. Check the bed is empty, then press Start queue in Workshop.",
                 "info", click=(CFG.get("url") or "").rstrip("/") + "/#queue" if CFG.get("url") else None)
    return [x]


def morning_sent():
    """(date, bed record time) of the last morning summary, from MORNING."""
    try:
        parts = open(MORNING, encoding="utf-8").read().split()
        return parts[0], float(parts[1]) if len(parts) > 1 else 0.0
    except (OSError, ValueError, IndexError):
        return "", 0.0


def morning_summary(now=None):
    """Once a day, the first watcher pass from 08:00 London time: one push listing what needs a person, or nothing."""
    import printer
    now = time.time() if now is None else now
    home = london_time(now)
    today = home.date().isoformat()
    if home.hour < 8 or morning_sent()[0] == today:
        return None
    b = bed()
    # the date goes down before the push (a failing push must not repeat every pass), with the bed record it mentioned,
    # so the 2-hour bed reminder stays quiet about that part even after a restart
    os.makedirs(os.path.dirname(MORNING), exist_ok=True)
    with open(MORNING, "w", encoding="utf-8") as f:
        f.write(f'{today} {(b.get("t") or 0) if b.get("state") == "part waiting" else 0}')
    lines = needs_now(b)
    if not lines:
        return None
    record("morning summary: " + " ".join(lines), who="Workshop")
    printer.push("Workshop this morning", "\n".join(lines), "info", click=CFG.get("url"))
    return lines


WEEKLY = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "weekly.txt")   # the date the last recap went out


def family_lines(reqs, week, now, prices=None):
    """The family part of the Sunday recap (Khalid, 8 Dec 2026): what was made for whom, what is still waiting, and
    roughly what the week's filament cost. reqs are requests_() rows; week the week's print rows."""
    out = []
    since = now - 7 * 86400
    made = [q for q in reqs if q.get("state") == "done" and (q.get("t_state") or 0) >= since]
    if made:
        out.append("Made for the family: " + "; ".join(f"{q['what']} for {q['who']}" for q in made[:8]) + ".")
    asked = [q for q in reqs if (q.get("t") or 0) >= since]
    waiting = [q for q in reqs if q.get("state") in ("open", "taken")]
    if asked or waiting:
        out.append(f"{len(asked)} asked for this week" + (f", {len(waiting)} still waiting" if waiting else "") + ".")
    grams = sum(x.get("total_g") or 0 for x in week)
    prices = filament_prices(CFG.get("register")) if prices is None else prices
    per_kg = [v for v in (prices or {}).values() if isinstance(v, (int, float)) and v > 0]
    if grams and per_kg:
        out.append(f"Filament this week cost about £{grams / 1000 * sum(per_kg) / len(per_kg):.2f}.")
    return out


def week_lines(rows, now, reqs=None):
    """The Sunday recap from history() rows started in the 7 days before now: prints by result, hours, grams, who, why;
    with reqs (requests_() rows), the family's lines too."""
    import insights
    done = [r for r in rows if (r.get("start") or 0) >= now - 7 * 86400 and r.get("result") != "printing"]
    week = [r for r in done if not r.get("drying")]
    dried = collections.Counter()   # material -> hours the bed dried spools (a drying run is not a print)
    for r in done:
        if r.get("drying") and (r.get("duration_s") or 0) >= insights.MIN_DRY_S:
            dried[dry_material(r.get("file"))] += r["duration_s"] / 3600
    dry_line = ["Dried " + ", ".join(f"{m} {round(h, 1):g} h" for m, h in dried.most_common()) + "."] if dried else []
    fam = family_lines(reqs, week, now) if reqs is not None else []
    if not week:
        return dry_line + fam
    by = collections.Counter(r["result"] for r in week)
    out = [f'{len(week)} print{"s" if len(week) != 1 else ""}: ' + ", ".join(f"{n} {w}" for w, n in
           (("finished", by["done"]), ("cancelled", by["cancelled"]), ("failed", by["error"])) if n) + "."]
    hours, grams = sum(r.get("printing_s") or 0 for r in week) / 3600, sum(r.get("total_g") or 0 for r in week)
    out.append(f"{hours:.1f} h printing" + (f", about {grams:.0f} g of filament." if grams else "."))
    who = collections.Counter(r.get("who") or "someone outside Workshop" for r in week)
    out.append("Started by " + " · ".join(f"{w} {n}" for w, n in who.most_common()))   # a bare "not via Workshop 3" read as nothing (1 Dec)
    why = collections.Counter(r["why"] for r in week if r.get("why"))
    if why:
        out.append("What went wrong: " + ", ".join(f"{w} ({n})" if n > 1 else w for w, n in why.most_common()) + ".")
    return out + dry_line + fam


def weekly_recap(now=None):
    """Once a week, the first watcher pass from Sunday 19:00 London time: one push about the week's prints, or nothing."""
    import printer
    now = time.time() if now is None else now
    home = london_time(now)
    today = home.date().isoformat()
    if home.weekday() != 6 or home.hour < 19:
        return None
    try:
        if open(WEEKLY, encoding="utf-8").read().strip() == today:
            return None
    except OSError:
        pass
    os.makedirs(os.path.dirname(WEEKLY), exist_ok=True)   # down before the push: a failing push must not repeat every pass
    write_atomic(WEEKLY, today)
    lines = week_lines(history(200), now, requests_())
    if not lines:
        return None
    record("weekly recap: " + " ".join(lines), who="Workshop")
    printer.push("Workshop this week", "\n".join(lines), "info", click=CFG.get("url"))
    return lines


def scan_alerts():
    """Copy new warnings and errors from the printer's console into the alert history (kept on disk)."""
    _scanned[0] = time.time()
    with moonraker("GET", "/server/gcode_store?count=1000", timeout=10) as r:
        store = json.load(r)["result"]["gcode_store"]
    seen = {(int(a["t"] // 60), a["text"]) for a in _alerts}   # the same message within a minute counts once
    for g in store:
        m = g["message"]
        if g["type"] != "response" or not (m.startswith("!!") or "// !!" in m or m.lower().startswith("error")):
            continue
        if re.search(r"(park|pick) extruder\d* !!!", m):   # the U1's tool-change chatter, not a warning
            continue
        text = re.sub(r"^(// )?!! ?", "", m).replace("raw msg:", " ").strip()[:200]
        if (int(g["time"] // 60), text) in seen:
            continue
        a = {"t": g["time"], "text": text, "advice": next((adv for pat, adv in ADVICE if re.search(pat, m, re.I)), "")}
        _alerts.append(a)
        seen.add((int(a["t"] // 60), text))
        try:
            with open(ALERT_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(a) + "\n")
        except OSError:
            pass


def alerts(limit=12):
    """The alert history, newest first. The watcher thread reads the printer's console every 20 s; a page asks only when
    that is over 10 s old, instead of fetching 1000 console lines from the printer on every page's 10 s poll."""
    try:
        if time.time() - _scanned[0] > 10:
            scan_alerts()
    except (OSError, ValueError, KeyError):
        pass
    # older entries were saved before their advice was written: fill it in from the table as they are served
    return [a if a.get("advice") else {**a, "advice": advice_for(a.get("text", ""))} for a in _alerts[::-1][:limit]]


def advice_for(text):
    return next((adv for pat, adv in ADVICE if re.search(pat, text or "", re.I)), "")


def watch_alerts():
    try:
        for x in open(ALERT_LOG, encoding="utf-8").read().splitlines()[-200:]:
            try:
                _alerts.append(json.loads(x))
            except ValueError:
                pass   # a half-written line from a crash
    except OSError:
        pass
    import printer
    printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
    import threading
    printer.load_conf()
    last, was, pruned, prev = None, None, 0, None
    checked, watcher = {}, None   # photo watch: last block checked per file, the running check
    head, head_check = None, False   # a check at the first layer after each head change (ooze, missed starts)
    forget_z()   # the printer may have been used while Workshop was down
    while True:
        try:
            scan_alerts()
        except Exception as e:   # this thread also takes the photos and timelapses: it must never die
            print("alert scan failed:", e, flush=True)
        remember_z()   # the bed's last known Z, so it can come up to the camera later without homing
        try:   # a photo per layer while printing, whoever started the job (the page's Layer photos card)
            s = printer.status()
            warn_idle_heat(s)
            if (prev in ("printing", "paused")) != (s["state"] in ("printing", "paused")):
                forget_z()   # a print started (the bed goes where it needs) or ended (PRINT_END or a cancel moves it, motors off)
            if prev and s["state"] != prev:
                alert_change(prev, s, was)
            if prev is None:
                bed_after_restart(s)
            if s["state"] in ("complete", "cancelled", "error", "standby") and _WATCH_PAUSED:
                watch_paused(None, drop=True)   # no run is going: a pause left from a restart mid-pause can't gate the next one
            prev = s["state"]
            try:   # printing or not: 08:00 is 08:00
                morning_summary()
            except Exception as e:
                print("morning summary failed:", e, flush=True)
            try:
                weekly_recap()
            except Exception as e:
                print("weekly recap failed:", e, flush=True)
            try:   # start reminders: never a start, only the queue order and a push
                fire_reminders()
            except Exception as e:
                print("start reminders failed:", e, flush=True)
            if s["state"] not in ("printing", "paused"):
                try:   # its own guard: a fault here must not skip the photos and alerts below
                    warn_bed_waiting()
                except Exception as e:
                    print("bed reminder failed:", e, flush=True)
            if s["state"] == "printing" and s.get("active_head") and head and s["active_head"] != head:
                head_check = True
            head = s.get("active_head") if s["state"] == "printing" else None
            if s["state"] == "printing" and s["layer"] and (s["file"], s["layer"]) != last:
                f = printer.layer_photo(s["file"], s["layer"].split("/")[0])
                last = (s["file"], s["layer"])
                was = os.path.dirname(f)
                n = int(s["layer"].split("/")[0] or 0)
                run = os.path.dirname(f)
                if run not in checked:
                    checked[run] = checked_block(s["file"], run)
                due = (n == 2 and checked[run] < 0) or (n > 2 and n // PHOTO_EVERY > checked[run])
                if (due or head_check) and api_key() and not (watcher and watcher.is_alive()):
                    first = checked[run] < 0   # the first look at this print carries the first-layer plan, whatever layer it lands on
                    checked[run] = max(checked[run], n // PHOTO_EVERY)
                    watcher = threading.Thread(target=photo_watch, args=(s["file"], n, f, first, head_check and not due), daemon=True)
                    watcher.start()
                    head_check = False
            if was and s["state"] in ("complete", "cancelled", "error", "standby"):
                # the print ended: a timelapse of its photos, in the background (Khalid, 21 Nov 2026: one per print)
                threading.Thread(target=make_timelapse, args=(was,), daemon=True).start()
                checked.pop(was, None); _LAST_OK.pop(was, None); watch_paused(was, drop=True); head_check = False   # the run is over: nothing carries into the next
                was = None
        except Exception as e:
            print("layer photo failed:", e, flush=True)
        if time.time() - pruned > 3600:
            try:
                for d in printer.prune_photos(30):
                    print("removed photos older than 30 days:", d, flush=True)
            except Exception as e:
                print("photo prune failed:", e, flush=True)
            pruned = time.time()
            try:
                daily_printer_check()
            except Exception as e:   # never take the watcher down over a backup
                print("daily printer check failed:", e, flush=True)
        time.sleep(20)


_unloading = []


import threading as _threading
_unload_lock = _threading.Lock()
_look_slots = _threading.BoundedSemaphore(2)
# multipart upload fields Workshop never sends and refuses in any quoting: print (Moonraker starts the file the moment it
# lands) and root (a form field root=config would write printer.cfg; the address's ?root= is checked separately)
# An allowlist (#54 review: name*=utf-8''print and folded headers got past a denylist): every part header is one plain
# line naming the part "file", which is all the page sends.
UPLOAD_PART = re.compile(rb'(?im)^content-disposition:([^\r\n]*(?:\r?\n[ \t][^\r\n]*)*)')


def upload_ok(body):
    heads = UPLOAD_PART.findall(body or b"")
    def one_file_part(h):   # one line, no name*=, parameters only name (exactly once, "file") and filename
        keys = [k.lower() for k in re.findall(rb';\s*([^=;\s]+)\s*=', h)]
        return (b"\n" not in h and b"*" not in h and keys.count(b"name") == 1 and set(keys) <= {b"name", b"filename"}
                and re.search(rb';\s*name="file"\s*(;|$)', h))
    # two name parameters: Moonraker's parser keeps the first, Tornado the last (#54 review: name="print"; name="file")
    return bool(heads) and all(one_file_part(h) for h in heads)


def start_unload(head, action="unload"):
    """Run printer.unload or printer.load (the U1's own feeder batch protocol) in a thread; a few minutes per head.
    False if one is running (load and unload share the lock: one feeder job at a time)."""
    import printer
    printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]

    def go():
        try:
            getattr(printer, action)(head if head.lower() == "all" else "T" + head.upper().lstrip("T"))
        except SystemExit as e:
            sys.stderr.write(f"{action} {head}: {e}\n")

    with _unload_lock:   # two people pressing Unload at once start one unload
        if _unloading and _unloading[0].is_alive():
            return False
        t = _threading.Thread(target=go, daemon=True)
        _unloading[:] = [t]
        t.start()
    return True


PARKED = re.compile(r"T([0-3]) not loaded into the head \(preload_finish\)")
LOADING = re.compile(r"T[0-3] not loaded into the head \(load_\w+\)")
START_AFTER_LOAD = 240   # s Workshop keeps trying the start after the load ("auto feeding batch is in progress" for a while, 8 Dec)
START_RETRY = 5          # s between those tries
_start_job = {}          # the one load-then-start job: state loading / waiting / started / failed, file, heads, message
FEED_STEP = {"load_homing": "homing", "load_feeding": "feeding", "load_extruding": "extruding", "load_flushing": "flushing",
             "preload_finish": "heating", "load_finish": "loaded"}


def parked_heads(problems, printer):
    """The heads to load before a start, when every problem heads_not_loaded found is a head whose spool is parked at its
    feeder (preload_finish) and none is soft filament (the U1 only loads that from its screen). [] when anything else is
    wrong (an empty head, a cold bed), so that refusal stands as it is."""
    found = [PARKED.fullmatch(x) for x in problems]
    if not problems or not all(found):
        return []
    heads = sorted({int(m.group(1)) for m in found})
    soft = printer.query("print_task_config")["print_task_config"].get("filament_soft") or []
    return [] if any(i < len(soft) and soft[i] for i in heads) else heads


def head_words(heads):
    """[3] -> "head 4", [1, 3] -> "heads 2 and 4": Khalid counts heads 1 to 4, the firmware T0 to T3."""
    n = [str(i + 1) for i in heads]
    return "head " + n[0] if len(n) == 1 else "heads " + ", ".join(n[:-1]) + " and " + n[-1]


def moonraker_error(e):
    """Moonraker's own words from an HTTPError ({"error": {"message": ...}}), else the status line."""
    try:
        err = json.loads(e.read() or b"{}").get("error")
        return (err.get("message") if isinstance(err, dict) else err) or str(e)
    except (ValueError, AttributeError, OSError):
        return str(e)


def start_job_running():
    return _start_job.get("state") in ("loading", "waiting")


def start_after_load(path, fname, heads, who):
    """Load the parked heads a file uses (printer.load, one feed batch), then start it: the start goes through guard()
    again, every check, and is tried until the printer stops answering "auto feeding batch is in progress" (it does for
    a while after the batch ends), at most START_AFTER_LOAD s. A load that fails or leaves a head unloaded starts
    nothing. Runs in the feeder slot /api/load uses, so nobody loads or unloads meanwhile. False if the slot is taken."""
    import printer
    printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
    words = head_words(heads)

    def fail(msg):
        _start_job.update(state="failed", message=msg, ended=time.time())
        record("did not start", f"{fname}: {msg}", who=who)

    def start_once():
        """(None, False) once started, else (why not, worth another try: the printer is still finishing its feed batch)."""
        h = Handler.__new__(Handler)
        h.command, h._body, h.headers = "POST", b"", {"X-Workshop-User": who}
        why = h.guard(path)
        if why:   # a head between load states is worth another look; anything else (bed, queue, an empty head) is not
            return why, all(LOADING.fullmatch(x) for x in why.split("; "))
        if path.startswith("/server/job_queue/start"):
            code, res = h.start_queued()
            if code == 200:
                if res.get("warning"):
                    _start_job["warning"] = res["warning"]
                return None, False
            return res["error"], "auto feeding batch" in res["error"].lower()
        try:
            moonraker("POST", path, timeout=30).read()
        except urllib.error.HTTPError as e:
            msg = moonraker_error(e)
            return msg, "auto feeding batch" in msg.lower()
        except OSError as e:
            return f"printer unreachable: {e}", False
        record("started", fname, who=who)
        return None, False

    def go():
        try:
            printer.load(",".join(f"T{i}" for i in heads))
            left = [i for i in heads if printer.channel_state(i) != "load_finish"]
            if left:
                return fail(f"{head_words(left)} did not load (the feeder says {printer.channel_state(left[0])}): "
                            "nothing was started. Check the printer")
            _start_job.update(state="waiting", message=f"Loaded {words}; starting {fname} once the printer finishes its feed routine")
            end = time.time() + START_AFTER_LOAD
            while True:
                why, again = start_once()
                if why is None:
                    return _start_job.update(state="started", message=f"Loaded {words} and started {fname}", ended=time.time())
                if not again:
                    return fail(f"loaded {words} but did not start: {why}")
                if time.time() >= end:
                    return fail(f"loaded {words} but the printer still refused the start after {START_AFTER_LOAD} s ({why}): "
                                "nothing was started. Start it again")
                time.sleep(START_RETRY)
        except SystemExit as e:   # printer.load says why in a SystemExit (a job started, a feed step timed out)
            fail(f"loading {words} failed: {e}. Nothing was started")
        except Exception as e:   # never leave the job saying "loading" forever
            fail(f"loading {words} went wrong: {e}. Nothing was started")

    with _unload_lock:   # the same slot as Load and Unload: one feeder job at a time
        if (_unloading and _unloading[0].is_alive()) or start_job_running():
            return False
        _start_job.clear()
        _start_job.update(state="loading", file=fname, heads=[f"T{i}" for i in heads], who=who, began=time.time(),
                          message=f"Loading {words}, then starting {fname}")
        t = _threading.Thread(target=go, daemon=True)
        _unloading[:] = [t]
        t.start()
    return True


def start_status():
    """The load-then-start job for the page and Claude, with each loading head's feed step while it loads."""
    job = dict(_start_job) or {"state": "none"}
    if job.get("state") == "loading":
        import printer
        printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
        try:
            steps = {h: printer.channel_state(int(h[1])) for h in job["heads"]}
            job["steps"] = steps
            job["message"] += " (" + ", ".join(f"head {int(h[1]) + 1}: {FEED_STEP.get(st, st)}" for h, st in steps.items()) + ")"
        except Exception:   # the message without the steps is still right
            pass
    return job


_last_wake = [0.0]


def is_drying(file, meta=None):
    """A filament drying run, not a print: a dry-... file name, or slicer metadata with a run time but no filament and
    no object (30 Nov: dry-petg-65c-6h heats the bed for 6 h with spools on it). Nothing is printed, so no photo,
    no Claude look, no doctor, no spool use; the spools still sit on the bed afterwards."""
    meta = meta or {}
    if meta.get("filament_total") or meta.get("filament_weight_total"):
        return False   # it uses filament: a print, even one named dry-box-lid
    if re.match(r"(?i)dry(ing)?[-_ ]", os.path.basename(file or "")):
        return True
    return bool(meta.get("estimated_time")) and not meta.get("object_height")


def dry_material(file):
    """What a drying run dried, from its dry-<material>-... name (PETG for dry-petg-65c-6h); "filament" when it doesn't say."""
    m = re.match(r"(?i)dry(?:ing)?[-_ ]([a-z]+)", os.path.basename(file or ""))
    return m.group(1).upper() if m else "filament"


DRY_TEMPS = {"PLA": 55, "PETG": 65}   # bed °C with the spools on it (Khalid, 30 Nov)
DRY_HOURS = range(2, 9)   # 2 to 8 h, so nobody leaves the bed hot for half a day by accident (Khalid, 30 Nov)
_dry_lock = _threading.Lock()


def dry_name(material, hours):
    """The drying run's file name: dry-<material>-<temp>c-<hours>h.gcode, which is_drying and the T0 dried buttons read."""
    material = str(material or "").upper()
    if material not in DRY_TEMPS:
        raise ValueError("material is one of: " + ", ".join(DRY_TEMPS))
    if isinstance(hours, bool) or not (isinstance(hours, int) or (isinstance(hours, str) and hours.isdigit())):
        raise ValueError("hours is a whole number")   # not true, not 4.9
    hours = int(hours)
    if hours not in DRY_HOURS:
        raise ValueError(f"hours is {DRY_HOURS.start} to {DRY_HOURS.stop - 1}")
    return f"dry-{material.lower()}-{DRY_TEMPS[material]}c-{hours}h.gcode", DRY_TEMPS[material], hours


def dry_gcode(material, hours):
    """A filament drying run: the bed heats to the material's drying temperature, holds it for the hours given and turns
    off. No homing, no movement, no extrusion, so the spools can sit on the plate. One "layer" a minute keeps the
    printer's progress and time left right, the same shape as the dry-petg-65c-6h file Khalid's printer already runs."""
    name, temp, hours = dry_name(material, hours)
    mins = hours * 60
    out = ["; HEADER_BLOCK_START",
           # no slicer made this: the OrcaSlicer line is only so Moonraker reads the run's time and layers. No date, so the
           # same run is the same bytes every time
           "; generated by OrcaSlicer 2.3.5 on Workshop (a drying run, no slicer used)",
           f"; total layer number: {mins}", "; max_z_height: 0.00",
           f"; Workshop drying run: {material.upper()}, bed {temp} C for {hours} h", "; HEADER_BLOCK_END", "",
           "; No movement and no extrusion: nothing here homes, probes or changes heads.", "",
           "; EXECUTABLE_BLOCK_START", f"M73 P0 R{mins}", f"SET_PRINT_STATS_INFO TOTAL_LAYER={mins} CURRENT_LAYER=0",
           "SET_LED LED=cavity_led WHITE=1.0", f"M140 S{temp}", f"M190 S{temp}", ""]
    for m in range(mins):
        out += [";LAYER_CHANGE", f"SET_PRINT_STATS_INFO TOTAL_LAYER={mins} CURRENT_LAYER={m + 1}",
                f"M73 P{m * 100 // mins} R{mins - m}", "G4 P30000", "G4 P30000", ""]
    out += ["M73 P100 R0", "M140 S0", "SET_LED LED=cavity_led WHITE=0.0", f"SET_PRINT_STATS_INFO TOTAL_LAYER={mins} CURRENT_LAYER={mins}",
            "; EXECUTABLE_BLOCK_END", "", "; filament used [g] = 0.00, 0.00, 0.00, 0.00",
            "; total filament used [g] = 0.00", f"; total layers count = {mins}",
            f"; estimated printing time (normal mode) = {hours}h 0m 0s", "; estimated first layer printing time (normal mode) = 0s", ""]
    return name, "\n".join(out)


_doctored = set()   # (file, run folder, message) the print doctor has already looked at after a printer pause


def alert_change(prev, s, folder=None):
    """Phone push (ntfy, if set in printer.json) when a print pauses, finishes or stops, whoever started it."""
    import printer
    f = s.get("file") or "the print"
    took = f'{s["printing_min"] // 60:.0f} h {s["printing_min"] % 60:.0f} min, {s["filament_used_m"]} m of filament' if s.get("printing_min") else ""
    meta = None
    if s["state"] in ("complete", "cancelled", "error") and prev in ("printing", "paused"):
        try:
            with moonraker("GET", "/server/files/metadata?filename=" + urllib.parse.quote(s.get("file") or ""), timeout=10) as r:
                meta = json.load(r)["result"]
        except (OSError, ValueError, KeyError) as e:
            print("print metadata for the alert failed:", e, flush=True)
    c = print_cost(meta, split_use((s.get("filament_used_m") or 0) * 1000, meta)) if meta else 0
    if c:
        took = (took + ", " if took else "") + f"about £{c:.2f}"   # the print's cost on the phone (Khalid, 23 Nov)
    dry = is_drying(s.get("file"), meta)
    msg = {"complete": (f"Drying finished: {f}", "Let the spools cool, then take them off the bed and tap \"I took it off\".", "good"),
           "cancelled": (f"Drying stopped: {f}", "Take the spools off the bed when they are cool.", "info")}.get(s["state"]) if dry else None
    msg = msg or {"paused": (f"Print paused: {f}", (s.get("message") or "Check the printer before resuming.").strip(), "warn"),
           "complete": (f"Print finished: {f}", f"Took {took}. Let the bed cool before taking it off." if took else "Let the bed cool before taking it off.", "good"),
           "cancelled": (f"Print cancelled: {f}", took and f"After {took}.", "bad"),
           "error": (f"Printer error: {f}", (s.get("message") or "Look at the printer.").strip(), "bad")}.get(s["state"])
    if msg and prev in ("printing", "paused"):
        printer.push(*msg, click=CFG.get("url"))
        if s["state"] in ("complete", "cancelled", "error"):   # a part (or what's left of one) now sits on the bed
            bed("part waiting", who="", file=s.get("file") or "")
        key = (s.get("file"), folder, s.get("message"))
        if s["state"] == "paused" and prev == "printing" and s.get("file") and s.get("message") and key not in _doctored:
            # once per pause reason per run: the U1 may keep print_stats.exception after a RESUME, so a later pause by a
            # person (or the photo watch) in the same run would otherwise read as the printer pausing itself again
            _doctored.add(key)
            # the printer paused itself (its spaghetti detector, a runout, a head that failed to park): Claude reads the
            # layer photos and a fresh picture and pushes the likely cause and what to change. A person's pause, a pause
            # at a layer and the photo watch's own pause carry no message, so they never land here (the watch calls the
            # doctor itself). API, not the subscription: it runs with nobody in the loop (Khalid, 24 Nov).
            import threading
            threading.Thread(target=print_doctor, args=(s["file"], "the printer paused it itself (" + s["message"] + "); it is still paused. The last picture is the camera right now. "
                                                                "Say in next_step whether it looks safe to continue or should be cancelled"), kwargs={"now": True}, daemon=True).start()
        if s["state"] in ("complete", "cancelled", "error"):   # the run is over: a reprint of this file starts fresh
            # (the key's folder is None before the first layer photo, so without this a reprint's pause could be skipped)
            for k in [k for k in _doctored if k[0] == s.get("file")]:
                _doctored.discard(k)
        # what went wrong, while the photos are fresh; not after a cancel before anything printed (24 Nov: two cancels
        # during heating each cost a Claude call and a phone push diagnosing an empty plate)
        printed = (s.get("printing_min") or 0) >= 1 or (s.get("filament_used_m") or 0) >= 0.2
        if s.get("file") and not dry and (s["state"] == "error" or (s["state"] == "cancelled" and printed)):
            import threading
            threading.Thread(target=print_doctor, args=(s["file"], "the print " + ("stopped with an error: " + (s.get("message") or "") if s["state"] == "error" else "was cancelled")), daemon=True).start()
        if s["state"] == "complete" and not dry:   # Claude looks at what came out (Khalid, 22 Nov: Claude does the jobs without being asked)
            import threading
            def lift_then_look(f=s.get("file") or ""):
                try:
                    if lift_after_print(f):   # the bed is up at the camera: keep a photo of the part for the gallery
                        gallery_snap(f)
                except (OSError, ValueError, KeyError) as e:
                    print("bed lift or gallery photo after the print failed:", e, flush=True)
                finish_look(f)
                try:
                    bed_down_after_print(f)   # photos taken: bed all the way down for taking the part off (Khalid, 11 Dec)
                except (OSError, ValueError, KeyError) as e:
                    print("bed down after the print failed:", e, flush=True)
            threading.Thread(target=lift_then_look, daemon=True).start()
        if s["state"] in ("complete", "cancelled", "error") and not dry:   # what it really used comes off the spools
            try:
                if meta is None:
                    raise OSError("no metadata for " + str(s.get("file")))
                use = take_off_spools(s.get("file"), (s.get("filament_used_m") or 0) * 1000, meta)
                log_print(s, meta, use, folder)
            except (OSError, ValueError, KeyError) as e:
                print("spool update or print log failed:", e, flush=True)
    elif s["state"] == "printing" and prev not in ("printing", "paused"):
        bed("printing", who="", file=f)
    if s["state"] == "printing" and prev == "paused":
        printer.push(f"Print resumed: {f}", "", "info", click=CFG.get("url"))


def print_cost(meta, use, prices=None):
    """£ for a print: each head's measured grams at its material's register price. 0.0 when no price is known."""
    types = str(meta.get("filament_type") or "").split(";")
    prices = filament_prices(CFG.get("register")) if prices is None else prices
    return sum(g * prices.get((types[int(h[1:])] if int(h[1:]) < len(types) else "").upper(), 0) / 1000 for h, g in use.items())


def filament_prices(path):
    """{material: price per kg} from a filament register (a markdown table with a Material column and a price in pounds,
    like the Almehdar repo's registers/filament.md). Rows without a price (to order, from the receipt) are skipped; the
    first priced row per material wins. Empty when no register is set."""
    out = {}
    try:
        rows = [[c.strip() for c in l.strip().strip("|").split("|")] for l in open(path, encoding="utf-8") if l.lstrip().startswith("|")]
    except (OSError, TypeError):
        return out
    if not rows:
        return out
    head = [h.lower() for h in rows[0]]
    if "material" not in head:
        return out
    mi = head.index("material")
    pi = next((i for i, h in enumerate(head) if "price" in h), None)
    for r in rows[2:]:
        if pi is None or len(r) <= max(mi, pi):
            continue
        m = re.search(r"£\s*(\d+(?:\.\d+)?)", r[pi])
        if m and r[mi]:
            out.setdefault(r[mi].upper(), float(m.group(1)))
    return out


def filament_link(path, name):
    """The register's Link (a product page to reorder from) for the spool named: the first row whose Spool words (brackets
    left out) and Colour words all appear in the name. None when there is no register, no Link column or no match."""
    try:
        rows = [[c.strip() for c in l.strip().strip("|").split("|")] for l in open(path, encoding="utf-8") if l.lstrip().startswith("|")]
    except (OSError, TypeError):
        return None
    if not rows or not name:
        return None
    head = [h.lower() for h in rows[0]]
    if "link" not in head or "spool" not in head:
        return None
    li, si, ci = head.index("link"), head.index("spool"), head.index("colour") if "colour" in head else None
    have = set(re.findall(r"\w+", name.lower()))
    for r in rows[2:]:
        if len(r) <= li or not r[li].startswith("https://"):
            continue
        want = re.findall(r"\w+", re.sub(r"\(.*?\)", "", r[si]).lower()) + (re.findall(r"\w+", r[ci].lower()) if ci is not None and len(r) > ci else [])
        if want and all(w in have for w in want):
            return r[li]
    return None


CAL_LOG = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "calibration.jsonl")
CAL_PHOTOS = os.path.join(os.path.dirname(CAL_LOG), "calibration")
CAL_TESTS = {   # test -> the slicer profile key its result belongs in (skills/print-calibration)
    "temperature": "nozzle_temperature", "max-flow": "filament_max_volumetric_speed", "pressure-advance": "pressure_advance",
    "flow-ratio": "filament_flow_ratio", "retraction": "filament_retraction_length", "other": ""}


CAL_PLANS = os.path.join(os.path.dirname(CAL_LOG), "calibration-tests.json")   # file -> the plan caltest.build made for it
PROFILE_KEYS = {"pressure-advance": {"pressure_advance": "{v}", "enable_pressure_advance": "1"},
                "flow-ratio": {"filament_flow_ratio": "{v}"},
                "temperature": {"nozzle_temperature": "{v}", "nozzle_temperature_initial_layer": "{v}"}}


def cal_plans():
    try:
        return json.load(open(CAL_PLANS, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def profile_file(material):
    import orca
    path = os.path.join(orca.printer_dir(CFG["profile"]), f"filament-{material}.json")
    if not re.fullmatch(r"[\w.-]+", material or "") or not os.path.isfile(path):
        raise ValueError(f"no filament profile {material!r} in the slicer setup")
    return path


def profile_value(material, key):
    v = json.load(open(profile_file(material), encoding="utf-8")).get(key)
    return (v[0] if isinstance(v, list) else v) if v not in (None, [], "") else None


def cal_test(req, who):
    """One-tap calibration test (tools/caltest.py) for one head: built, sliced for that head's filament, the per-piece
    settings put in, uploaded. Never starts it. The plan is kept so the person's answer ('piece 6') becomes a value."""
    import caltest
    import orca
    test = str(req.get("test", ""))
    if test not in caltest.TESTS:
        return 400, {"error": "test is " + ", ".join(caltest.TESTS)}
    try:
        head = int(req.get("head", -1))
    except (TypeError, ValueError):
        head = -1
    heads = loaded_heads()
    if not heads or not 0 <= head < len(heads) or not heads[head].get("colour"):
        return 409, {"error": "pick a head that has filament in it (T0 to T3)"}
    mat = heads[head]["material"]
    cur = profile_value(mat, caltest.TESTS[test]["key"])
    if cur is None:
        return 409, {"error": f"the {mat} profile has no {caltest.TESTS[test]['key']} to start from"}
    kw = {k: float(req[k]) for k in ("start", "step") if req.get(k) not in (None, "")}
    if req.get("count"):
        kw["count"] = int(req["count"])
    try:
        data, plan = caltest.build(test, head, cur, bed=CFG.get("bed", 270), **kw)
    except ValueError as e:
        return 400, {"error": str(e)}
    on = plate()["plate"]
    if on == "smooth" and "petg" in mat and not req.get("glue"):
        return 409, {"error": "PETG on the smooth plate: put a thin layer of glue stick down, then make it again with glue=yes.", "plate": on}
    out = tempfile.mkdtemp(prefix="workshop-cal-")
    try:
        p3 = os.path.join(out, "cal.3mf")
        open(p3, "wb").write(data)
        try:
            s = orca.slice_([p3], CFG["profile"], preset="standard", material=",".join(h["material"] for h in heads),
                            sets=caltest.TESTS[test]["sets"] + ["curr_bed_type=" + PLATES[on]], out=out)
        except SystemExit as e:
            return 422, {"error": str(e.code)}
        if s.get("error") or not s.get("gcode"):
            return 422, {"error": s.get("error", "no G-code")}
        try:
            g = caltest.patch(open(s["gcode"], encoding="utf-8", errors="replace").read(), plan)
        except ValueError as e:
            return 422, {"error": str(e)}
        name = f"cal-{test}-T{head}-{safe_name(mat)}.gcode"
        gp = os.path.join(out, name)
        open(gp, "w", encoding="utf-8").write(g)
        upload_gcode(gp, name)
    finally:
        shutil.rmtree(out, ignore_errors=True)
    plan.update(material=mat, file=name, t=time.time(), who=who, time=s["time"], grams=s["total_g"])
    plans = cal_plans()
    plans[name] = plan
    os.makedirs(os.path.dirname(CAL_PLANS), exist_ok=True)
    json.dump(plans, open(CAL_PLANS + ".part", "w", encoding="utf-8"), indent=1)
    os.replace(CAL_PLANS + ".part", CAL_PLANS)
    record(f"made calibration test: {test} on T{head} ({mat})", name, who=who)
    return 200, plan


def save_to_profile(test, material, value, who):
    """A calibration answer as a profile change waiting for a pull request. Workshop never writes a profile: on alm-01
    they are the Almehdar repo's workshop/profiles, and an edit there drifts from git and can block the next pull
    (independent review, 24 Nov 2026: failing open on a git error was a P0). The change goes through the
    almehdar-workshop MCP's workshop_profile, or by hand on a laptop's own setup."""
    keys = PROFILE_KEYS.get(test)
    if not keys:
        raise ValueError("only pressure-advance, flow-ratio and temperature go into the profile from here")
    float(value)   # a number, or ValueError
    profile_file(material)   # the profile exists
    want = {k: v.format(v=value) for k, v in keys.items()}
    record(f"profile change waiting: {material} " + ", ".join(f"{k} -> {v}" for k, v in want.items()), test, who=who)
    return {"pending_git": True, "material": material, **want,
            "next": f"workshop_profile filament={material} with these values opens the pull request; Workshop slices with it once merged and pulled"}


def calibration(entry=None, who="?"):
    """Calibration results, newest first; with entry, record one (and a camera photo of the test print) first."""
    if entry is not None:
        test, value = str(entry.get("test", "")), str(entry.get("value", "")).strip()[:40]
        plan = cal_plans().get(str(entry.get("file", ""))) if entry.get("file") else None
        if entry.get("file") and not plan:
            raise ValueError("no calibration test with that file name")
        if plan:   # the person names the best piece; its value comes from the plan
            import caltest
            test, value = plan["test"], caltest.answer(plan, entry.get("piece", 0))
            entry.setdefault("filament", plan["material"])
            entry["note"] = (f"piece {int(entry.get('piece'))} of {plan['file']}; " + str(entry.get("note") or "")).strip("; ")
        if test not in CAL_TESTS:
            raise ValueError("test is one of " + ", ".join(CAL_TESTS))
        if not value:
            raise ValueError("give the value you picked")
        row = {"t": time.time(), "who": who, "test": test, "key": CAL_TESTS[test], "value": value,
               "filament": str(entry.get("filament", "")).strip()[:60], "note": str(entry.get("note", "")).strip()[:300]}
        import printer
        printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
        try:
            os.makedirs(CAL_PHOTOS, exist_ok=True)   # kept apart from layer photos: never pruned, never listed as a print
            name = time.strftime("%Y%m%d-%H%M%S") + "-" + test + ".jpg"
            printer.snap(os.path.join(CAL_PHOTOS, name))
            row["photo"] = "/calibration-photo/" + name
        except (OSError, ValueError):
            pass   # a result without a photo is still a result
        if entry.get("save"):   # into the slicing profile, so the next slice uses it
            row["saved"] = save_to_profile(test, plan["material"] if plan else str(entry.get("material", "")), value, who)
        os.makedirs(os.path.dirname(CAL_LOG), exist_ok=True)
        with open(CAL_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        record(f"calibration: {test} = {value}", row["filament"], who=who)
    out = []
    try:
        for x in open(CAL_LOG, encoding="utf-8").read().splitlines()[::-1]:
            try:
                out.append(json.loads(x))
            except ValueError:
                pass
    except OSError:
        pass
    return out


# ---------- photo watch: Claude looks at layer photos while nobody is watching (Khalid, 21 Nov 2026) ----------
API_KEY_FILE = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "anthropic-key")
PHOTO_LOG = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "photo-checks.jsonl")
PHOTO_MODEL = "claude-opus-5-5"
PHOTO_EVERY = 10          # layers between checks, after the first-layer check at layer 2 (25 until 22 Nov: Khalid, use the credit)
PAUSE_ON = {"spaghetti", "detached", "nozzle_blob"}   # clear failures only; cosmetic faults never pause a print
PHOTO_PROMPT = """This is a photo from the camera inside a Snapmaker U1 3D printer, taken during a print at layer {layer}.
The camera sits low at the front, at bed level: it sees the build plate edge-on and the white tool head above it. Glare,
reflections, the dark textured plate, parked tool heads at the back and motion blur are normal.

Decide whether the print has clearly failed in a way that gets worse if it keeps going:
- spaghetti: loose tangles or strands of plastic where the part should be, or extruding into the air
- detached: the part has come off the plate, moved, or been knocked over
- nozzle_blob: a lump of plastic stuck around the nozzle or the tool head
Anything else (stringing, rough surfaces, a small blob on the plate, things you cannot see clearly) is not a failure.

Say pause only when you are sure from what you can see. When unsure or the view is unclear, say ok and lower confidence."""
PHOTO_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "problem", "confidence", "reason"],
                "properties": {"verdict": {"type": "string", "enum": ["ok", "pause"]},
                               "problem": {"type": "string", "enum": ["none", "spaghetti", "detached", "nozzle_blob", "other"]},
                               "confidence": {"type": "number"}, "reason": {"type": "string"}}}


# The family's monthly Claude budget (Khalid, 8 Dec 2026: $100 of the shared $500, capped in code). Every call is written
# to a ledger with its tokens; past the cap Workshop makes no more calls until the 1st (the photo watch and the print
# doctor skip quietly, the page says so). Prices per million tokens (input, output), as the lab's ledger prices them.
API_LEDGER_DIR = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "api-spend")
API_PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.1, 0.5)}


class BudgetReached(OSError):
    pass


def api_ledger_file(month=None):
    return os.path.join(API_LEDGER_DIR, (month or time.strftime("%Y-%m")) + ".jsonl")


def api_cost(model, tin, tout):
    pin, pout = API_PRICES.get(model, (10.0, 50.0))   # an unknown model is priced high, never free
    return ((tin or 0) * pin + (tout or 0) * pout) / 1e6


def api_spend(month=None):
    """{"usd", "calls", "by_job": {job: usd}} for a month (this one by default), from the ledger."""
    out = {"usd": 0.0, "calls": 0, "by_job": {}}
    try:
        lines = open(api_ledger_file(month), encoding="utf-8").read().splitlines()
    except OSError:
        return out
    for x in lines:
        try:
            d = json.loads(x)
        except ValueError:
            continue
        c = api_cost(d.get("model"), d.get("in"), d.get("out"))
        out["usd"] += c
        out["calls"] += 1
        out["by_job"][d.get("job") or "?"] = out["by_job"].get(d.get("job") or "?", 0.0) + c
    out["usd"] = round(out["usd"], 4)
    out["by_job"] = {k: round(v, 4) for k, v in out["by_job"].items()}
    return out


def api_budget_check():
    """Raises BudgetReached once this month's ledger is at the cap (--api-cap / WORKSHOP_API_CAP; none set: no cap)."""
    cap = CFG.get("api_cap")
    if cap:
        spent = api_spend()["usd"]
        if spent >= cap:
            raise BudgetReached(f"the monthly Claude budget is used (${spent:.2f} of ${cap:g}); checks resume on the 1st")


def api_record(job, model, usage):
    try:
        os.makedirs(API_LEDGER_DIR, exist_ok=True)
        with open(api_ledger_file(), "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.time(), "job": job, "model": model, "in": (usage or {}).get("input_tokens") or 0,
                                "out": (usage or {}).get("output_tokens") or 0}) + "\n")
    except OSError:
        pass


def api_keys():
    """Claude API keys for automated work, in order: ANTHROPIC_API_KEY, then anthropic-key, anthropic-key-2 ... beside it,
    each a file only this user can read (one readable by others is skipped, never used). Never logged or shown."""
    keys = [os.environ.get("ANTHROPIC_API_KEY", "").strip()]
    for f in [API_KEY_FILE] + [f"{API_KEY_FILE}-{n}" for n in range(2, 6)]:
        try:
            if os.name == "nt" or not os.stat(f).st_mode & 0o077:   # Windows reports 0o666 whatever the ACL says; the profile folder is per user
                text = open(f, encoding="utf-8").read().strip()   # the bare key, or put-key's ANTHROPIC_API_KEY=... line
                keys.append(text.split("=", 1)[1].strip() if text.startswith("ANTHROPIC_API_KEY=") else text)
        except OSError:
            pass
    return [k for k in dict.fromkeys(keys) if k]


def api_key():
    return (api_keys() or [None])[0]


BEFORE_TEXT = """
The first picture is the same camera at layer {before}, when the watch last looked and found nothing wrong; the second is now.
Compare them part by part. Parts only grow taller between the two. A part that stood in the first picture and is now
missing, shorter, tipped over, moved, or lying elsewhere on the plate has come off: that is detached, even if the rest
looks fine. Loose strands that were not there before, round a part that changed, count as spaghetti."""
PARTS_TEXT = """
The slicer placed {n} separate parts on this plate: {names}. Count what you can see against that."""
HEAD_CHANGE_TEXT = """
A tool head change happened just before this photo. Also look for a blob or string of the previous colour left on the part,
or a line that did not start; only a clear failure counts, as above."""
FIRST_LAYER_TEXT = """
The second picture is a top-down drawing of what the slicer planned for the first layer (blue lines, front edge at the
bottom, 50 mm grid). Compare it with the photo: is there plastic on the plate where the plan has it, and has anything
been dragged, lifted or left out? A first layer is thin and the camera sees it edge-on, so only call detached when a part
or line has clearly lifted, moved or is missing; anything you cannot see clearly is ok with lower confidence."""


def ask_claude(content, schema, effort="low", max_tokens=4000, job="workshop"):
    """One Claude API call with structured output; returns the parsed JSON plus usage. Next key on 401/403/429/529.
    Raises OSError (no answer, or BudgetReached) or ValueError (no verdict). Every answered call goes in the ledger."""
    keys = api_keys()
    if not keys:
        raise ValueError("no API key")
    api_budget_check()
    body = {"model": PHOTO_MODEL, "max_tokens": max_tokens, "fallbacks": "default",
            "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            "messages": [{"role": "user", "content": content}]}
    res, last = None, None
    for n, key in enumerate(keys, 1):
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(), method="POST", headers={
            "Content-Type": "application/json", "x-api-key": key, "anthropic-version": "2026-10-21",
            "anthropic-beta": "server-side-fallback-2026-07-01"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                res = json.load(r)
            break
        except urllib.error.HTTPError as e:   # never echo the request: it carries the key
            last = f"Claude API HTTP {e.code} on key {n}"
            if e.code not in (401, 403, 429, 529):
                break
    if res is None:
        raise OSError(last or "Claude API: no answer")
    api_record(job, PHOTO_MODEL, res.get("usage"))
    if res.get("stop_reason") != "end_turn":
        raise ValueError(f"no answer (stop_reason {res.get('stop_reason')})")
    v = json.loads(next(b["text"] for b in res["content"] if b.get("type") == "text"))
    v["usage"] = {k: res.get("usage", {}).get(k) for k in ("input_tokens", "output_tokens")}
    return v


def look_at_photo(jpg, layer, plan=None, prompt=None, schema=None, before=None):
    """One Claude API call: {verdict, problem, confidence, reason} for a camera frame, or raises OSError/ValueError.
    plan: PNG bytes of the first layer's planned paths (the first-layer check), sent as a second picture.
    prompt and schema replace the in-print check (the finished-print look uses its own).
    before: (jpg, layer) of the last frame the watch passed, sent first so a part that snapped or fell off between checks
    shows as a change (22 Nov 2026: a single photo at layer 61 was judged fine with a snapped pillar lying on the plate)."""
    import base64
    keys = api_keys()
    if not keys:
        raise ValueError("no API key")
    api_budget_check()
    body = {"model": PHOTO_MODEL, "max_tokens": 2000, "fallbacks": "default",
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": schema or PHOTO_SCHEMA}},
            "messages": [{"role": "user", "content": [
                *([{"type": "text", "text": f"Earlier, layer {before[1]}:"},
                   {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(open(before[0], "rb").read()).decode()}},
                   {"type": "text", "text": f"Now, layer {layer}:"}] if before else []),
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(open(jpg, "rb").read()).decode()}},
                *([{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(plan).decode()}}] if plan else []),
                {"type": "text", "text": prompt or PHOTO_PROMPT.format(layer=layer) + (FIRST_LAYER_TEXT if plan else "")}]}]}
    res, last = None, None
    for n, key in enumerate(keys, 1):   # the next key only when this one is refused, rate-limited or the API is overloaded
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(), method="POST", headers={
            "Content-Type": "application/json", "x-api-key": key, "anthropic-version": "2026-10-21",
            "anthropic-beta": "server-side-fallback-2026-07-01"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                res = json.load(r)
            break
        except urllib.error.HTTPError as e:   # never echo the request: it carries the key
            last = f"Claude API HTTP {e.code} on key {n}"
            if e.code not in (401, 403, 429, 529):
                break
    if res is None:
        raise OSError(last or "Claude API: no answer")
    api_record("photo-watch", PHOTO_MODEL, res.get("usage"))
    if res.get("stop_reason") != "end_turn":
        raise ValueError(f"no verdict (stop_reason {res.get('stop_reason')})")
    text = next(b["text"] for b in res["content"] if b.get("type") == "text")
    v = json.loads(text)
    v["usage"] = {k: res.get("usage", {}).get(k) for k in ("input_tokens", "output_tokens")}
    return v


FINISH_PROMPT = """This photo is from the camera inside a Snapmaker U1 3D printer, taken at the last layer of the print {file}, as it finished.
The camera sits low at the front, at bed level, so it sees the part from the side; glare, the dark textured plate, parked
tool heads and the white tool head are normal. Judge only what you can see of the finished part:
- quality: good (you can see the part and nothing is wrong), flaws (it finished but shows faults), failed (spaghetti,
  a fallen or half-printed part, a large mess) or unclear (you cannot see enough of the part to judge it)
- flaws: any of stringing, warping (corners lifted), layer_shift, blobs, poor_bridging (sagging overhangs or bridges),
  incomplete, other; empty when good
- reason: one or two plain sentences on what you see
- advice: one sentence on what to change next time (a slicer setting, a check, or nothing)
When you cannot see enough of the part to judge it, say unclear, never good: good tells the family the part is fine."""
FINISH_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["quality", "flaws", "reason", "advice"],
                 "properties": {"quality": {"type": "string", "enum": ["good", "flaws", "failed", "unclear"]},
                                "flaws": {"type": "array", "items": {"type": "string", "enum": ["stringing", "warping", "layer_shift", "blobs",
                                                                                                "poor_bridging", "incomplete", "other"]}},
                                "reason": {"type": "string"}, "advice": {"type": "string"}}}


def last_layer_photo(file, frames=None):
    """The highest-layer photo of this file's newest print run (<stem>-<job id>), taken while the part was still in view:
    after a print the U1 drops the bed, so a fresh photo misses the part. None when there is none."""
    import printer
    root = frames or printer.FRAMES
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.splitext(os.path.basename(file or "job"))[0]).lstrip(".") or "job"
    try:
        runs = [d for d in os.listdir(root) if re.fullmatch(re.escape(stem) + r"-[0-9A-Fa-f]+", d)]   # Moonraker job ids are hex (00000A)
    except OSError:
        return None
    for d in sorted(runs, key=lambda d: int(d.rsplit("-", 1)[1], 16), reverse=True):
        shots = [(int(m.group(1)), f) for f in os.listdir(os.path.join(root, d)) if (m := re.search(r"-layer(\d+)\.jpg$", f))]
        if shots:
            return os.path.join(root, d, max(shots)[1])
    return None


def finish_look(file, wait=20):
    """After a print finishes: one fresh photo, Claude's verdict on the part, logged beside the photo checks, in the activity
    feed and on the phone. Read-only: it never moves, heats or starts anything."""
    import printer
    if not api_key():
        return None
    time.sleep(wait)   # the last layer's photo lands first
    photo = last_layer_photo(file)
    row = {"t": time.time(), "file": file, "final": True, "photo": photo}
    try:
        if not photo:   # no layer photos for this run: a fresh one, which may miss the part once the bed has dropped
            folder = os.path.join(os.path.dirname(PHOTO_LOG), "finished")
            os.makedirs(folder, exist_ok=True)
            photo = row["photo"] = os.path.join(folder, time.strftime("%Y%m%d-%H%M%S-") + re.sub(r"[^\w.-]", "_", os.path.basename(file or "print")) + ".jpg")
            printer.snap(photo)
        v = look_at_photo(photo, None, prompt=FINISH_PROMPT.format(file=os.path.basename(file or "the print")), schema=FINISH_SCHEMA)
        row.update(v)
        flaws = ", ".join(f.replace("_", " ") for f in v["flaws"])
        record(f"looked at the finished print: {v['quality']}" + (f" ({flaws})" if flaws else ""), file, who="photo watch")
        if v["quality"] in ("flaws", "failed"):   # unclear is the camera's limit, not a fault: no doctor
            print_doctor(file, f"the finished part looked {v['quality']}" + (f" ({flaws})" if flaws else "") + f": {v['reason']}")
        printer.push(f"Claude's look: {v['quality']}" + (f", {flaws}" if flaws else ""), f"{os.path.basename(file or '')}. {v['reason']} {v['advice']}".strip(),
                     {"good": "good", "flaws": "warn", "failed": "bad"}.get(v["quality"], "info"), click=CFG.get("url"))
        try:
            ready_to_collect(file, v)
        except (OSError, ValueError, KeyError) as e:
            row["ready_error"] = str(e)[:120]
    except (OSError, ValueError, KeyError, StopIteration) as e:
        row["error"] = "finished-print look: " + str(e)[:180]
    with open(PHOTO_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return row


DOCTOR = os.path.join(os.path.dirname(PHOTO_LOG), "doctor")
DOCTOR_KEYS = ("layer_height", "nozzle_temperature", "bed_temperature", "outer_wall_speed", "inner_wall_speed", "travel_speed",
               "retraction_length", "retraction_speed", "z_hop", "z_hop_types", "wipe", "reduce_crossing_wall", "wall_loops",
               "sparse_infill_density", "sparse_infill_pattern", "prime_volume", "fan_max_speed", "fan_min_speed",
               "slow_down_layer_time", "enable_support", "brim_type", "filament_type", "filament_max_volumetric_speed",
               "pressure_advance", "seam_position", "first_layer_height", "first_layer_speed", "wall_sequence",
               "seam_slope_type", "overhang_fan_speed", "outer_wall_acceleration", "default_acceleration", "ironing_type",
               "resolution", "slice_closing_radius", "top_bottom_infill_wall_overlap", "z_offset")
DOCTOR_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["diagnosis", "causes", "changes", "next_step"],
                 "properties": {"diagnosis": {"type": "string"},
                                "causes": {"type": "array", "items": {"type": "string"}},
                                "changes": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                            "required": ["setting", "now", "suggested", "why"],
                                            "properties": {"setting": {"type": "string"}, "now": {"type": "string"},
                                                           "suggested": {"type": "string"}, "why": {"type": "string"}}}},
                                "next_step": {"type": "string"}}}
DOCTOR_PROMPT = """You are diagnosing a 3D print on a Snapmaker U1 (four tool heads, PETG and PLA, OrcaSlicer). What happened: {reason}.
The pictures are the print's layer photos in order, oldest first, from a low camera at bed level (glare, the dark textured
plate and parked heads are normal). Below are the slicer settings it used and the photo watch's notes.

Say plainly what went wrong and why, list the likely causes most likely first, and suggest at most four slicer setting
changes using the exact setting names given (now and suggested values). Only suggest a change the evidence supports; if the
photos do not show the fault clearly, say so and suggest a check instead. next_step is one sentence: what to print or check
next.

Known causes to weigh against the evidence (from makers' tested videos and this printer's own failures, 22 Nov 2026):
- Stringing on PETG: wet filament first, then too hot, then retraction. A popping sound a few seconds after retraction
  means too much retraction (air drawn in), which gives blobs and pinholes. Direct drive rarely needs over 1.5 mm.
- Gashes or dragged lines where a feature joins the main part: PETG sticking to the nozzle; lower the temperature
  before lowering speed. Pressure advance does not cure it.
- PETG fused hard to the plate or tearing the plate: die swell; a small positive Z offset (0.05 to 0.1 mm) cures it.
- A line round the outer wall exactly where a big flat layer (lid, floor, ironing) starts: shrink of the big layer
  pulling the walls; chamfer the edge, print walls inner-outer-inner, keep speeds even. Longer layer times make it worse.
- A thin part snapping at one height: a cold, weak layer where the printer spent minutes on something else at that
  height (ironing, a big top layer, a long tool change), then the nozzle knocked it. Seen on this U1 at 3 mm on 22 Nov.
- Fine vertical lines evenly spaced about 2 mm apart: belt pitch (belt tension); irregular ones that change with
  speed: stepper resonance. Slower can be worse. Input shaper does not fix either.
- Dark bands on translucent PETG walls at regular spacing: infill showing through and cooling unevenly (gyroid turning).
- Seam blobs or a zip on round parts: scarf seam; on corners an aligned or back seam hides better.
- One head misaligned after the printer was moved, or after a nozzle swap: rerun nozzle offset calibration and the mesh.
- Dirty-contact warnings or failed pickups: pogo pins and steel connectors need cleaning; dust is the usual cause.
- Small parts knocked off mid-print, then others in a domino: add a brim to small parts.

Slicer settings:
{settings}

Photo watch notes (newest last):
{notes}"""


def print_doctor(file, reason, photos=8, now=False):
    """After a pause, failure or flawed finish: Claude reads the print's layer photos and its slicer settings and suggests
    what to change. Saved to ~/.config/claude-3d-printing/doctor/, in the activity feed and on the phone. Read-only: it
    changes no setting and touches nothing on the printer. now=True adds a fresh camera picture last (after a pause the
    newest layer photo can be from before the problem). Returns the report, or None."""
    import base64
    import printer
    if not api_key() or not file:
        return None
    try:   # what people said went wrong the last times this file stopped: a pattern the photos alone can't show
        said = past_reasons(file)
        if said:
            reason += "; earlier stops of this same file, as people described them: " + ", ".join(f"{w} ({n}x)" for w, n in said.most_common())
    except Exception:
        pass
    shots = []
    last = last_layer_photo(file)
    if last:
        folder = os.path.dirname(last)
        layered = sorted(((int(m.group(1)), os.path.join(folder, f)) for f in os.listdir(folder)
                          if (m := re.search(r"-layer(\d+)\.jpg$", f))))
        step = max(1, len(layered) // photos)
        shots = [p for _, p in layered[::step]][-photos:]
    snapdir = None
    if now:
        try:
            snapdir = tempfile.mkdtemp(prefix="doctor-")
            snap = os.path.join(snapdir, "now.jpg")
            printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
            printer.snap(snap)
            shots = shots[-(photos - 1):] + [snap]
        except (OSError, ValueError, KeyError):
            pass   # the layer photos alone still help
    try:
        tail = printer.fetch("/server/files/gcodes/" + urllib.parse.quote(file), tail=120_000).decode("utf-8", "replace")
        settings = "\n".join(l[2:] for l in tail.splitlines() if l.startswith("; ") and l[2:].split(" = ")[0] in DOCTOR_KEYS)
    except OSError as e:
        settings = f"(could not read the G-code: {e})"
    notes = []
    try:
        for x in open(PHOTO_LOG, encoding="utf-8").read().splitlines()[-60:]:
            d = json.loads(x)
            if d.get("file") == file and (d.get("reason") or d.get("error")):
                notes.append(f'layer {d.get("layer")}: {d.get("verdict") or d.get("quality") or "error"} {d.get("problem") or ""} {d.get("reason") or d.get("error")}'.strip())
    except (OSError, ValueError):
        pass
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(open(p, "rb").read()).decode()}} for p in shots]
    if snapdir:   # the picture is in content now: no folder left behind per pause
        shutil.rmtree(snapdir, ignore_errors=True)
    content.append({"type": "text", "text": DOCTOR_PROMPT.format(reason=reason, settings=settings or "(none found)", notes="\n".join(notes[-12:]) or "(none)")})
    row = {"t": time.time(), "file": file, "reason": reason, "photos": [os.path.basename(p) for p in shots]}
    try:
        row.update(ask_claude(content, DOCTOR_SCHEMA, effort="medium", job="print-doctor"))
        record("print doctor: " + row["diagnosis"][:120], file, who="Claude")
        printer.push("Print doctor: " + os.path.basename(file), row["diagnosis"][:300] + (" Try: " + "; ".join(f'{c["setting"]} {c["now"]} to {c["suggested"]}' for c in row["changes"][:3]) if row["changes"] else ""),
                     "warn", click=CFG.get("url"))
    except (OSError, ValueError, KeyError, StopIteration) as e:
        row["error"] = str(e)[:200]
    os.makedirs(DOCTOR, exist_ok=True)
    with open(os.path.join(DOCTOR, time.strftime("%Y%m%d-%H%M%S-") + safe_name(os.path.basename(file)) + ".json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    return row


def checked_block(file, run=None):
    """The highest block already checked for this print run, from the log, so a Workshop restart does not check again.
    run: the run's photo folder; a reprint of the same file is a new run and starts fresh (22 Nov 2026 review)."""
    best = -1
    try:
        for x in open(PHOTO_LOG, encoding="utf-8").read().splitlines()[-200:]:
            try:
                d = json.loads(x)
                if d.get("file") == file and d.get("layer") is not None and (run is None or os.path.dirname(d.get("photo") or "") == run):
                    best = max(best, int(d["layer"]) // PHOTO_EVERY)
            except (ValueError, TypeError):
                pass
    except OSError:
        pass
    return best


_LAST_OK = {}   # run folder -> (photo, layer) the watch last passed: the "before" picture for its next look
# run folder -> (problem, layer) of the watch's last pause. It only checks while the print runs, so a later finding
# means a person looked and resumed (/api/control insists on person_checked): the same problem then warns, every time,
# instead of pausing again for REPAUSE_GAP layers
# (24 Nov 2026: a tangle on the prime tower paused the hoodie at 419 and again at 421, the figure itself fine).
# ponytail: in memory, a Workshop restart forgets it and the watch may pause once more
# Kept on disk (round review, 25 Nov: a restart forgot it and with it the resume check). Each entry also says whether a
# person has answered that pause; only an unanswered one makes a resume need person_checked.
WATCH_PAUSED_FILE = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "watch-paused.json")
def _load_watch_paused(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
        return {str(k): tuple(v) for k, v in d.items() if isinstance(v, list) and len(v) == 3}
    except Exception:   # missing or damaged: start empty rather than stop Workshop starting
        return {}


_WATCH_PAUSED = _load_watch_paused(WATCH_PAUSED_FILE)
_watch_lock = _threading.Lock()
REPAUSE_GAP = 50


def watch_paused(run, entry=None, drop=False):
    """Set (problem, layer, answered) for a run, or drop it; saved at once."""
    with _watch_lock:
        if drop is True and run is None:
            _WATCH_PAUSED.clear()
        elif drop:
            _WATCH_PAUSED.pop(run, None)
        elif entry is not None:
            _WATCH_PAUSED[run] = tuple(entry)
        try:
            os.makedirs(os.path.dirname(WATCH_PAUSED_FILE), exist_ok=True)
            tmp = f"{WATCH_PAUSED_FILE}.{os.getpid()}.{_threading.get_ident()}.part"
            with open(tmp, "w") as f:
                json.dump(_WATCH_PAUSED, f)
            os.replace(tmp, WATCH_PAUSED_FILE)
        except OSError as e:
            print("watch pause not saved:", e, flush=True)
WATCH_WORD = {"spaghetti": "spaghetti", "detached": "the part has come off the plate", "nozzle_blob": "a blob round the nozzle"}


def photo_watch(file, layer, photo, first=None, head_change=False):
    """Check a layer photo; pause only on a clear failure that a second, fresh photo confirms. Logs every check."""
    import printer
    def log(row):
        os.makedirs(os.path.dirname(PHOTO_LOG), exist_ok=True)
        with open(PHOTO_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "file": file, "layer": layer, **row}) + "\n")
    plan = None
    if first if first is not None else layer <= 2:   # the first-layer check: what the slicer planned for layer 1 goes beside the photo
        try:
            plan = layer1_png(file)
        except Exception as e:
            log({"error": "no first-layer plan: " + str(e)[:150]})
    before = _LAST_OK.get(os.path.dirname(photo))   # this run only: a reprint never compares with the last run
    extra = BEFORE_TEXT.format(before=before[1]) if before else ""
    try:
        names = [o["name"] for o in parts()["objects"]]
        if len(names) > 1:
            extra += PARTS_TEXT.format(n=len(names), names=", ".join(names)[:600])
    except Exception:   # the check still runs without the parts list
        pass
    try:
        prompt = PHOTO_PROMPT.format(layer=layer) + extra + (FIRST_LAYER_TEXT if plan else "") + (HEAD_CHANGE_TEXT if head_change else "")
        v = look_at_photo(photo, layer, plan, prompt=prompt, before=before)
        log({"photo": photo, "first_layer": bool(plan), "head_change": head_change, **v})
        sure = 0.8 if before else 0.85   # a change against a frame that passed is firmer evidence than one photo alone
        if not (v["verdict"] == "pause" and v["problem"] in PAUSE_ON and v["confidence"] >= sure):
            if v["verdict"] == "ok" and v["problem"] == "none":
                _LAST_OK[os.path.dirname(photo)] = (photo, layer)
            return
        run = os.path.dirname(photo)
        was = _WATCH_PAUSED.get(run)
        if was and was[0] == v["problem"] and layer - was[1] < REPAUSE_GAP:
            # not paused again, but every such finding reaches a person (review 24 Nov: once only let a worse failure of
            # the same kind go quiet); if neither phone nor Discord takes it, the watch pauses as before
            what = WATCH_WORD[v["problem"]]
            if printer.notify(f"Still seeing {what}, not pausing again",
                      f"{os.path.basename(file)} at layer {layer}. {v['reason']} A person resumed after this at layer {was[1]}, "
                      f"so the watch keeps printing until layer {was[1] + REPAUSE_GAP}. Cancel from Workshop if it gets worse.",
                      "warn", click=CFG.get("url")):
                log({"not_paused": f"a person resumed after the same finding at layer {was[1]}"})
                if not was[2]:
                    watch_paused(run, (was[0], was[1], True))   # printing again: someone answered it (the printer's screen too)
                record(f"still sees {what} at layer {layer}, not paused again (a person resumed at layer {was[1]})", file, who="photo watch")
                return
        time.sleep(8)   # a second, fresh frame must agree before Claude pauses anything on its own
        second = os.path.join(os.path.dirname(photo), time.strftime("%Y%m%d-%H%M%S") + f"-check{layer}.jpg")
        printer.snap(second)
        v2 = look_at_photo(second, layer, plan, prompt=prompt, before=before)
        log({"photo": second, "second_look": True, **v2})
        if not (v2["verdict"] == "pause" and v2["problem"] in PAUSE_ON and v2["confidence"] >= sure):
            return
        if printer.status()["state"] != "printing":
            return
        moonraker("POST", "/printer/print/pause", timeout=10).read()
        watch_paused(run, (v2["problem"], layer, False))
        what = WATCH_WORD[v2["problem"]]
        record(f"paused: Claude saw {what} at layer {layer}", file, who="photo watch")
        printer.push(f"Paused: {what}", f"{os.path.basename(file)} at layer {layer}. {v2['reason']} The print waits for you: "
                     "look at the printer, then resume or cancel.", "bad", click=CFG.get("url"))
        print_doctor(file, f"the photo watch paused it at layer {layer}: {what}")
    except (OSError, ValueError, KeyError, StopIteration) as e:
        log({"error": str(e)[:200]})


_PLANS = {}   # file -> first-layer paths, read once per file from the printer


def layer1_paths(file):
    """The first layer's extrusion paths, read from the start of the G-code on the printer (it stops reading at layer 2)."""
    if file not in _PLANS:
        import bedmap
        with moonraker("GET", "/server/files/gcodes/" + "/".join(urllib.parse.quote(x) for x in file.split("/")), timeout=60) as r:
            _PLANS[file] = bedmap.first_layer(line.decode("utf-8", "replace") for line in r)
    return _PLANS[file]


def layer1_png(file):
    import bedmap
    return bedmap.render(CFG.get("bed", 270), layer1_paths(file))


# ---------- cancel one part: ask first, then only that part (Khalid, 21 Nov 2026) ----------
PART_NAME = re.compile(r"[A-Za-z0-9_.\-]{1,120}")


def parts():
    """The parts the running print defines (EXCLUDE_OBJECT_DEFINE), which are cancelled, which prints now, which are left."""
    with moonraker("GET", "/printer/objects/query?exclude_object&print_stats=filename,state", timeout=10) as r:
        st = json.load(r)["result"]["status"]
    e, ps = st.get("exclude_object") or {}, st.get("print_stats") or {}
    objs, done = e.get("objects") or [], e.get("excluded_objects") or []
    return {"file": ps.get("filename") or "", "state": ps.get("state") or "", "objects": objs, "excluded": done,
            "current": e.get("current_object"), "left": [o["name"] for o in objs if o["name"] not in done]}


def parts_png(mark=None):
    import bedmap
    p = parts()
    try:
        paths = layer1_paths(p["file"]) if p["file"] else []
    except Exception:   # the outline picture still works without the first-layer drawing
        paths = []
    return bedmap.render(CFG.get("bed", 270), paths, p["objects"], mark=mark, done=p["excluded"])


def cancel_part(name, who):
    """Stop printing one part (EXCLUDE_OBJECT NAME=...) and keep the rest going. Never the last part left: that would be
    the whole print, which stays a person's own cancel. Returns (status, body)."""
    if not PART_NAME.fullmatch(name or ""):
        return 400, {"error": "not a part name"}
    p = parts()
    if p["state"] not in ("printing", "paused"):
        return 409, {"error": "nothing is printing"}
    if name not in p["left"]:
        return 400, {"error": f"{name} is not a part still printing"}
    if len(p["left"]) < 2:
        return 409, {"error": "it is the only part left, so cancelling it would stop the whole print; cancel the print itself instead"}
    moonraker("POST", "/printer/gcode/script?script=" + urllib.parse.quote(f"EXCLUDE_OBJECT NAME={name}"), timeout=20).read()
    record(f"cancelled one part: {name}", p["file"], who=who)
    return 200, {"ok": True, "cancelled": name, "left": [n for n in p["left"] if n != name]}


# ---------- print log: one row in the print register when a print ends (Khalid, 21 Nov 2026) ----------
OUTCOME = {"complete": "Completed", "cancelled": "Cancelled", "error": "Stopped by an error"}
PRESET_IN_NAME = re.compile(r"-(draft|standard|strong|solid|fine|quality|polished|low-waste)\.gcode$")


_outbox_lock = _threading.Lock()   # the print-end row and a laptop taking rows never interleave


def table_rows(text):
    """The data rows of the first markdown table that starts with '| Date |' (same rule as Almehdar's workshop-outbox.py)."""
    out, inside = [], False
    for line in text.split("\n"):
        if line.startswith("| Date |"):
            inside = True
        elif inside and line.startswith("| ---"):
            continue
        elif inside and line.startswith("|"):
            out.append(line)
        elif inside:
            break
    return out


def outbox(done=None):
    """The print-register rows waiting in --print-log; with done (rows), take exactly those out once they are committed
    elsewhere (Almehdar's register). Lets a laptop or Claude collect them over Workshop's API instead of root SSH."""
    path = CFG.get("print_log")
    if not path or not os.path.exists(path):
        return {"rows": [], "note": "no print register is set (--print-log)"}
    with _outbox_lock:
        text = open(path, encoding="utf-8").read()
        rows = table_rows(text)
        if done is None:
            return {"rows": rows}
        # as many copies as were committed, oldest first: two identical rows (the same file failing twice in a day)
        # where only one was read keep the other (review, 25 Nov)
        take = collections.Counter(r for r in done if isinstance(r, str) and r in rows)
        lines, removed = [], 0
        for l in text.split("\n"):
            if take[l] > 0 and l in rows:
                take[l] -= 1
                removed += 1
            else:
                lines.append(l)
        write_atomic(path, "\n".join(lines))
        return {"removed": removed, "rows": table_rows("\n".join(lines))}


def write_atomic(path, text):
    """Write a whole file so a reader (the SSH outbox reader, a cat) never sees it half written."""
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(path + ".part", path)


def log_print(s, meta, use, folder=None):
    """Append a row to the print register (--print-log, a markdown table like the Almehdar repo's registers/prints.md).
    Columns: Date | Model (file) | For | Material and heads | Settings | Grams | Time | Cost | Outcome | KeyProof?
    '?' where only a person knows. Returns the row, or None when no register is set or it has no such table."""
    path = CFG.get("print_log")
    if not path or not os.path.exists(path):
        return None
    lines = open(path, encoding="utf-8").read().split("\n")
    head = next((i for i, l in enumerate(lines) if l.startswith("| Date |")), None)
    if head is None:
        return None
    end = head
    while end + 1 < len(lines) and lines[end + 1].startswith("|"):
        end += 1
    types = [t for t in str(meta.get("filament_type") or "").split(";")]
    sp = spools()
    heads, cost = [], print_cost(meta, use)
    for h, g in use.items():
        i = int(h[1:])
        mat = types[i] if i < len(types) else ""
        heads.append(f'{(sp.get(h) or {}).get("spool") or mat or "?"} on {h}')
    file = s.get("file") or "?"
    m = PRESET_IN_NAME.search(file)
    outcome = OUTCOME.get(s.get("state"), s.get("state") or "?")
    if folder:
        outcome += f"; layer photos {os.path.basename(folder)} (timelapse.mp4 beside them once made)"
    cell = lambda v: str(v).replace("|", "/").replace("\n", " ")
    row = "| " + " | ".join(cell(v) for v in [time.strftime("%Y-%m-%d"), file, "?", ", ".join(heads) or "?",
                                               (m.group(1) if m else "?"), f"{sum(use.values()):.1f} (measured)" if use else "?",
                                               f'{s.get("printing_min") or 0:.0f} min', f"£{cost:.2f}" if cost else "?", outcome, "?"]) + " |"
    with _outbox_lock:   # read again under the lock: a laptop may have taken rows meanwhile
        lines = open(path, encoding="utf-8").read().split("\n")
        head = next((i for i, l in enumerate(lines) if l.startswith("| Date |")), None)
        if head is None:
            return None
        end = head
        while end + 1 < len(lines) and lines[end + 1].startswith("|"):
            end += 1
        lines.insert(end + 1, row)
        write_atomic(path, "\n".join(lines))
    record("logged in the print register", file, who="Workshop")
    return row


REQUESTS = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "requests.json")


_requests_lock = _threading.Lock()


def request_push(title, text, level="info"):
    """A phone push about a print request, in the background: a slow or missing ntfy never holds up the page."""
    import threading
    import printer
    threading.Thread(target=printer.push, args=(title, text, level), kwargs={"click": CFG.get("url")}, daemon=True).start()


def requests_(change=None, who="?", quiet=False):
    """Print requests between two people: [{id, who, what, design, qty, colour, note, state, by, t}], newest first.
    change: {"what"...} adds one; {"id", "state": "taken" | "done" | "dropped"} moves one along. One at a time (a lock),
    so two people adding at once neither lose one nor get the same id."""
    with _requests_lock:
        return _requests(change, who, quiet)


def request_for_print(file, rows=None):
    """The print request a finished print answers, or None: one someone has said they'll do ("taken") whose words or
    note name this file, else the only taken one. Two or more taken and none naming the file: None (no guess)."""
    rows = requests_() if rows is None else rows
    taken = [r for r in rows if r.get("state") == "taken"]
    stem = re.sub(r"\.gcode$", "", os.path.basename(file or ""), flags=re.I).lower()
    named = [r for r in taken if stem and stem in " ".join(str(r.get(k) or "") for k in ("what", "note", "design")).lower()]
    if len(named) == 1:
        return named[0]
    return taken[0] if len(taken) == 1 and not named else None


def ready_to_collect(file, look):
    """A finished print that answers a request: the person who asked gets the ready alert with the part's photo and
    Claude's look, and the request is marked done (Khalid, 8 Dec 2026). Only when the look says good or flaws."""
    if (look or {}).get("quality") not in ("good", "flaws"):
        return None
    r = request_for_print(file)
    if not r:
        return None
    import printer
    shot = next((g["photo"] for g in gallery() if g.get("file") == file), None)
    url = CFG.get("url") or ""
    flaws = ", ".join(f.replace("_", " ") for f in look.get("flaws") or [])
    printer.push(f"Ready to collect: {r['what']}",
                 f"For {r['who']}. Claude's look: {look['quality']}" + (f" ({flaws})" if flaws else "") + f". {look.get('reason', '')}".rstrip(),
                 "good", click=url or None, attach=(url.rstrip("/") + "/gallery-photo/" + shot) if url and shot else None)
    requests_({"id": r["id"], "state": "done"}, who="Workshop", quiet=True)
    if shot:
        try:
            gallery(shot, r["who"])   # History's gallery says who the part was for
        except ValueError:
            pass
    return r


def _requests(change, who, quiet=False):
    try:
        rows = json.load(open(REQUESTS, encoding="utf-8"))
    except (OSError, ValueError):
        rows = []
    if change:
        if change.get("id"):
            r = next((r for r in rows if r["id"] == change["id"]), None)
            if not r:
                raise ValueError("no such request")
            if change.get("state") not in ("open", "taken", "done", "dropped"):
                raise ValueError("state is open, taken, done or dropped")
            r.update(state=change["state"], by=who, t_state=time.time())
            record(f"request {change['state']}: {r['what']}", "", who=who)
            if change["state"] == "done" and not quiet:   # the person who asked hears it is ready, on the household's printer alerts
                request_push(f"Ready to collect: {r['what']}", f"For {r['who']}" + (f", printed by {who}" if who and who != "?" else "") + ".", "good")
        else:
            what = str(change.get("what", "")).strip()[:120]
            if not what:
                raise ValueError("say what to print")
            qty = int(change.get("qty") or 1)
            if not 1 <= qty <= 50:
                raise ValueError("quantity is 1 to 50")
            r = {"id": (max([x["id"] for x in rows], default=0) + 1), "who": who, "what": what,
                 "design": str(change.get("design", ""))[:80], "qty": qty, "colour": str(change.get("colour", ""))[:30],
                 "note": str(change.get("note", "")).strip()[:300], "state": "open", "by": "", "t": time.time()}
            rows.insert(0, r)
            record(f"asked for a print: {qty} x {what}" + (f" in {r['colour']}" if r["colour"] else ""), "", who=who)
            # whoever runs the printer hears about it, so a family request does not wait for someone to open the page (8 Dec)
            request_push(f"{who if who and who != '?' else 'Someone'} asked for a print", f"{qty} x {what}" + (f" in {r['colour']}" if r["colour"] else "")
                         + (f". {r['note']}" if r["note"] else "") + ". It is in Queue, Requests.")
        os.makedirs(os.path.dirname(REQUESTS), exist_ok=True)
        json.dump(rows[:200], open(REQUESTS + ".part", "w"), indent=1)
        os.replace(REQUESTS + ".part", REQUESTS)
    return rows


BED = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "bed.json")


def bed(state=None, who="", file=""):
    """The bed between two people: {"state": "clear" | "part waiting" | "printing", "file", "who", "t"}; state saves."""
    if state:
        os.makedirs(os.path.dirname(BED), exist_ok=True)
        json.dump({"state": state, "file": file, "who": who, "t": time.time()}, open(BED + ".part", "w"))
        os.replace(BED + ".part", BED)
    try:
        return json.load(open(BED, encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "unknown"}


def bed_after_restart(s):
    """At Workshop's start: a print that ended while nobody watched (a restart, an outage) left its part on the bed, so a
    finished, cancelled or failed last job newer than the bed's own record makes it "part waiting" (round review, 25 Nov)."""
    if s.get("state") in ("printing", "paused"):   # standby too: a power cycle after the end still leaves the part
        return
    try:
        jobs = _get("/server/history/list?limit=1&order=desc", timeout=10)["jobs"]
    except (OSError, ValueError, KeyError):
        jobs = []
    end = (jobs[0].get("end_time") or 0) if jobs else 0
    b = bed()
    if b.get("state") != "part waiting" and (not jobs or end > (b.get("t") or 0)):
        bed("part waiting", who="Workshop", file=s.get("file") or "")


PLATE = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "plate.json")
PLATES = {"textured": "Textured PEI Plate", "smooth": "High Temp Plate"}   # OrcaSlicer's names; smooth PEI is "High Temp"


def plate(name=None, who=""):
    """Which build plate is on the U1: {"plate": "textured" | "smooth", "who", "t"}; textured until someone says otherwise.
    Slicing uses it, and PETG on the smooth plate needs a glue layer first (Khalid, 22 Nov 2026: PETG can tear smooth PEI)."""
    if name:
        os.makedirs(os.path.dirname(PLATE), exist_ok=True)
        json.dump({"plate": name, "who": who, "t": time.time()}, open(PLATE + ".part", "w"))
        os.replace(PLATE + ".part", PLATE)
    try:
        p = json.load(open(PLATE, encoding="utf-8"))
        return p if p.get("plate") in PLATES else {"plate": "textured"}
    except (OSError, ValueError):
        return {"plate": "textured"}


MAINT = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "maintenance.json")
# Snapmaker's own U1 schedule (wiki.snapmaker.com/en/snapmaker_u1/troubleshooting/Core_Components_Maintenance_Guide and
# /PEI_steel_sheet_cleaning, read 23 Nov 2026): (what, unit, every); unit is "prints" or "days"
MAINT_TASKS = {
    "plate": ("Wash the PEI plate: dish soap, sponge, water, once below 40 C (never acetone)", "prints", 10),   # "every 5-10 prints"
    "shafts": ("Clean the steel linear shafts and add a little white lithium grease", "days", 30),           # "Monthly"
    "xrod": ("Wipe the X carbon rod with isopropanol: never grease it", "days", 30),                         # "Monthly"
    "belts": ("Check the XY belt tension and wipe the teeth dry", "days", 30),                                # "Monthly"
    "zscrew": ("Clean and grease the Z lead screw (the grease that came with the U1)", "days", 91),            # "Quarterly"
    "pins": ("Clean and grease the steel pins and balls at the arrow marks", "days", 91),                    # "Quarterly"
    "pogo": ("Wipe the tool-head pogo pins with a barely damp alcohol cloth, one direction", "days", 150),    # "Every 4-6 months"
}


def print_count():
    """Prints the U1 has run, from Moonraker's history totals."""
    return _get("/server/history/totals", timeout=10)["job_totals"]["total_jobs"]


def maintenance(done=None, who="", jobs=None, now=None):
    """Each task with how far it is into its interval (prints or days) and whether it is due; done=task marks it done now.
    A task never marked done counts from when Workshop first saw it, not from the printer's first day."""
    jobs = print_count() if jobs is None else jobs
    now = time.time() if now is None else now
    try:
        data = json.load(open(MAINT, encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    changed = False
    for k in MAINT_TASKS:
        if "at_jobs" not in data.get(k, {}):   # new, or from the old print-hours version: start counting now
            data[k], changed = {"at_jobs": jobs, "t": now, "who": ""}, True
    if done:
        if done not in MAINT_TASKS:
            raise ValueError("task is one of " + ", ".join(MAINT_TASKS))
        data[done], changed = {"at_jobs": jobs, "t": now, "who": who}, True
    if changed:
        os.makedirs(os.path.dirname(MAINT), exist_ok=True)
        json.dump(data, open(MAINT + ".part", "w"), indent=1)
        os.replace(MAINT + ".part", MAINT)
    rows = []
    for k, (what, unit, every) in MAINT_TASKS.items():
        since = int(jobs - data[k]["at_jobs"]) if unit == "prints" else int((now - data[k]["t"]) // 86400)   # Moonraker counts jobs as a float
        rows.append({"task": k, "what": what, "unit": unit, "every": every, "since": since, "due": since >= every,
                     "who": data[k]["who"], "t": data[k]["t"]})
    return rows


SPOOLS = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "spools.json")
LOW_G = 200   # warn when a spool drops under this (Almehdar register: flag a reorder under 200 g)


SPOOL_LOCK = _threading.Lock()   # spools.json is changed by page presses and by the watcher at a print's end


def spool_weighed(head, left):
    """A head's spool after weighing it: left grams now, its name, start date, dried date and use so far kept."""
    if not 0 <= left <= 5000:   # NaN fails this too
        raise ValueError("left is 0 to 5000 grams")
    with SPOOL_LOCK:
        data = spools()
        if head not in data:
            raise ValueError(f"{head} has no spool recorded yet: use New spool first")
        data[head]["start_g"] = data[head].get("used_g", 0) + left
        spools(data)
    return data[head]


def spools(data=None):
    """{"T0": {"spool", "start_g", "used_g", "since"}, ...}: the spool on each head and what it has used; data saves."""
    if data is not None:
        os.makedirs(os.path.dirname(SPOOLS), exist_ok=True)
        json.dump(data, open(SPOOLS + ".part", "w"), indent=1)
        os.replace(SPOOLS + ".part", SPOOLS)
        return data
    try:
        return json.load(open(SPOOLS, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# Days a spool can sit open in a room before it picks up enough water to string (a rule of thumb, not a measurement):
# PETG strung on 29 Nov from a spool open for days with no dryer. Counted from New spool or the last "Dried".
DRY_DAYS = {"PLA": 30, "PETG": 7, "TPU": 3, "ABS": 14, "ASA": 14, "PC": 3, "PA": 1, "NYLON": 1, "PVA": 1}


def dry_days(material):
    m = re.sub(r"[^A-Z]", "", str(material or "").upper())
    return next((d for k, d in DRY_DAYS.items() if m.startswith(k)), 14)


COLOUR_WORDS = {"white": "white", "black": "black", "grey": "grey", "gray": "grey", "silver": "grey", "red": "red",
                "orange": "orange", "yellow": "yellow", "green": "green", "blue": "blue", "purple": "purple", "violet": "purple"}
NEAR_COLOURS = {("grey", "black"), ("grey", "white"), ("orange", "red"), ("orange", "yellow"), ("blue", "purple")}   # a shade apart, not a swap


def colour_word(rgba):
    """The plain colour a printer-reported colour reads as ("E2DEDBFF" -> "white", "080A0DFF" -> "black"), else "".
    Mirrors colourWord in workshop/now.js."""
    import colorsys
    try:
        h, s, v = colorsys.rgb_to_hsv(*(int(str(rgba)[i:i + 2], 16) / 255 for i in (0, 2, 4)))
    except ValueError:
        return ""
    if v < 0.25:
        return "black"
    if s < 0.15:
        return "white" if v > 0.8 else "grey"
    return next(w for top, w in ((15, "red"), (38, "orange"), (70, "yellow"), (165, "green"), (255, "blue"), (330, "purple"),
                                 (361, "red")) if h * 360 < top)


def spool_mismatch(name, printer_type, rgba=""):
    """The material ("PETG") or colour ("black") Workshop's spool record names when the printer reports another for that
    head, else "": a spool swapped on the printer's screen without New spool leaves grams and open days counting the old
    one (29 Nov: T0/T1 by material; 7 Dec: white and black PETG swapped between T2 and T3, so the spool check counted the
    black spool's 438 g for the white one, which ran out after 48 g). Materials come back upper case, colours lower case.
    Mirrors spoolMismatch in workshop/now.js."""
    said = re.search(r"\b(PLA|PETG|TPU|ABS|ASA|PC|PA|NYLON|PVA|HIPS)\b", str(name or "").upper())
    t = re.sub(r"^NYLON", "PA", str(printer_type or "").upper())
    if said and t and t != "NONE" and not t.startswith(said.group(1).replace("NYLON", "PA")):   # NONE: no type set on the printer
        return said.group(1)
    col = next((COLOUR_WORDS[w] for w in re.findall(r"[a-z]+", str(name or "").lower()) if w in COLOUR_WORDS), "")
    now = colour_word(rgba) if rgba else ""
    if not col or not now or col == now or (col, now) in NEAR_COLOURS or (now, col) in NEAR_COLOURS:
        return ""
    return col


def printer_says(odd, printer_type, rgba):
    """What the printer reports for a head, in the terms spool_mismatch found odd: its material, or its colour."""
    return printer_type if odd.isupper() else colour_word(rgba)


def spool_notes(heads, types, now=None, colours=()):
    """One line per recorded head for Claude: grams left, and what is wrong with the record or the spool."""
    now = time.time() if now is None else now
    out = []
    for h, v in sorted(heads.items()):
        i = int(h[1:]) if h[1:].isdigit() else -1
        pt = types[i] if 0 <= i < len(types) else ""
        c = colours[i] if 0 <= i < len(colours) else ""
        line = f'{h} {v["spool"]}: about {max(0, v["start_g"] - v.get("used_g", 0)):.0f} g left'
        odd = spool_mismatch(v["spool"], pt, c)
        days = (now - max(v.get("since") or 0, v.get("dried") or 0)) / 86400
        if odd:
            line += f" (WRONG RECORD? it says {odd}, the printer reports {printer_says(odd, pt, c)}: grams and open days are off until New spool, or Set if the printer is wrong)"
        elif v.get("since") and days > dry_days(pt):
            line += f" (open {days:.0f} days, limit {dry_days(pt)} for {pt or 'this material'}: may string, dry it first)"
        out.append(line)
    return out


def damp_heads(meta, data=None, materials=None, now=None):
    """Heads this file uses whose spool has been open longer than its material's limit since New spool or Dried:
    ["T0 PETG open 9 days without drying (limit 7): expect stringing; dry it first"]. Heads with no spool recorded are not judged."""
    data, now = spools() if data is None else data, time.time() if now is None else now
    mats = materials or str(meta.get("filament_type") or "").split(";")
    out = []
    for i, need in enumerate(meta.get("filament_weight") or []):
        sp = data.get(f"T{i}")
        if not need or not sp:
            continue
        mat = mats[i] if i < len(mats) else ""
        days = (now - max(sp.get("since") or 0, sp.get("dried") or 0)) / 86400
        if days > dry_days(mat):
            word = "since it was dried" if sp.get("dried") else "without drying"
            out.append(f"T{i} {mat or 'filament'} open {days:.0f} days {word} (limit {dry_days(mat)}): expect stringing; dry it first")
    return out


def filament_short(meta, data=None, spare=10, tc=None):
    """Heads whose spool, by Workshop's count, has less left than the file needs (plus a spare few grams):
    ["T1 SUNLU PETG black needs 120 g, about 80 g left", ...]. A head the file uses with no spool recorded, or whose record
    names another material or colour than the printer reports for it (tc: print_task_config), has unknown grams left: it
    is listed too, never passed (8 Dec: T3's record was the black spool, 438 g, while the white one on it ran out at 48 g)."""
    data = spools() if data is None else data
    tc = tc or {}
    types, cols = tc.get("filament_type") or [], tc.get("filament_color_rgba") or []
    out = []
    for i, need in enumerate(meta.get("filament_weight") or []):
        if not need:
            continue
        sp = data.get(f"T{i}")
        pt, c = types[i] if i < len(types) else "", cols[i] if i < len(cols) else ""
        odd = spool_mismatch(sp["spool"], pt, c) if sp else ""
        if not sp or odd:
            why = "no spool recorded" if not sp else f'the record says {sp["spool"]}, the printer reports {printer_says(odd, pt, c)}'
            out.append(f"T{i} needs {need:.0f} g, grams left unknown ({why}): weigh the spool and press New spool")
            continue
        left = sp["start_g"] - sp.get("used_g", 0)
        if need + spare > left:
            out.append(f'T{i} {sp["spool"]} needs {need:.0f} g, about {max(left, 0):.0f} g left')
    return out


def split_use(actual_mm, meta):
    """Grams per head for a finished or stopped print: the printer's measured total, shared out in the slicer's per-head
    proportions (stock firmware reports one total), each head's mm turned to grams with the slicer's own density."""
    mm, g = meta.get("filament_used_mm") or [], meta.get("filament_weight") or []
    total = sum(mm)
    if not total or not actual_mm:
        return {}
    return {f"T{i}": round(actual_mm * (m / total) * (g[i] / m), 1) for i, m in enumerate(mm) if m and i < len(g)}


def take_off_spools(file, actual_mm, meta):
    """After a print: grams off each head's spool, a log line, and a phone alert for any spool now under LOW_G."""
    import printer
    use, low = split_use(actual_mm, meta), []
    with SPOOL_LOCK:
        data = spools()
        for head, grams in use.items():
            sp = data.get(head)
            if not sp:
                continue
            sp["used_g"] = round(sp.get("used_g", 0) + grams, 1)
            left = sp["start_g"] - sp["used_g"]
            if left < LOW_G <= left + grams:
                low.append(f'{head} {sp["spool"]}: about {max(left, 0):.0f} g left')
        if use:
            spools(data)
    if use:
        record("filament used: " + ", ".join(f"{h} {g} g" for h, g in use.items()), file, who="Workshop")
    if low:
        printer.push("Spool running low", "; ".join(low) + ". Time to reorder (the Almehdar register flags under 200 g).", "warn",
                     click=CFG.get("url"))
    return use


def _get(path, timeout=15):
    with moonraker("GET", path, timeout=timeout) as r:
        return json.load(r)["result"]


def starter_lookup():
    """who(job): the person whose start was logged within two minutes either side of a history job's start time, from the
    activity log (Workshop and printer.py both write it), or None."""
    import printer
    starters = {}
    try:
        for line in open(printer.ACTIVITY, encoding="utf-8"):
            try:
                a = json.loads(line)
            except ValueError:
                continue
            if a.get("what") in ("started", "started the queue", "started the next queued job") and a.get("detail"):
                starters[(a["detail"], int(a["t"] // 60))] = a.get("who", "someone")
    except OSError:
        pass

    added = print_who()

    def who(j):
        t = int((j.get("start_time") or 0) // 60)
        logged = next((starters[(j.get("filename"), t + d)] for d in (0, -1, 1, -2, 2) if (j.get("filename"), t + d) in starters), None)
        a = added.get(str(j.get("job_id")))
        return logged or (a.get("who") if isinstance(a, dict) else None)   # a logged start wins over a name added later
    who.logged = lambda j: any((j.get("filename"), int((j.get("start_time") or 0) // 60) + d) in starters for d in (0, -1, 1, -2, 2))
    return who


WHO = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "print-who.json")   # {job_id: {who, by, t}}
_who_lock = _threading.Lock()


def print_who(job_id=None, name=None, by="", now=None):
    """Who printed a job that was started at the printer's screen or in Fluidd, added afterwards from History (Khalid,
    30 Nov). With job_id and name, saves it (a second answer replaces the first); the months, the people split and the
    Sunday recap read it through starter_lookup."""
    try:
        d = json.load(open(WHO, encoding="utf-8"))
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    if job_id is None:
        return d
    name = re.sub(r"[^\w .'-]", "", str(name or ""))[:24].strip()
    if not name:
        raise ValueError("say who printed it")
    with _who_lock:
        d = print_who()
        d[str(job_id)[:40]] = {"who": name, "by": by, "t": time.time() if now is None else now}
        os.makedirs(os.path.dirname(WHO), exist_ok=True)
        write_atomic(WHO, json.dumps(d))
    return d


WHY = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "fail-why.json")   # {job_id: {why, who, t}}
WHY_REASONS = ("came off the bed", "spaghetti", "stringing or blobs", "layer shift", "not extruding or clogged",
               "wrong filament or colour", "cancelled on purpose", "something else")
_why_lock = _threading.Lock()


def fail_why(job_id=None, why=None, who="", now=None):
    """What went wrong with a stopped print, as a person said it (Khalid, 30 Nov). With job_id and why, saves it."""
    try:
        d = json.load(open(WHY, encoding="utf-8"))
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    if job_id is None:
        return d
    if why not in WHY_REASONS:
        raise ValueError("why is one of: " + ", ".join(WHY_REASONS))
    with _why_lock:
        d = fail_why()
        d[str(job_id)[:40]] = {"why": why, "who": who, "t": time.time() if now is None else now}
        os.makedirs(os.path.dirname(WHY), exist_ok=True)
        write_atomic(WHY, json.dumps(d))
    return d


RESULT = {"completed": "done", "cancelled": "cancelled", "in_progress": "printing", "error": "error",
          "klippy_shutdown": "error", "klippy_disconnect": "error", "interrupted": "error"}


def past_reasons(file, rows=None):
    """Counter of the reasons people gave for stopped prints of this file, from the recent history."""
    rows = history(100) if rows is None else rows
    return collections.Counter(r["why"] for r in rows if r.get("file") == file and r.get("why"))


def history(limit=30, jobs=None, photos=None, who=None, whys=None):
    """Past prints, newest first, for the History tab and printer_history: file, start, how long, the result (done,
    cancelled, error, printing), grams per head (the printer's measured filament shared out in the slicer's per-head
    proportions: known for every job with slicer metadata, an estimate for a stopped one) and the finished-part photo the
    gallery took when the bed came up to the camera after that print. Reads only."""
    if jobs is None:
        jobs = _get(f"/server/history/list?limit={max(1, min(int(limit), 200))}&order=desc")["jobs"]
    photos = gallery() if photos is None else photos
    who = who or starter_lookup()
    whys = fail_why() if whys is None else whys
    out = []
    for j in jobs:
        meta, end = j.get("metadata") or {}, j.get("end_time") or 0
        grams = split_use(j.get("filament_used") or 0, meta)
        photo = None
        if end and j.get("status") == "completed":   # the gallery photo is taken minutes after the end (the bed lifts, then a look)
            near = [p for p in photos if p.get("file") == j.get("filename") and end - 60 <= (p.get("t") or 0) <= end + 4 * 3600]
            photo = min(near, key=lambda p: p["t"])["photo"] if near else None
        out.append({"id": j.get("job_id"), "file": j.get("filename"), "start": j.get("start_time"), "end": end or None,
                    "duration_s": round(j.get("total_duration") or 0), "printing_s": round(j.get("print_duration") or 0),
                    "result": RESULT.get(j.get("status"), j.get("status") or "unknown"), "status": j.get("status"),
                    "grams": grams, "total_g": round(sum(grams.values()), 1) if grams else None,
                    "slicer_g": meta.get("filament_weight_total"), "photo": photo, "who": who(j),
                    "who_added": bool(who(j)) and not getattr(who, "logged", lambda _: True)(j), "exists": j.get("exists", True),
                    "why": w.get("why") if isinstance(w := whys.get(j.get("job_id")), dict) else None,
                    "drying": is_drying(j.get("filename"), meta)})
    return out


def insight(kind):
    """The data behind the Printer tab, the cost card and the planner. Reads only."""
    import insights, printer
    if kind == "health":
        st = _get("/printer/objects/query?bed_mesh=probed_matrix,mesh_min,mesh_max,profile_name")["status"]
        temps = _get("/server/temperature_store?include_monitors=false")
        keep = {k: {f: v[f][::20] for f in ("temperatures", "targets") if f in v} for k, v in temps.items()}   # the last 20 minutes, every 20 s
        return {"mesh": insights.mesh(st.get("bed_mesh")), "temps": keep}
    if kind == "costs":
        jobs = _get("/server/history/list?limit=300&order=desc")["jobs"]
        who = starter_lookup()
        found = {(j.get("filename"), int((j.get("start_time") or 0) // 60)): w for j in jobs if (w := who(j))}
        out = insights.costs(jobs, filament_prices(CFG.get("register")), found,
                             drying=lambda j: dry_material(j.get("filename")) if is_drying(j.get("filename"), j.get("metadata")) else None)
        out["prints"] = [{**r, "when": r["when"].isoformat(timespec="minutes")} for r in out["prints"][:60]]
        return out
    if kind == "plan":
        q = _get("/server/job_queue/status").get("queued_jobs") or []
        ps = _get("/printer/objects/query?print_stats&display_status")["status"]
        acc = accuracy(_get("/server/history/list?limit=100&order=desc")["jobs"])
        k = acc["time"] or 1
        busy = None
        if ps["print_stats"].get("state") in ("printing", "paused"):
            prog = (ps.get("display_status") or {}).get("progress") or 0
            dur = ps["print_stats"].get("print_duration") or 0
            if prog > 0.02:
                busy = dt_now() + datetime.timedelta(seconds=dur * (1 - prog) / prog)
        rows = []
        for j in q:
            try:
                est = _get("/server/files/metadata?filename=" + urllib.parse.quote(j["filename"])).get("estimated_time") or 0
            except (OSError, ValueError, KeyError):
                est = 0
            rows.append({"filename": j["filename"], "seconds": est * k + (acc["prep_min"] or 0) * 60})
        plan = insights.plan(rows, dt_now(), busy)
        return {"busy_until": busy.isoformat(timespec="minutes") if busy else None, "quiet": insights.QUIET,
                "jobs": [{**r, "start": r["start"].isoformat(timespec="minutes"), "end": r["end"].isoformat(timespec="minutes")} for r in plan]}
    if kind == "spoolman":
        conf = printer_conf()
        url = (conf.get("spoolman") or "").rstrip("/")
        if not url:
            return {"spools": [], "note": "Spoolman isn't set up on this computer yet (its address goes in printer.json as \"spoolman\")."}
        with urllib.request.urlopen(url + "/api/v1/spool", timeout=8) as r:
            data = json.load(r)
        heads = conf.get("spool_heads") or {"T0": 1, "T1": 2, "T2": 3, "T3": 4}   # Legion d95efb set these spools up on 21 Nov
        return {"spools": insights.spools(data, heads), "url": url}
    raise KeyError(kind)


def dt_now():
    return datetime.datetime.now()


def accuracy(jobs):
    """Slicer against printer for finished jobs: per job the ratios, and medians to correct estimates with.
    jobs: Moonraker history entries. time = print_duration / slicer estimate; prep = total - print minutes (heating,
    homing, probing the slicer does not count); filament = printer mm / slicer mm (colour changes push it up)."""
    rows = []
    for j in jobs:
        m = j.get("metadata") or {}
        est, mm = m.get("estimated_time"), m.get("filament_total")
        if j.get("status") != "completed" or not est or not mm or not j.get("print_duration"):
            continue
        rows.append({"file": j["filename"], "t": j.get("end_time") or j.get("start_time"),
                     "time": round(j["print_duration"] / est, 3), "prep_min": round((j["total_duration"] - j["print_duration"]) / 60, 1),
                     "filament": round(j["filament_used"] / mm, 3), "colours": len(str(m.get("filament_type", "")).split(";"))})
    def median(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else None
    return {"jobs": rows, "time": median([r["time"] for r in rows]), "prep_min": median([r["prep_min"] for r in rows]),
            "filament": median([r["filament"] for r in rows]), "n": len(rows)}


def printer_conf():
    import printer
    return printer.load_conf()


def lan_ip():
    """This machine's address on the network (no packet is sent), so a link in a phone alert opens Workshop, not localhost."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "localhost"
    finally:
        s.close()


DAILY = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "daily-check.json")


def daily_printer_check(now=None):
    """Once a day, when the printer is idle: copy its setup into --config-backup (git then shows what changed) and read
    klippy.log for faults; a phone push only when the log shows a fault since the last check. Returns what it did, or None."""
    import printer
    now = now or time.time()
    try:
        last = json.load(open(DAILY, encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    if ("t" in last and now - last["t"] < 20 * 3600) or printer.state() in printer.RUNNING:
        return None
    done = {"t": now}
    if CFG.get("config_backup"):
        r = printer.backup(CFG["config_backup"])
        done["changed"] = r["changed"]
        if r["changed"]:
            record("printer setup changed", ", ".join(r["changed"][:8]) + (" ..." if len(r["changed"]) > 8 else ""), who="daily check")
    path, found = printer.logcheck(3)
    faults = {k: v for k, v in found.items() if v["serious"]}
    key = sorted((k, v["last"]) for k, v in faults.items())
    done["faults"] = [list(x) for x in key]
    if faults and done["faults"] != last.get("faults"):   # the same old fault is not pushed every day
        record("klippy.log faults", "; ".join(f'{k} {v["count"]}x' for k, v in faults.items()), who="daily check")
        printer.push("Printer log shows a fault", "; ".join(f'{k} ({v["count"]}x): {v["last"][:90]}' for k, v in faults.items()), "warn",
                     click=CFG.get("url"))
    os.makedirs(os.path.dirname(DAILY), exist_ok=True)
    json.dump(done, open(DAILY, "w", encoding="utf-8"))
    return done


def make_timelapse(folder):
    import printer
    try:
        printer.timelapse(folder)
    except Exception as e:   # never take the watcher down over a video
        print("timelapse failed for", folder, e, flush=True)


_changes = {}


def tool_changes(file, read=None):
    """Byte offsets in a G-code file where the head really changes (a T line naming another head), so the page can say how
    many tool changes are done and left from virtual_sdcard.file_position, and the grams per head that go into the prime
    tower (purges and the tower itself: plastic for the bin). Read once per file and kept while it is unchanged."""
    if read is None:
        with moonraker("GET", "/server/files/metadata?filename=" + urllib.parse.quote(file), timeout=10) as r:
            stamp = json.load(r)["result"].get("modified")
        if _changes.get(file, (None,))[0] == stamp:
            return _changes[file][1]
        read = moonraker("GET", "/server/files/gcodes/" + urllib.parse.quote(file), timeout=120)
    else:
        stamp = None
    offsets, head, at, tower, mm, conf = [], None, 0, False, {}, {}
    remain = []   # [offset, slicer minutes left] from Orca's M73 P.. R.. lines: time left goes by these, not by bytes
    rel = False   # only relative extrusion (M83) is counted; Klipper starts absolute, and an M82 file would read as hundreds of grams
    with read as f:
        for line in f:
            c = line[:1]
            if c == b"T" and line[1:2].isdigit():
                t = line.split(None, 1)[0]
                if head is not None and t != head:
                    offsets.append(at)
                head = t
            elif c == b";":
                if line.startswith(b";TYPE:"):   # the prime tower: tool-change purges and the tower itself, all waste
                    tower = line.startswith(b";TYPE:Prime tower")
                elif line.startswith((b"; filament_density", b"; filament_diameter")):
                    k, _, v = line[2:].decode("ascii", "replace").replace("=", ":").partition(":")
                    conf.setdefault(k.strip(), [float(x) for x in re.findall(r"[\d.]+", v)])
            elif c == b"M" and line.startswith(b"M73 ") and b" R" in line:   # the slicer's minutes left from this point
                m = re.search(rb" R(\d+)", line)
                if m and (not remain or remain[-1][1] != int(m.group(1))):
                    remain.append([at, int(m.group(1))])
            elif c == b"M" and line[:3] in (b"M82", b"M83") and not line[3:4].isdigit():
                rel = line[:3] == b"M83"
            elif tower and rel and c == b"G" and b" E" in line:   # relative extrusion: a retract and its unretract cancel
                m = re.search(rb" E(-?[\d.]+)", line)
                if m:
                    k = (head or b"T0").decode()
                    mm[k] = mm.get(k, 0.0) + float(m.group(1))
            at += len(line)
    waste = {}
    for k, v in mm.items():   # grams = length x filament cross-section x density
        i = int(k[1:])
        dens = (conf.get("filament_density") or [1.24])[min(i, len(conf.get("filament_density") or [1]) - 1)]
        dia = (conf.get("filament_diameter") or [1.75])[min(i, len(conf.get("filament_diameter") or [1]) - 1)]
        g = max(v, 0.0) * 3.14159265 * (dia / 2) ** 2 * dens / 1000
        if g >= 0.05:
            waste[k] = round(g, 1)
    out = {"total": len(offsets), "offsets": offsets, "tower_g": round(sum(waste.values()), 1), "tower_by_head": waste, "remain": remain}
    if stamp is not None:
        _changes.clear()   # ponytail: one file kept, the one printing; a dict per file if the queue view wants them too
        _changes[file] = (stamp, out)
    return out


_pace = {}   # job key -> (print_duration, slicer minutes left) when the slicer's clock was first seen moving


def time_left(tc, pos, duration, key=None):
    """Seconds left, from the slicer's M73 minutes-left at the printer's file position, scaled by how much slower than
    the slicer this print has really run so far. Bytes are not time: on the 24 Nov hoodie, 79% of the file was read but
    the slicer had 28% of its time still to go. Without a key: None until 15 slicer minutes are done (too early to scale).
    With a key (the job's file name): paced from the first call that sees the slicer's clock moving, because
    print_duration starts at the load purge and loading and bed probing read as slow printing (10 Dec: 12 h shown for a
    5 h print); until 10 slicer minutes have been watched, the slicer's own minutes left."""
    r = (tc or {}).get("remain") or []
    if not r or not duration:
        return None
    now = r[0][1]
    for at, m in r:
        if at > pos:
            break
        now = m
    if key is None:
        done = r[0][1] - now
        return now * duration / done if done >= 15 else None
    if now >= r[0][1]:
        return None
    if key not in _pace:
        _pace.clear()   # ponytail: one job at a time on one printer; a dict per printer if Workshop ever drives two
        _pace[key] = (duration, now)
    d0, r0 = _pace[key]
    return now * (duration - d0) / (r0 - now) if r0 - now >= 10 else now * 60.0


_toolpath = {}
_toolpath_lock = _threading.Lock()   # guards the cache dict and the per-file locks
_toolpath_building = {}              # (file, everything) -> a lock: one build per file, a second viewer waits for it
TOOLPATH_KEEP = (b"Outer wall", b"Overhang wall")
TOOLPATH_MAX = 200 * 1024 * 1024     # bigger G-code is refused: one build reads it all (24 Nov review)


def toolpath(file, read=None, everything=False):
    """The running print's shape for the live 3D view, small: outer and overhang walls only (every extrusion when the
    file has no ;TYPE: comments), points to 0.01 mm as int16, split into polylines. The page used to download and parse
    the whole G-code on every Now view during a print (38 MB for the 24 Nov ghost cap; this is 0.6 MB gzipped).
    everything=True keeps every extrusion (infill, supports, tower) for the Files preview: 4.3 MB gzipped against 38 MB.
    Binary: b'WTP1', uint32 points, uint32 layers, int16 x,y,z per point, uint8 tool per point, uint8 1 where a
    polyline starts, float32 z per layer, uint32 first point per layer. Kept, gzipped, while the file is unchanged
    (a file whose metadata has no modified time is built each time and not kept). Returns (raw bytes, gzipped bytes)."""
    if read is not None:
        return _build_toolpath(read, everything)
    key = (file, everything)
    with _toolpath_lock:
        building = _toolpath_building.setdefault(key, _threading.Lock())
    with building:   # two phones on a cold cache: the second waits and gets the first one's result
        with moonraker("GET", "/server/files/metadata?filename=" + urllib.parse.quote(file), timeout=10) as r:
            meta = json.load(r)["result"]
        stamp = meta.get("modified")
        with _toolpath_lock:
            hit = _toolpath.get(key)
        if stamp is not None and hit and hit[0] == stamp:
            return hit[1]
        if (meta.get("size") or 0) > TOOLPATH_MAX:
            raise ValueError(f"the file is {meta['size'] // 1048576} MB, over the {TOOLPATH_MAX // 1048576} MB the 3D view reads")
        out = _build_toolpath(moonraker("GET", "/server/files/gcodes/" + urllib.parse.quote(file), timeout=300), everything)
        if stamp is not None:
            with _toolpath_lock:
                while len(_toolpath) >= 4 and key not in _toolpath:   # the printing file's outline and a few previews
                    _toolpath.pop(next(iter(_toolpath)), None)
                _toolpath[key] = (stamp, out)
        return out


def _build_toolpath(read, everything):
    import array
    import gzip
    import struct
    x = y = z = e = 0.0
    abs_e = abs_xyz = True
    tool, keep, typed, last = 0, False, False, None
    pts, tools, starts, layers = array.array("h"), bytearray(), bytearray(), []
    marked, pending = False, None   # the slicer's ;Z: layer markers, when the file has them (vase mode: one long polyline)
    clamp = lambda v: max(-32768, min(32767, round(v * 100)))   # noqa: E731
    with read as f:
        for raw in f:
            if raw[:3] == b";Z:":
                try:
                    marked, pending = True, float(raw[3:])
                except ValueError:
                    pass
                continue
            if raw[:6] == b";TYPE:":
                typed, keep, last = True, everything or raw[6:].strip() in TOOLPATH_KEEP, None
                continue
            line = raw.split(b";", 1)[0].strip()
            if not line:
                continue
            c = line[:1]
            if c == b"T" and line[1:2].isdigit():
                tool, last = int(line[1:].split()[0]) & 15, None
                continue
            if c not in (b"G", b"M"):
                continue
            w = line.split()
            cmd = w[0]
            if cmd in (b"M82", b"M83"):
                abs_e = cmd == b"M82"
                continue
            if cmd in (b"G90", b"G91"):
                abs_xyz = cmd == b"G90"
                continue
            if cmd == b"G92":
                for a in w[1:]:
                    if a[:1] == b"E":
                        e = float(a[1:] or 0)
                continue
            if cmd not in (b"G0", b"G1", b"G2", b"G3"):
                continue
            nx, ny, nz, de = x, y, z, 0.0
            for a in w[1:]:
                k = a[:1]
                try:
                    v = float(a[1:])
                except ValueError:
                    continue
                if k == b"X":
                    nx = v if abs_xyz else x + v
                elif k == b"Y":
                    ny = v if abs_xyz else y + v
                elif k == b"Z":
                    nz = v if abs_xyz else z + v
                elif k == b"E":   # as in Klipper: G91 makes E relative too
                    if abs_xyz and abs_e:
                        de, e = v - e, v
                    else:
                        de = v
            if de > 0 and (nx != x or ny != y) and (keep or not typed):
                if last != (x, y, z):   # a new polyline starts where this move starts
                    if not marked and (not layers or abs(z - layers[-1][0]) > 0.005):
                        layers.append((z, len(tools)))
                    if pending is not None:
                        layers.append((pending, len(tools)))
                        pending = None
                    pts.extend((clamp(x), clamp(y), clamp(z)))
                    tools.append(tool)
                    starts.append(1)
                elif pending is not None:   # a new layer mid-polyline (vase mode): it starts at the previous point
                    layers.append((pending, len(tools) - 1))
                    pending = None
                pts.extend((clamp(nx), clamp(ny), clamp(nz)))
                tools.append(tool)
                starts.append(0)
                last = (nx, ny, nz)
            elif nx != x or ny != y or nz != z:
                last = None
            x, y, z = nx, ny, nz
    n, nl = len(tools), len(layers)
    if sys.byteorder != "little":
        pts.byteswap()
    raw = (b"WTP1" + struct.pack("<II", n, nl) + pts.tobytes() + bytes(tools) + bytes(starts)
           + struct.pack(f"<{nl}f", *[a for a, _ in layers]) + struct.pack(f"<{nl}I", *[b for _, b in layers]))
    return raw, gzip.compress(raw, 6)


def frames(job=""):
    """The layer photos printer.py watch saved: the jobs newest first, or one job's photos in order."""
    import printer
    root = printer.FRAMES
    try:
        jobs = sorted((d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)) and not d.startswith(".")),
                      key=lambda d: -os.path.getmtime(os.path.join(root, d)))
    except OSError:
        return {"jobs": [], "frames": []}
    def has_pics(d):
        try:
            return any(f.endswith(".jpg") for f in os.listdir(os.path.join(root, d)))
        except OSError:
            return False
    with_pics = [d for d in jobs if has_pics(d)]
    job = job if job in jobs else (with_pics[0] if with_pics else "")   # default: the newest print that has a photo
    try:
        pics = sorted(f for f in os.listdir(os.path.join(root, job)) if f.endswith(".jpg")) if job else []
    except OSError:   # removed between the two listings
        pics = []
    out = []
    for f in pics:
        m = re.match(r"(\d{8})-(\d{2})(\d{2})\d{2}-layer(\d+)\.jpg$", f)
        out.append({"name": f, "url": f"/frames/{urllib.parse.quote(job)}/{f}",
                    "time": f"{m.group(2)}:{m.group(3)}" if m else "", "layer": int(m.group(4)) if m else None})
    video = f"/frames/{urllib.parse.quote(job)}/timelapse.mp4" if job and os.path.isfile(os.path.join(root, job, "timelapse.mp4")) else None
    return {"jobs": jobs, "job": job, "frames": out, "video": video}


def wake_camera():
    """At most every 5 s: if the camera still is stale, ask the printer to refresh it (printer.wake_camera)."""
    if time.time() - _last_wake[0] < 5:
        return
    _last_wake[0] = time.time()
    import printer
    printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
    try:
        printer.wake_camera()
    except OSError:
        pass


def moonraker(method, path, body=None, headers=None, timeout=30):
    req = urllib.request.Request(CFG["moonraker"] + path, data=body, method=method, headers=headers or {})
    return urllib.request.urlopen(req, timeout=timeout)


VIEW_GAP = 20   # mm between the nozzle and the top of the tallest thing on the plate when the bed comes up to the camera


def view_height(tallest=None, last_height=None):
    """The Z to raise the bed to so the plate is in the camera's view: the tallest thing on it (said by a person, else the
    last print's height) plus VIEW_GAP, never below 25 mm and never above 250 (the U1's Z runs 0 at the nozzle to 275 at
    the bottom). Raises ValueError for a height that does not make sense."""
    h = tallest if tallest is not None else (last_height or 0)
    h = float(h)
    if not 0 <= h <= 230:
        raise ValueError("the tallest thing on the plate is 0 to 230 mm")
    return round(min(250.0, max(25.0, h + VIEW_GAP)), 1)


LAST_Z = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "last-z.json")


def remember_z(z=None):
    """Keep the bed's last known Z (from the printer while Z is homed and nothing is printing, or a move Workshop just
    made). With the motors off the bed can only sink (Z grows), never rise, so the true Z is at or past this: a safe
    start for raising it without homing (Khalid, 22 Nov 2026). Unknown if someone winds the bed up by hand while the
    motors are off. Readings during a print are not kept: PRINT_END or a cancel moves the bed after the last one (8 Dec
    2026 review)."""
    if z is None:
        try:
            with moonraker("GET", "/printer/objects/query?toolhead=homed_axes,position&print_stats=state", timeout=5) as r:
                st = json.load(r)["result"]["status"]
            th = st["toolhead"]
        except (OSError, ValueError, KeyError):
            return
        if "z" not in th.get("homed_axes", "") or (st.get("print_stats") or {}).get("state") in ("printing", "paused"):
            return
        z = th["position"][2]
    try:
        os.makedirs(os.path.dirname(LAST_Z), exist_ok=True)
        json.dump({"z": round(float(z), 2), "t": time.time(), "known": True}, open(LAST_Z, "w"))
    except OSError:
        pass


def motors_off_if_idle():
    """After a failed bed move from an asserted position: motors off, so it is never taken for a measured one, but
    never under a print that started meanwhile."""
    try:
        with moonraker("GET", "/printer/objects/query?print_stats=state", timeout=5) as r:
            if json.load(r)["result"]["status"]["print_stats"]["state"] in ("printing", "paused"):
                return
        moonraker("POST", "/printer/gcode/script?script=M84", timeout=30).read()
    except (OSError, ValueError, KeyError):
        pass


def forget_z():
    """Nobody knows where the bed is any more: a job ended (PRINT_END or a cancel moved it and turned the motors off),
    Workshop has just started (the printer may have been used meanwhile), or a bed move failed partway. Until someone
    homes, or Workshop parks the bed itself, nothing moves it from memory (8 Dec 2026 review)."""
    try:
        os.makedirs(os.path.dirname(LAST_Z), exist_ok=True)
        json.dump({"z": None, "t": time.time(), "known": False}, open(LAST_Z, "w"))
    except OSError:
        pass


def known_z():
    try:
        return float(json.load(open(LAST_Z))["z"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


BED_LOCK = _threading.Lock()   # one bed move at a time: two reading the same remembered Z and both moving from it would
                               # move twice the distance, into the head (8 Dec 2026 review, P0). Starts wait for it too.


class BedBusy(Exception):
    pass


def trusted_z():
    """The remembered Z when Workshop still vouches for it (remember_z since the last forget_z), else None: then homing
    (Z homes downwards, away from the head) is the safe way to find the bed. Workshop's own word, no clocks compared."""
    try:
        d = json.load(open(LAST_Z))
        return float(d["z"]) if d.get("known") is True and d.get("z") is not None else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def view_bed(tallest=None):
    if not BED_LOCK.acquire(blocking=False):
        raise BedBusy("the bed is already moving; try again in a moment")
    try:
        return _view_bed(tallest)
    finally:
        BED_LOCK.release()


def _view_bed(tallest=None):
    """Bring the bed up to the camera (Khalid, 22 Nov 2026: Claude must always be able to see the plate). The U1 homes Z
    DOWN (endstop at 275 mm, the bottom), so homing moves the bed away from the nozzle and cannot crush a part; then the
    bed rises to view_height(), which stays VIEW_GAP above the tallest thing on the plate. Idle only; homes first when the
    printer is not homed (after a print the motors are off). Returns {"z", "homed"}."""
    with moonraker("GET", "/printer/objects/query?print_stats=state&toolhead=homed_axes", timeout=5) as r:
        st = json.load(r)["result"]["status"]
    if st["print_stats"]["state"] in ("printing", "paused"):
        raise PermissionError("a job is running; the bed is already where the print needs it")
    last = None
    try:
        with moonraker("GET", "/server/history/list?limit=1&order=desc", timeout=5) as r:
            last = json.load(r)["result"]["jobs"][0].get("metadata", {}).get("object_height")
    except (OSError, ValueError, KeyError, IndexError):
        pass
    if tallest is None and last is None:
        raise ValueError("no last print to size the gap from: say how tall the tallest thing on the plate is")
    if tallest is not None:
        tallest = _num(tallest, "tallest_mm")
        if last and bed().get("state") != "clear":   # the last part may still be there: a smaller word can't lower the gap
            tallest = max(tallest, float(last))
    z = view_height(tallest, last)
    homed = "z" in st["toolhead"].get("homed_axes", "")
    k = trusted_z()
    if not homed and k is not None and z < k:   # raise only, from a Z the bed is at or below: no homing, Z only
        try:
            for cmd in (f"SET_KINEMATIC_POSITION Z={k}", "G90", f"G1 Z{z} F600", "M400", "M84"):
                moonraker("POST", "/printer/gcode/script?script=" + urllib.parse.quote(cmd), timeout=120).read()
        except BaseException:
            forget_z()
            motors_off_if_idle()
            raise
        remember_z(z)
        return {"z": z, "homed": False}
    if not homed:
        moonraker("POST", "/printer/gcode/script?script=G28", timeout=180).read()
    for cmd in ("G90", f"G1 Z{z} F900", "M400"):   # M400: the caller's photo waits for the bed (26 Nov: from Z200 it took ~12 s)
        moonraker("POST", "/printer/gcode/script?script=" + urllib.parse.quote(cmd), timeout=120).read()
    remember_z(z)
    return {"z": z, "homed": not homed}


LOWER_MAX = 250   # Z's endstop is at 275 (the bottom); the remembered Z can be a little under the true one, so stop short


def lower_bed(z=200.0):
    if not BED_LOCK.acquire(blocking=False):
        raise BedBusy("the bed is already moving; try again in a moment")
    try:
        return _lower_bed(z)
    finally:
        BED_LOCK.release()


def _lower_bed(z=200.0):
    """Lower the bed without homing (Khalid, 2 Dec 2026), the reverse of view_bed(): from the remembered Z, down only, to
    z (default 200, where PRINT_END parks it), never past LOWER_MAX. Idle only; Z only; motors off again so any real
    move still homes first. Unhomed and nothing remembered: refuses (homing is then the safe way down, Z homes
    downwards). Returns {"z", "moved"}."""
    z = float(z)
    if not 0 < z <= LOWER_MAX:
        raise ValueError(f"lower the bed to 1 to {LOWER_MAX} mm")
    with moonraker("GET", "/printer/objects/query?print_stats=state&toolhead=homed_axes,position", timeout=5) as r:
        st = json.load(r)["result"]["status"]
    if st["print_stats"]["state"] in ("printing", "paused"):
        raise PermissionError("a job is running; the bed is where the print needs it")
    homed = "z" in st["toolhead"].get("homed_axes", "")
    k = st["toolhead"]["position"][2] if homed else trusted_z()
    if k is None:
        raise ValueError("the bed's height is not known: home the printer instead (Z homes downwards, away from the head)")
    if z <= k:
        return {"z": round(k, 1), "moved": False}   # already there or lower: down only, never up
    cmds = ["G90", f"G1 Z{z} F900", "M400"] if homed else [f"SET_KINEMATIC_POSITION Z={k}", "G90", f"G1 Z{z} F900", "M400", "M84"]
    try:
        for cmd in cmds:
            moonraker("POST", "/printer/gcode/script?script=" + urllib.parse.quote(cmd), timeout=120).read()
    except BaseException:
        forget_z()
        if not homed:
            motors_off_if_idle()
        raise
    remember_z(z)
    return {"z": z, "moved": True}


BED_FLOOR = 10   # the closest the bed comes to the head even with the plate cleared: a scraper or a purge blob may be left


def _num(v, name):
    """A JSON number only: true/false and strings are refused (float(True) is 1.0; review, 8 Dec 2026)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{name} is a number")
    v = float(v)
    if v != v:
        raise ValueError(f"{name} is a number")
    return v


def bed_height():
    """Where the bed is and how far it may go: {"z", "source": "homed" | "remembered" | None, "min", "max",
    "part_unknown", "busy"}. z is None unless homed or remembered since the last job ended (trusted_z). min keeps
    VIEW_GAP over what may be on the plate: the last print's height unless the bed was cleared. part_unknown: something
    may be on the plate and its height can't be read, so the bed may not rise without tallest_mm."""
    with moonraker("GET", "/printer/objects/query?print_stats=state&toolhead=homed_axes,position", timeout=5) as r:
        st = json.load(r)["result"]["status"]
    homed = "z" in st["toolhead"].get("homed_axes", "")
    z = st["toolhead"]["position"][2] if homed else trusted_z()
    tallest, unknown = 0.0, False
    if bed().get("state") != "clear":   # a part, or a dryer's spools, may still be on the plate
        try:
            with moonraker("GET", "/server/history/list?limit=1&order=desc", timeout=5) as r:
                tallest = float(json.load(r)["result"]["jobs"][0].get("metadata", {}).get("object_height") or 0)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            tallest = 0.0
        unknown = not tallest > 0
    lo = round(max(BED_FLOOR, tallest + VIEW_GAP), 1) if tallest > 0 else float(BED_FLOOR)
    return {"z": None if z is None else round(float(z), 2), "source": ("homed" if homed else "remembered" if z is not None else None),
            "min": lo, "max": LOWER_MAX, "tallest": tallest, "part_unknown": unknown,
            "busy": st["print_stats"]["state"] in ("printing", "paused")}


def move_bed(z=None, by=None, tallest=None):
    """Move the bed up or down freely WITHOUT homing (Khalid, 8 Dec 2026: "control the z axis freely without having to
    home it"). From the homed Z, or the remembered one if it was written after the last job ended (trusted_z). Z only,
    idle only, one move at a time (BED_LOCK). Never closer than bed_height()["min"]: VIEW_GAP over the last print
    unless the bed was cleared, BED_FLOOR at least; tallest_mm can only raise that. Never past LOWER_MAX. With an
    unknown part on the plate the bed only goes down unless tallest_mm is given. Unhomed, the motors go off again
    after, whatever happens. Returns {"z", "moved", "source", "min", "max"}."""
    if (z is None) == (by is None):
        raise ValueError("give z_mm (where to) or by_mm (how far: minus is up, towards the head)")
    z = None if z is None else _num(z, "z_mm")
    by = None if by is None else _num(by, "by_mm")
    t = None if tallest is None else _num(tallest, "tallest_mm")
    if t is not None and not 0 <= t <= 230:
        raise ValueError("the tallest thing on the plate is 0 to 230 mm")
    if not BED_LOCK.acquire(blocking=False):
        raise BedBusy("the bed is already moving; try again in a moment")
    try:
        h = bed_height()
        if h["busy"]:
            raise PermissionError("a job is running; the bed is where the print needs it")
        if h["z"] is None:
            raise ValueError("nobody knows where the bed is since the last print: home the printer once "
                             "(Z homes downwards, away from the head)")
        lo = h["min"] if not t else max(h["min"], round(t + VIEW_GAP, 1))   # tallest_mm only ever raises the limit
        want = z if z is not None else h["z"] + by
        want = float(round(min(LOWER_MAX, max(lo, want)), 2))
        if want < h["z"] and h["part_unknown"] and not t:
            raise ValueError("something may be on the plate and its height is not known: say how tall it is (tallest_mm) "
                             "or tap I took it off, then raise the bed")
        if abs(want - h["z"]) < 0.05:
            return {"z": h["z"], "moved": False, "source": h["source"], "min": lo, "max": LOWER_MAX}

        def g(cmd):
            moonraker("POST", "/printer/gcode/script?script=" + urllib.parse.quote(cmd), timeout=120).read()
        if h["source"] == "homed":
            try:
                for cmd in ("G90", f"G1 Z{want} F900", "M400"):
                    g(cmd)
            except BaseException:
                forget_z()
                raise
        else:
            try:
                for cmd in (f"SET_KINEMATIC_POSITION Z={h['z']}", "G90", f"G1 Z{want} F900", "M400"):
                    g(cmd)
                remember_z(want)   # the move is done; an M84 that fails after it doesn't leave the old height standing
            except BaseException:
                forget_z()   # it may have moved partway: the old height is wrong now
                raise
            finally:   # motors off again, so a position Workshop only asserted is never taken for a measured one,
                try:   # but never under a print that started meanwhile
                    with moonraker("GET", "/printer/objects/query?print_stats=state", timeout=5) as r:
                        running = json.load(r)["result"]["status"]["print_stats"]["state"] in ("printing", "paused")
                except (OSError, ValueError, KeyError):
                    running = False
                if not running:
                    g("M84")
        remember_z(want)
        return {"z": want, "moved": True, "source": h["source"], "min": lo, "max": LOWER_MAX}
    finally:
        BED_LOCK.release()


LIFT_MAX_PART = 190   # PRINT_END sends the bed to Z200 only when the last layer is under Z195


def lift_after_print(file, wait=120):
    """After a completed print, bring the bed up to the camera WITHOUT homing (Khalid, 22 Nov 2026: a full G28 to look at
    the plate is wrong). The U1's PRINT_END lowers the bed to Z200 and then M84 turns the motors off, so the printer no
    longer knows Z. The bed cannot rise by itself (it only sinks), so it is at Z200 or lower: tell the printer Z=200, rise
    to view_height(part), motors off again so any real move still homes first. Z only; X and Y never move. Completed
    prints only, parts up to LIFT_MAX_PART tall. Returns the Z it rose to, or None when it did nothing."""
    try:
        with moonraker("GET", "/server/files/metadata?filename=" + urllib.parse.quote(file or ""), timeout=10) as r:
            h = json.load(r)["result"].get("object_height")
    except (OSError, ValueError, KeyError):
        return None
    if h is None or not 0 < float(h) <= LIFT_MAX_PART:
        return None
    end = time.time() + wait
    while time.time() < end:   # PRINT_END's moves and M84 finish first
        with moonraker("GET", "/printer/objects/query?print_stats=state&idle_timeout=state&toolhead=homed_axes", timeout=5) as r:
            st = json.load(r)["result"]["status"]
        if st["print_stats"]["state"] != "complete":
            return None   # someone started something
        if st["idle_timeout"]["state"] != "Printing" and not st["toolhead"].get("homed_axes"):
            break
        time.sleep(3)
    else:
        return None
    if not BED_LOCK.acquire(blocking=False):   # someone is moving the bed: leave it to them (review, 8 Dec 2026)
        return None
    try:
        with moonraker("GET", "/printer/objects/query?print_stats=state&toolhead=homed_axes", timeout=5) as r:
            st = json.load(r)["result"]["status"]
        if st["print_stats"]["state"] != "complete" or st["toolhead"].get("homed_axes") or trusted_z() is not None:
            return None   # homed, restarted or already moved by someone since PRINT_END: Z200 is no longer where it is
        z = view_height(float(h))
        try:
            for cmd in ("SET_KINEMATIC_POSITION Z=200", "G90", f"G1 Z{z} F600", "M400", "M84"):
                moonraker("POST", "/printer/gcode/script?script=" + urllib.parse.quote(cmd), timeout=120).read()
        except BaseException:
            forget_z()   # it may have moved partway: nobody knows where the bed is now
            motors_off_if_idle()
            raise
        remember_z(z)
    finally:
        BED_LOCK.release()
    record(f"bed up to the camera at Z{z} without homing", file, who="photo watch")
    return z


BED_BOTTOM = 270.0   # PRINT_END's own lowest park (move_z_max_heigh 270.5); the U1's Z ends at 275


def bed_down_after_print(file):
    """Khalid, 11 Dec 2026: once the finished-part photos are taken, the bed goes all the way down so the part comes off
    easily. Only from a Z Workshop vouches for (its own lift for the photo), only while the finished print is still the
    last thing that happened, Z only, motors off after. None when it did not move."""
    z = trusted_z()
    if z is None or z >= BED_BOTTOM:
        return None
    if not BED_LOCK.acquire(blocking=False):   # someone is moving the bed: leave it to them
        return None
    try:
        with moonraker("GET", "/printer/objects/query?print_stats=state&toolhead=homed_axes", timeout=5) as r:
            st = json.load(r)["result"]["status"]
        if st["print_stats"]["state"] != "complete" or st["toolhead"].get("homed_axes") or trusted_z() != z:
            return None   # a new job, a home or another move since the photo: z is no longer where the bed is
        try:
            for cmd in (f"SET_KINEMATIC_POSITION Z={z}", "G90", f"G1 Z{BED_BOTTOM:g} F600", "M400", "M84"):
                moonraker("POST", "/printer/gcode/script?script=" + urllib.parse.quote(cmd), timeout=120).read()
        except BaseException:
            forget_z()
            motors_off_if_idle()
            raise
        remember_z(BED_BOTTOM)
    finally:
        BED_LOCK.release()
    record(f"bed all the way down (Z{BED_BOTTOM:g}) after the finished-part photos", file, who="photo watch")
    return BED_BOTTOM


GALLERY = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "gallery")


def gallery_skipped():
    """Prints someone asked not to photograph for the gallery (e.g. a personal piece with a name on it)."""
    try:
        return set(l.strip() for l in open(os.path.join(GALLERY, "skip.txt"), encoding="utf-8") if l.strip())
    except OSError:
        return set()


def gallery_snap(file, settle=3):
    """One photo of a finished part with the bed up at the camera, kept for the History gallery. Read-only on the printer.
    None for a print on the skip list."""
    import printer
    if os.path.basename(file or "") in gallery_skipped():
        return None
    time.sleep(settle)   # the bed has just stopped moving
    os.makedirs(GALLERY, exist_ok=True)
    name = time.strftime("%Y%m%d-%H%M%S-") + re.sub(r"[^\w-]", "_", os.path.splitext(os.path.basename(file or "print"))[0]) + ".jpg"
    printer.snap(os.path.join(GALLERY, name))
    with open(os.path.join(GALLERY, "gallery.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.time(), "file": file, "photo": name, "for": ""}) + "\n")
    return name


def shelf():
    """The family shelf (--shelf, a JSON list of {"title", "file", "note"}): tried and tested prints anyone can ask for,
    shown first on Designs (Khalid, 8 Dec 2026). "file" is a G-code already on the printer, or empty for one that can
    only be asked for. Kept outside the repo, because it names the family's own things."""
    if not CFG.get("shelf"):
        return []
    try:
        rows = json.load(open(CFG["shelf"], encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and str(r.get("title", "")).strip():
            f = os.path.basename(str(r.get("file") or ""))
            out.append({"title": str(r["title"]).strip()[:80], "file": f if f.lower().endswith(".gcode") else "",
                        "note": str(r.get("note") or "").strip()[:160],
                        "design": re.sub(r"[^A-Za-z0-9._-]", "", str(r.get("design") or ""))[:60]})   # a Make it yours design
    return out[:24]


def gallery(photo=None, who_for=None):
    """The finished-part photos, newest first; photo + who_for tags who that part was for."""
    log = os.path.join(GALLERY, "gallery.jsonl")
    try:
        rows = [json.loads(l) for l in open(log, encoding="utf-8") if l.strip()]
    except (OSError, ValueError):
        rows = []
    if photo is not None:
        hit = next((r for r in rows if r["photo"] == photo), None)
        if not hit:
            raise ValueError("no such photo")
        hit["for"] = str(who_for or "")[:60]
        with open(log + ".part", "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        os.replace(log + ".part", log)
    return rows[::-1]


HEATERS = {"T0": "extruder", "T1": "extruder1", "T2": "extruder2", "T3": "extruder3", "bed": "heater_bed"}
LIMITS = {"x": (0.0, 271.0), "y": (0.0, 335.0)}
FANS = {"part": None, "cavity": "cavity_fan", "exhaust": "exhaust_fan", "circulation": "circulation_fan"}
CALIBRATIONS = {"shaper": ("SHAPER_CALIBRATE", "input shaping: the head shakes in X and Y for a few minutes"),
                "offsets": ("XYZ_OFFSET_CALIBRATE_ALL", "tool head offsets: each head touches the calibration point"),
                "mesh": ("BED_MESH_CALIBRATE", "bed mesh: the probe touches the whole bed"),
                "screws": ("AUTO_SCREWS_TILT_ADJUST", "bed tilt: probes the screw corners and says how far to turn each")}
RAW_NEVER = re.compile(r"^(SAVE_CONFIG|FIRMWARE_RESTART|RESTART|FORCE_MOVE|SET_KINEMATIC_POSITION|SET_STEPPER_ENABLE|STEPPER_BUZZ|"
                       r"Z_ENDSTOP_CALIBRATE|Z_OFFSET_APPLY|M500|M502)\b", re.I)
# a file started by a raw command skips the bed, snapshot and heads checks (round review, 25 Nov: SDCARD_PRINT_FILE or
# M23 then M24 went straight to Klipper on an idle printer)
RAW_START = re.compile(r"^(SDCARD_PRINT_FILE|M23|M24|M32)\b", re.I)
RAW_START_WHY = "start prints from Files or the queue, after the bed check, not as a G-code command"


def gcode_name(line):
    """The command name, read the way Klipper's gcode.py splits a line (upper case, the first run of letters plus what
    follows up to the next letter), so "M 24" is checked as M24. None, and so refused, when anything but spaces comes
    before the first letter or the line starts with N (a line number in Klipper, which then runs the next word).
    Refusing more than Klipper would run is the safe side."""
    p = re.split(r"([A-Z_]+|[A-Z*/])", line.strip().upper())
    if len(p) < 3 or p[0].strip() or p[1] == "N":   # Klipper treats a leading N as a line number whatever follows it
        return None                                   # ("N SAVE_CONFIG", "N- M24" run the next word): refuse, never guess
    return p[1] + p[2].strip()


def raw_refusal(line):
    """Why a raw G-code line is never sent through Workshop, or None."""
    name = gcode_name(line)
    if name is None:
        return "start the command with its name (no line number or other prefix)"
    if RAW_NEVER.match(name):
        return "that rewrites the printer's setup or forces a motor: do it on the printer itself"
    if RAW_START.match(name):
        return RAW_START_WHY
    return None


def control(req):
    """One printer action from the page or Claude, with the same rules for both. Returns (status, dict).
    Idle only (light and part fan excepted); moves need the printer homed and keep Z VIEW_GAP over the tallest thing."""
    act = str(req.get("action", ""))
    def st():
        with moonraker("GET", "/printer/objects/query?print_stats=state&toolhead=homed_axes,position", timeout=5) as r:
            return json.load(r)["result"]["status"]
    def g(cmd, timeout=60):
        moonraker("POST", "/printer/gcode/script?script=" + urllib.parse.quote(cmd), timeout=timeout).read()
    if act == "resume":   # the page's Resume and printer_resume: only when the printer will take it, else say why
        import printer
        with moonraker("GET", "/printer/objects/query?print_stats&pause_resume&machine_state_manager", timeout=5) as r:
            s0 = json.load(r)["result"]["status"]
        h = printer.hold(s0)
        if not h["can_resume"]:
            return 409, {"error": "Not resumed: " + h["waiting"] + ".", "why": h["why"]}
        waiting = [k for k, e in _WATCH_PAUSED.items() if len(e) > 2 and not e[2]]
        if waiting and req.get("person_checked") is not True:   # an unanswered photo-watch pause
            return 409, {"error": "Not resumed: the photo watch paused it. A person looks at the part (camera or in person) and "
                                  "says carry on first (person_checked).", "why": h["why"]}
        if ((s0.get("print_stats") or {}).get("exception") or {}).get("id") == 532 and req.get("person_checked") is not True:
            return 409, {"error": "Not resumed: the printer's detector paused it. A person looks at the part (camera or in person) and "
                                  "says carry on first (person_checked).", "why": h["why"]}
        g("RESUME", timeout=120)
        for k in waiting:
            e = _WATCH_PAUSED.get(k)
            if e:
                watch_paused(k, (*e[:2], True))
        return 200, {"done": "resumed" + (" after: " + h["why"] if h["why"] else "")}
    if act == "detector":   # the printer's own camera checks; saved on the printer, so it stays until changed back
        on, sens = req.get("spaghetti"), req.get("sensitivity")
        if on is None and sens is None:
            return 400, {"error": "give spaghetti (true or false) and/or sensitivity (low or high)"}
        if on is not None and not isinstance(on, bool):   # the string "false" is truthy: only a real true or false
            return 400, {"error": "spaghetti is true or false"}
        if sens is not None and sens not in ("low", "high"):
            return 400, {"error": "sensitivity is low or high"}
        cmd = "DEFECT_DETECTION_CONFIG" + (f" NOODLE_ENABLE={int(bool(on))}" if on is not None else "") + (f" NOODLE_SENSITIVITY={sens}" if sens else "")
        g(cmd)
        return 200, {"done": "spaghetti detector " + ", ".join(x for x in (("on" if on else "off") if on is not None else "", sens and sens + " sensitivity") if x)}
    s = st()
    busy = s["print_stats"]["state"] in ("printing", "paused")
    if act == "fan":
        fan, pct = str(req.get("fan", "part")), float(req.get("percent", -1))
        if fan not in FANS or not 0 <= pct <= 100:
            return 400, {"error": "fan is part, cavity, exhaust or circulation; percent 0 to 100"}
        if busy and fan != "part":
            return 409, {"error": "a job is running; only the part fan can change mid-print"}
        g(f"M106 S{round(pct * 2.55)}" if fan == "part" else f"SET_FAN_SPEED FAN={FANS[fan]} SPEED={pct / 100:.2f}")
        return 200, {"done": f"{fan} fan {pct:.0f}%"}
    if busy:
        return 409, {"error": "a job is running; that waits until it ends"}
    if act == "heat":
        h, c = str(req.get("heater")), float(req.get("celsius", -1))
        top = 110 if h == "bed" else 300
        if h not in HEATERS or not 0 <= c <= top:
            return 400, {"error": f"heater is T0 to T3 or bed; {h} takes 0 to {top} C"}
        g(f"SET_HEATER_TEMPERATURE HEATER={HEATERS[h]} TARGET={c:g}")
        return 200, {"done": f"{h} {'off' if not c else f'to {c:g} C'}"}
    if act == "move":
        if s["toolhead"].get("homed_axes") != "xyz":
            return 409, {"error": "not homed: bring the bed into view (it homes safely) or home first"}
        pos = dict(zip("xyz", s["toolhead"]["position"][:3]))
        want = {}
        for ax in "xyz":
            if req.get(ax) is not None:
                want[ax] = float(req[ax]) + (pos[ax] if req.get("relative") else 0)
        if not want:
            return 400, {"error": "give x, y and/or z"}
        for ax in ("x", "y"):
            if ax in want and not LIMITS[ax][0] <= want[ax] <= LIMITS[ax][1]:
                return 400, {"error": f"{ax.upper()} stays between {LIMITS[ax][0]:g} and {LIMITS[ax][1]:g} mm"}
        if "z" in want:
            tall = req.get("tallest_mm")
            if tall is None:
                try:
                    with moonraker("GET", "/server/history/list?limit=1&order=desc", timeout=5) as r:
                        tall = json.load(r)["result"]["jobs"][0].get("metadata", {}).get("object_height")
                except (OSError, ValueError, KeyError, IndexError):
                    tall = None
            if tall is None:
                return 400, {"error": "say how tall the tallest thing on the plate is (tallest_mm) before raising the bed"}
            try:
                tall = float(tall)
            except (TypeError, ValueError):
                tall = float("nan")
            if not 0 <= tall <= 230:   # a negative or NaN height took the 20 mm gap away (22 Nov 2026 review)
                return 400, {"error": "the tallest thing on the plate is 0 to 230 mm"}
            low = max(5.0, tall + VIEW_GAP)
            if not low <= want["z"] <= 275:
                return 400, {"error": f"Z stays between {low:g} and 275 mm: the nozzle keeps {VIEW_GAP} mm over {float(tall):g} mm on the plate"}
        g("G90")
        g("G1 " + " ".join(f"{ax.upper()}{v:.2f}" for ax, v in want.items()) + f" F{int(float(req.get('speed', 50)) * 60)}")
        return 200, {"done": "moved to " + ", ".join(f"{ax.upper()} {v:.1f}" for ax, v in want.items())}
    if act == "calibrate":
        k = str(req.get("which", ""))
        if k not in CALIBRATIONS:
            return 400, {"error": "which is " + ", ".join(CALIBRATIONS)}
        if req.get("nothing_in_the_way") is not True:
            return 400, {"error": "calibration moves the head and bed: confirm the plate is clear (nothing_in_the_way)"}
        if s["toolhead"].get("homed_axes") != "xyz":
            g("G28", timeout=180)
        g(CALIBRATIONS[k][0], timeout=900)
        return 200, {"done": f"{CALIBRATIONS[k][1]}: finished; the result is in the console"}
    if act == "gcode":
        cmd = str(req.get("command", "")).strip()
        if not cmd or "\n" in cmd or "\r" in cmd or len(cmd) > 200:
            return 400, {"error": "one command, under 200 characters"}
        why = raw_refusal(cmd)
        if why:
            return 400, {"error": why}
        g(cmd, timeout=600)
        return 200, {"done": f"sent {cmd}"}
    return 400, {"error": "action is heat, move, fan, calibrate, gcode, resume or detector"}


# What the pages and the MCP may reach on the printer through /moonraker/ (22 Nov 2026 review, P1: every other path,
# firmware_restart, machine/reboot, config uploads, went straight through, mid-print too). Method, path prefix.
PROXY_OK = {
    "GET": ("/printer/objects/query", "/server/job_queue/status", "/server/history/list", "/server/history/totals",
            "/server/files/list", "/server/files/metadata", "/server/files/gcodes/", "/server/files/timelapse/", "/server/gcode_store"),
    "POST": ("/printer/print/start", "/printer/print/pause", "/printer/print/cancel",   # resume only via /api/control (its checks)
             "/printer/gcode/script", "/server/job_queue/job", "/server/job_queue/start", "/server/job_queue/pause",
             "/server/job_queue/jump", "/server/files/upload"),
    "DELETE": ("/server/files/gcodes/", "/server/job_queue/job"),
}


# Every open page polls the printer's status every 2.5 s and the queue every 15 s; with a few family phones and Claude
# watching, the U1's small computer answered the same question many times a second. One answer is shared for a second.
SHARED_POLLS = ("/printer/objects/query", "/server/job_queue/status")
POLL_TTL = 1.0
_poll_cache = {}


_list_cache = [0.0, None]   # the file list behind /api/meta for 10 s; any action drops it
_meta_cache = {}   # (file, modified) -> its Moonraker metadata; a file's metadata never changes until it is replaced


def files_meta(names):
    """Metadata for many G-code files in one answer, for the Files and Queue lists (they asked once per file: 44 round
    trips over a phone's tailnet link). Fetched from the printer in parallel on alm-01's LAN, kept per file version."""
    import concurrent.futures
    t, mods = _list_cache
    if mods is None or time.time() - t > 10:   # the U1's Moonraker is the slow part (5 s for a list mid-print, 24 Nov)
        with moonraker("GET", "/server/files/list?root=gcodes", timeout=15) as r:
            mods = {f["path"]: f.get("modified") for f in json.load(r)["result"]}
        _list_cache[:] = [time.time(), mods]
    want = [n for n in dict.fromkeys(names) if n in mods][:100]

    def one(n):
        key = (n, mods[n])
        if key not in _meta_cache:
            try:
                with moonraker("GET", "/server/files/metadata?filename=" + urllib.parse.quote(n), timeout=15) as r:
                    _meta_cache[key] = json.load(r)["result"]
            except (OSError, ValueError, KeyError):
                return n, {}   # not kept: asked again next time
        return n, _meta_cache[key]
    with concurrent.futures.ThreadPoolExecutor(6) as ex:
        out = {n: with_purge(n, mods[n], m) for n, m in ex.map(one, want)}
    if len(_meta_cache) > 500:   # ponytail: drop everything past 500 versions; a real LRU if the printer ever holds that many
        _meta_cache.clear()
    return out


PURGE_FILE = os.path.join(os.path.expanduser("~"), ".config", "claude-3d-printing", "purge-grams.json")
_purge = {"cache": None, "todo": [], "busy": False, "failed": set()}
_purge_lock = _threading.Lock()


def _purge_cache():
    if _purge["cache"] is None:
        try:
            _purge["cache"] = json.load(open(PURGE_FILE, encoding="utf-8"))
        except (OSError, ValueError):
            _purge["cache"] = {}
    return _purge["cache"]


def purge_grams(file, modified, meta, read=None):
    """Grams per head a file puts into the prime tower (tool-change primes and the tower itself: plastic for the bin), for
    the Files list and Claude's file info. Orca's footer on the U1 profile has no tower total, so the G-code is read once
    (tool_changes counts relative E inside ;TYPE:Prime tower with the file's own filament_density and diameter) and the
    answer kept on disk per file version. A file using one head has no tower and is never read. None: not counted yet
    (pass read= to count now; files_meta queues it for the background reader instead)."""
    used = sum(1 for g in (meta.get("filament_weights") or meta.get("filament_weight") or []) if g and g > 0)
    if used <= 1:
        return {"purge_g": 0.0, "purge_by_head": {}}
    key = f"{file}|{modified}"
    with _purge_lock:
        hit = _purge_cache().get(key)
    if hit is not None or read is None:
        return hit
    r = tool_changes(file, read=read)
    out = {"purge_g": r["tower_g"], "purge_by_head": r["tower_by_head"], "tool_changes": r["total"]}
    with _purge_lock:
        cache = _purge_cache()
        cache[key] = out
        if len(cache) > 1000:   # ponytail: the oldest half goes; a printer holds tens of files, not thousands
            for k in list(cache)[:500]:
                cache.pop(k, None)
        try:
            os.makedirs(os.path.dirname(PURGE_FILE), exist_ok=True)
            write_atomic(PURGE_FILE, json.dumps(cache))
        except OSError:
            pass   # kept in memory; counted again after a restart
    return out


def _printing():
    """True while a print runs or is paused (or the printer can't say): no big downloads from it then."""
    try:
        return _get("/printer/objects/query?print_stats=state", timeout=5)["status"]["print_stats"]["state"] in ("printing", "paused")
    except Exception:
        return True


def _purge_worker():
    while True:
        printing = _printing()   # a network ask: never while holding the lock page requests also take
        with _purge_lock:
            if not _purge["todo"] or printing:   # while printing the U1's Moonraker serves the print: drop the queue,
                _purge["todo"].clear()           # the next page ask after the print queues the files again
                _purge["busy"] = False
                return
            file, modified, meta = _purge["todo"].pop(0)
        try:   # one file at a time: some are 90 MB
            purge_grams(file, modified, meta, read=moonraker("GET", "/server/files/gcodes/" + urllib.parse.quote(file), timeout=600))
        except OSError as e:   # a dropped or cut-short download: not the file's fault, so it is asked for again later
            print(f"purge count for {file} interrupted: {e}", flush=True)
        except Exception as e:   # an odd file: marked so it is not downloaded again, and the worker carries on
            _purge["failed"].add((file, modified))
            print(f"purge count for {file} failed: {e}", flush=True)


def purge_queue(file, modified, meta):
    with _purge_lock:
        if (file, modified) in _purge["failed"] or any(t[0] == file and t[1] == modified for t in _purge["todo"]):
            return
        _purge["todo"].append((file, modified, meta))
        if _purge["busy"]:
            return
        _purge["busy"] = True
    _threading.Thread(target=_purge_worker, daemon=True).start()


def with_purge(name, modified, meta):
    """meta plus purge_g / purge_by_head, or purge_pending while the background reader counts it."""
    if not meta:
        return meta
    p = purge_grams(name, modified, meta)
    if p is None:
        purge_queue(name, modified, meta)
        return {**meta, "purge_pending": (name, modified) not in _purge["failed"]}
    return {**meta, **p}


def proxy_allowed(method, path):
    u = urllib.parse.urlparse(path)
    if ".." in urllib.parse.unquote(u.path) or not any(u.path == x or (x.endswith("/") and u.path.startswith(x)) or u.path.startswith(x + "?")
                                                         for x in PROXY_OK.get(method, ())):
        return False
    root = urllib.parse.parse_qs(u.query).get("root", ["gcodes"])
    if u.path in ("/server/files/list", "/server/files/upload"):   # never the printer's config folder
        return root in (["gcodes"], ["timelapse"]) if u.path.endswith("list") else root == ["gcodes"]
    return True


BODY_MAX = 300 * 1024 * 1024   # the largest request body Workshop reads (uploads are refused above 100 MB anyway)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if CFG.get("verbose"):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def send(self, code, body, ctype="application/json", extra=None):
        # A request refused before its body was read (403, oversize, 404) left that body on the kept-alive connection,
        # where it was parsed as the next request and could pass allowed() (22 Nov 2026 review, P0). Close instead.
        declared = int(self.headers.get("Content-Length") or 0) > 0 or "chunked" in (self.headers.get("Transfer-Encoding") or "").lower()
        if declared and not hasattr(self, "_body"):
            self.close_connection = True
            extra = dict(extra or {}, Connection="close")
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        gz = len(body) > 2048 and ctype.split(";")[0] in ("text/html", "application/json", "text/plain", "application/javascript", "image/svg+xml") \
            and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:   # the page is ~140 KB; a phone on the tailnet loads a quarter of that
            import gzip
            body = gzip.compress(body, 6)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        if not hasattr(self, "_body"):   # read once: guard() looks at it, proxy() forwards it
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                # Caddy sometimes forwards an https request body in chunks with no Content-Length (22 Nov 2026); unread,
                # it stayed in the connection and was taken for the next request ("Unsupported method '{...}POST'")
                parts, total = [], 0
                while True:
                    try:   # a size line is short hex; "-1" or junk would slip under the cap (22 Nov 2026 review)
                        size = int(self.rfile.readline(64).split(b";")[0].strip() or b"0", 16)
                    except ValueError:
                        size = -1
                    total += max(size, 0)
                    if size < 0 or total > BODY_MAX:   # no endless chunked body filling the memory (22 Nov 2026 review)
                        self.close_connection = True
                        parts = []
                        break
                    if size == 0:
                        while self.rfile.readline(1024) not in (b"\r\n", b"\n", b""):   # trailers, then the blank line
                            pass
                        break
                    parts.append(self.rfile.read(size)); self.rfile.readline()
                self._body = b"".join(parts) or None
            else:
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                if n < 0 or n > BODY_MAX:   # never read it (a negative length reads to the end): the connection closes (see send)
                    self._body = None
                    self.close_connection = True
                else:
                    self._body = self.rfile.read(n) if n else None
        return self._body

    def proxy(self, path, timeout=30):
        hdrs = {k: v for k, v in self.headers.items() if k.lower() not in SKIP}
        shared = self.command == "GET" and path.startswith(SHARED_POLLS)
        if shared:
            hit = _poll_cache.get(path)
            if hit and time.time() - hit[0] < POLL_TTL:
                return self.send(hit[1], hit[2], hit[3])
        try:
            r = moonraker(self.command, path, self.body(), hdrs, timeout)
        except urllib.error.HTTPError as e:
            r = e
        except OSError as e:
            return self.send(502, {"error": f"printer unreachable: {e}"})
        ctype = r.headers.get("Content-Type", "application/octet-stream")
        # a 206 without Content-Range is refused by iPhone Safari: the timelapse would neither play nor download (22 Nov)
        keep = {k: r.headers[k] for k in ("Content-Range", "Accept-Ranges", "Content-Disposition") if r.headers.get(k)}
        if ctype.startswith(("video/", "image/", "application/octet-stream")) and r.headers.get("Content-Length"):
            # stream big files as they arrive: the printer sends ~1.4 MB/s, so buffering a 58 MB timelapse kept Safari
            # waiting 40 s for the first byte and it gave up
            self.send_response(r.status)
            for k, v in {"Content-Type": ctype, "Content-Length": r.headers["Content-Length"], "Cache-Control": "no-store", **keep}.items():
                self.send_header(k, v)
            self.end_headers()
            try:
                shutil.copyfileobj(r, self.wfile, 256 * 1024)
            except (BrokenPipeError, ConnectionResetError):   # the viewer seeked or closed the video
                pass
            finally:
                r.close()   # free the printer's connection too (22 Nov 2026 review)
            return
        body = r.read()
        if shared and r.status == 200:
            _poll_cache[path] = (time.time(), r.status, body, ctype)
        self.send(r.status, body, ctype, keep)

    MCP_LOCAL_ONLY = ("printer_upload_model", "printer_send_gcode")   # 22 Nov 2026 review: over HTTP they would read files on alm-01

    def mcp(self):
        """The printer tools as an MCP server over HTTP (Streamable HTTP, stateless, JSON replies), so anyone's Claude
        (Claude Code, the desktop app) can add one address instead of installing printer_mcp.py (Khalid, 22 Nov 2026).
        The same 41 tools and the same safety checks: each call goes back through this server's own pages. The caller's
        name comes from the X-Workshop-User header or ?user= and every action is logged under it."""
        if self.command == "GET":
            return self.send(405, {"error": "POST JSON-RPC to /mcp"}, "application/json", {"Allow": "POST, DELETE"})
        if self.command == "DELETE":
            return self.send(200, {})
        import printer_mcp
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        who = re.sub(r"[^\w .'-]", "", self.headers.get("X-Workshop-User") or (q.get("user") or [""])[0])[:24].strip() or "someone"
        printer_mcp.URL = f"http://127.0.0.1:{self.server.server_address[1]}"
        printer_mcp._who.user = who
        try:
            msgs = json.loads(self.body() or b"null")
        except ValueError:
            return self.send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        batch = isinstance(msgs, list)
        replies = []
        for m in (msgs if batch else [msgs]):
            if not isinstance(m, dict):
                continue
            try:
                name = (m.get("params") or {}).get("name") if m.get("method") == "tools/call" else None
                if name in self.MCP_LOCAL_ONLY:   # it reads a path on the computer running the tools: over HTTP that is alm-01, not the caller's
                    res = {"content": [{"type": "text", "text": f"{name} reads a file on your own computer, so it only works in the "
                                                                "local printer_mcp.py. Over /mcp, put the model in the family designs "
                                                                "or slice it with printer_slice."}], "isError": True}
                else:
                    res = printer_mcp.handle(m)
                    if m.get("method") == "tools/list":
                        res = dict(res, tools=[t for t in res["tools"] if t["name"] not in self.MCP_LOCAL_ONLY])
                if m.get("id") is not None:
                    replies.append({"jsonrpc": "2.0", "id": m["id"], "result": res})
            except LookupError as e:
                replies.append({"jsonrpc": "2.0", "id": m.get("id"), "error": {"code": -32601, "message": f"unknown method {e}"}})
        printer_mcp._who.user = None
        if not replies:
            return self.send(202, b"", "application/json")
        return self.send(200, replies if batch else replies[0], "application/json")

    def allowed(self):
        """Refuse requests another web page could make: the Host must be an IP address, localhost or an --allow-host name
        (stops DNS rebinding), and anything but GET must carry the page's X-Workshop header and a same-origin Origin
        (a custom header forces a CORS preflight, which this server never grants)."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        try:
            ipaddress.ip_address(host)
            host_ok = True
        except ValueError:
            host_ok = host in ("localhost", *CFG["allow_hosts"])
        if not host_ok:
            return False
        if urllib.parse.urlparse(self.path).path == "/mcp":
            # MCP clients (Claude Code, the desktop app) send no X-Workshop header. A web page cannot reach /mcp either:
            # it must send JSON, which forces a CORS preflight this server never grants, and any Origin is refused.
            return self.command in ("GET", "DELETE") or ((self.headers.get("Content-Type") or "").startswith("application/json")
                                                         and not self.headers.get("Origin"))
        if self.command != "GET":
            origin = self.headers.get("Origin")
            host_hdr = self.headers.get("Host", "")   # behind Caddy (workshop.almehdar.co.uk) the page is https
            if self.headers.get("X-Workshop") != "1" or (origin and origin not in ("http://" + host_hdr, "https://" + host_hdr)):
                return False
        return True

    def look(self):
        """A picture of a bench design from four sides in its colours, with its size (tools/look.py), as PNG.
        At most two drawings at once: each starts OpenSCAD, and a page full of images could start dozens."""
        if not _look_slots.acquire(blocking=False):
            return self.send(429, {"error": "busy drawing other designs; try again in a moment"})
        try:
            return self._look()
        finally:
            _look_slots.release()

    def _look(self):
        import subprocess
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        try:
            bench_path = CFG["benches"][int((q.get("bench") or ["0"])[0])]
            d = next(m for m in json.load(open(bench_path, encoding="utf-8"))["models"] if m["id"] == (q.get("id") or [""])[0])
        except (ValueError, IndexError, StopIteration):
            return self.send(404, {"error": "no such design"})
        base = os.path.dirname(bench_path)
        parts = [(os.path.realpath(os.path.join(base, e[1])), e[2]) for e in d["parts"]]
        if not parts or not all(os.path.isfile(f) and f.lower().endswith(".stl") for f, _ in parts):
            return self.send(404, {"error": "this design has no STL parts to draw"})
        with tempfile.TemporaryDirectory() as tmp:
            scad, png = os.path.join(tmp, "d.scad"), os.path.join(tmp, "d.png")
            with open(scad, "w", encoding="utf-8") as f:
                f.write("part = \"all\";\n" + "".join(f'color("{c}") import({json.dumps(stl)}, convexity = 10);\n' for stl, c in parts))
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "look.py"), scad, "--out", png, "--size", "900"],
                               capture_output=True, text=True, timeout=240)
            if r.returncode or not os.path.exists(png):
                return self.send(500, {"error": "could not draw it: " + (r.stderr or r.stdout)[-300:]})
            size = (r.stdout.splitlines() or [""])[0]
            return self.send(200, open(png, "rb").read(), "image/png", {"X-Design-Size": size.replace("size: ", "")})

    def printer_busy(self):
        try:
            with moonraker("GET", "/printer/objects/query?print_stats=state", timeout=5) as r:
                return json.load(r)["result"]["status"]["print_stats"]["state"] in ("printing", "paused")
        except (OSError, ValueError, KeyError):
            return True   # unknown counts as busy: refuse rather than guess

    def describe(self, path):
        """(what, detail) for the activity log when a request changes something on the printer, else None."""
        q = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
        one = lambda k: (q.get(k) or [""])[0]
        if self.command == "POST" and path.startswith("/server/job_queue/jump"):
            return "moved to the front of the queue", one("job_id")
        if self.command == "POST":
            for key, what in (("/printer/print/start", "started"), ("/printer/print/pause", "paused"), ("/printer/print/resume", "resumed"),
                              ("/printer/print/cancel", "cancelled"), ("/server/job_queue/job", "queued"), ("/server/job_queue/pause", "held the queue"),
                              ("/server/files/upload", "uploaded a file")):
                if path.startswith(key):
                    return what, one("filename") or one("filenames")
            if path.startswith("/printer/gcode/script"):
                return "sent", one("script")
        if self.command == "DELETE" and path.startswith("/server/files/gcodes/"):
            return "deleted", urllib.parse.unquote(path.split("/server/files/gcodes/", 1)[1])
        if self.command == "DELETE" and path.startswith("/server/job_queue/job"):
            return "removed from queue", one("job_ids")
        return None

    def guard(self, p):
        """Physical safety checked here, not only in the page: no filament, heater or motion G-code while a job runs
        (the light is allowed), and nothing added to a queue that is running (it would start onto the last print).
        Moonraker also reads arguments from a request body and starts a file uploaded with print=true, so a body on a
        start or a G-code command is refused, an upload that would start itself is refused, and no start goes ahead while
        the last print is still on the bed (independent review, 21 Nov 2026).
        A start whose only problem is heads parked at their feeders (preload_finish) is still refused here, with those heads
        noted in self._load_first, so route() can load them and then start through this same guard (8 Dec 2026)."""
        parked = []
        if self.command == "POST" and p.startswith(("/printer/gcode/script", "/printer/print/start", "/server/job_queue/start")) \
                and self.body():
            return "send the command in the address, not in a body"
        if self.command == "POST" and p.startswith("/server/files/upload"):
            if "print" in urllib.parse.parse_qs(urllib.parse.urlparse(p).query, keep_blank_values=True) or not upload_ok(self.body()):
                return "upload only the file (no print or root fields), then start it from Files or the queue, after the bed check"
        if self.command == "POST" and p.startswith(("/printer/print/start", "/server/job_queue/start")) and BED_LOCK.locked():
            return "the bed is moving: start the print once it stops"
        if self.command == "POST" and p.startswith(("/printer/print/start", "/server/job_queue/start")):
            forget_z()   # from here the print decides where the bed goes; the old height is no longer known
        if self.command == "POST" and p.startswith(("/printer/print/start", "/server/job_queue/start")) and bed().get("state") == "part waiting":
            return "the last print is still on the bed: mark it clear first (Took it off in Workshop, or tell Claude it is clear)"
        if self.command == "POST" and p.startswith("/printer/gcode/script"):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(p).query, keep_blank_values=True)
            if len(qs.get("script", [])) != 1 or set(qs) - {"script"}:
                return "one G-code command, as ?script=... and nothing else"   # ?xscript=&script= slipped past (review P1)
            script = qs["script"][0]
            why = raw_refusal(script)
            if why:
                return why
            if "\n" in script or "\r" in script:
                return "one G-code command at a time"
            speed = re.fullmatch(r"M220 S(\d{1,3})", script.strip().upper())
            if speed and not 50 <= int(speed.group(1)) <= 150:
                return "speed is 50 to 150 percent"
            pause_at = re.fullmatch(r"SET_PAUSE_AT_LAYER (LAYER=\d{1,4}|ENABLE=0)", script.strip().upper())   # never MACRO=: it would run any command

            if script.strip().upper().startswith("SET_PAUSE_AT_LAYER") and not pause_at:
                return "pause at layer takes LAYER=<number> or ENABLE=0 only"
            if not (script.upper().startswith("SET_LED ") or speed or pause_at) and self.printer_busy():   # light, speed and pause-at-layer are fine mid-print
                return "a job is running; that command waits until it ends"
        if self.command == "POST" and p.startswith(("/printer/print/start", "/server/job_queue/start")):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(p).query, keep_blank_values=True)
            if p.startswith("/printer/print/start") and (len(qs.get("filename", [])) != 1 or set(qs) - {"filename"}):
                return "start one file, as ?filename=... and nothing else"   # ?xfilename=a&filename=b checked a, started b
            import printer
            printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
            try:
                if p.startswith("/printer/print/start"):
                    fname = qs["filename"][0]
                    if not fname:
                        return "say which file to start (filename in the address)"
                else:   # the queue starts its first job: same checks
                    with moonraker("GET", "/server/job_queue/status", timeout=10) as r:
                        jobs = json.load(r)["result"].get("queued_jobs") or []
                    fname = jobs[0]["filename"] if jobs else ""
                    expect = (qs.get("expect") or [""])[0]
                    if expect and fname != expect:   # the page checked the bed for another job (someone changed the queue)
                        return f"the queue changed since you checked the bed: {fname or 'nothing'} is first now, not {expect}. Look again"
                    self._checked = fname   # the start below refuses any other first job (#106 review: two separate reads)
                missing = printer.heads_not_loaded(fname) if fname else []
                parked = parked_heads(missing, printer)
            except Exception:   # unknown counts as unsafe, as printer_busy does: refuse rather than guess
                return "could not check the file's heads and bed; try again"
            if missing and not parked:
                return "; ".join(missing)
            if parked:   # held back: the start may load these itself, but only if every check below passes too
                held = "; ".join(missing)
        if self.command == "POST" and p.startswith(("/server/job_queue/job", "/printer/print/start")):
            try:
                with moonraker("GET", "/server/job_queue/status", timeout=5) as r:
                    if json.load(r)["result"]["queue_state"] in ("ready", "loading"):
                        return "the queue is running; hold it first, then add"
            except (OSError, ValueError, KeyError):
                return "could not read the queue"
        if parked:   # the only thing in the way: heads with a spool parked at the feeder. route() loads them, then starts
            self._load_first = parked
            return held
        return None

    def start_queued(self):
        """(code, reply) for starting the queue's first job: start ONE job and never let the queue run, so every later job
        needs its own bed check. Starting the queue and pausing it straight after started nothing (22 Nov 2026: Moonraker
        loads the job after the pause lands): take the first job off the queue and start that file directly; the queue
        stays held throughout. Only after guard(), which notes the job it checked in self._checked."""
        try:
            with moonraker("GET", "/server/job_queue/status", timeout=10) as r:
                jobs = json.load(r)["result"]["queued_jobs"]
            if not jobs:
                return 409, {"error": "the queue is empty"}
            job = jobs[0]
            if job["filename"] != self.__dict__.pop("_checked", None):   # not the job the guard and the person checked
                return 409, {"error": "the queue changed while starting: nothing was started. Look again"}
            moonraker("POST", "/printer/print/start?filename=" + urllib.parse.quote(job["filename"]), timeout=30).read()
        except urllib.error.HTTPError as e:   # Moonraker's words, so "auto feeding batch is in progress" can be told apart
            return 502, {"error": f"could not start the next job: {moonraker_error(e)}"}
        except (OSError, ValueError, KeyError) as e:   # a failed start keeps the job in the queue
            return 502, {"error": f"could not start the next job: {e}"}
        record("started the next queued job", job["filename"], who=actor(self))
        try:   # after the start, so a printing job is never reported as failed (#54 review)
            moonraker("DELETE", "/server/job_queue/job?job_ids=" + urllib.parse.quote(job["job_id"]), timeout=10).read()
        except (OSError, ValueError) as e:
            return 200, {"result": "ok", "started": job["filename"],
                         "warning": f"started, but it is still in the queue ({e}): remove it before the next start"}
        return 200, {"result": "ok", "started": job["filename"]}

    def load_then_start(self, path):
        """guard() refused a start only because heads the file uses are parked at their feeders: load them in the
        background and start after (start_after_load), answering 202 at once; GET /api/start-status follows it."""
        heads = self.__dict__.pop("_load_first")
        if path.startswith("/printer/print/start"):
            fname = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)["filename"][0]
        else:   # the queue: the job guard() checked, pinned again (?expect=) when the start comes round
            fname = self.__dict__.pop("_checked")
            path = "/server/job_queue/start?expect=" + urllib.parse.quote(fname)
        if self.printer_busy():
            return self.send(409, {"error": "a job is running; start after it ends"})
        who = actor(self)
        tn = ", ".join(f"T{i}" for i in heads)
        if not start_after_load(path, fname, heads, who):
            return self.send(409, {"error": f"{tn} not loaded into the head, and a load or unload is already running: "
                                            "wait for it to finish, then start again"})
        record("loading, then starting", f"{fname}: {head_words(heads)} ({tn})", who=who)
        return self.send(202, {"loading": [f"T{i}" for i in heads], "file": fname, "status": "/api/start-status",
                               "message": f"Loading {head_words(heads)}, then starting {fname}"})

    def route(self):
        # one handler serves every request on a kept-alive connection (Caddy reuses them): forget the last request's
        # body, or the next request reads it as its own (22 Nov 2026: replies shifted one request behind)
        self.__dict__.pop("_body", None)
        self.__dict__.pop("_checked", None)
        self.__dict__.pop("_load_first", None)
        if self.command != "GET":
            _poll_cache.clear()   # any action (the proxy or /api/...): the next status look goes to the printer
            _list_cache[:] = [0.0, None]   # an upload or delete changes the file list
        p = self.path
        if not self.allowed():
            return self.send(403, {"error": "refused: open Workshop by its address, not from another site"})
        if p in ("/icon-180.png", "/icon-512.png"):   # home-screen icon (phones: Share > Add to Home Screen)
            return self.send(200, open(os.path.join(TOOLS, "workshop" + p.replace("/icon", "-icon")), "rb").read(), "image/png")
        if p == "/manifest.webmanifest":
            return self.send(200, {"name": "Workshop", "short_name": "Workshop", "start_url": "/#now", "display": "standalone",
                                   "background_color": "#111114", "theme_color": "#111114",
                                   "icons": [{"src": "/icon-180.png", "sizes": "180x180", "type": "image/png"},
                                             {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}]},
                             "application/manifest+json")
        if urllib.parse.urlparse(p).path == "/mcp":
            return self.mcp()
        if urllib.parse.urlparse(p).path in ("/", "/index.html"):
            return self.send(200, open(os.path.join(PAGE, "index.html"), "rb").read(), "text/html; charset=utf-8",
                             {"Cache-Control": "no-cache"})   # an updated page shows on the next load, not a cached copy
        asset = page_asset(urllib.parse.urlparse(p).path)
        if asset:   # the page's own stylesheets and scripts (tools/workshop/), checked on every load like the page
            return self.send(200, open(asset[0], "rb").read(), asset[1], {"Cache-Control": "no-cache"})
        if p.startswith("/moonraker/"):
            path = p[len("/moonraker"):]
            if not proxy_allowed(self.command, path):
                return self.send(403, {"error": "not available through Workshop: use the printer itself for that"})
            starting = self.command == "POST" and path.startswith(("/printer/print/start", "/server/job_queue/start"))
            if starting and start_job_running():
                return self.send(409, {"error": f'Workshop is loading {", ".join(_start_job["heads"])} to start {_start_job["file"]}; '
                                                "wait for that to finish (it shows on the page)"})
            why = self.guard(path)
            if why and starting and self.__dict__.get("_load_first"):
                return self.load_then_start(path)
            if why:
                return self.send(409, {"error": why})
            if self.command == "POST" and path.startswith("/server/job_queue/start"):
                return self.send(*self.start_queued())
            what = self.describe(path)
            if what:
                record(what[0], what[1], who=actor(self))
            return self.proxy(path, timeout=600 if ("upload" in path or "gcode/script" in path) else 30)
        if p.startswith("/screen.jpg"):   # the printer's touchscreen as a still (Extended Firmware lists it as a webcam)
            try:
                cams = _get("/server/webcams/list", timeout=5)["webcams"]
                snap = next((c.get("snapshot_url") for c in cams if c.get("service") == "iframe" and "/screen" in (c.get("stream_url") or "")), None)
                if not snap:
                    return self.send(404, {"error": "this printer has no remote screen"})
                url = snap if snap.startswith("http") else f"http://{CFG['printer']}{snap}"
                with urllib.request.urlopen(url, timeout=10) as r:
                    return self.send(200, r.read(), r.headers.get("Content-Type", "image/jpeg"))
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"screen: {e}"})
        if p.startswith("/cam.jpg"):
            import printer
            printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
            wake_camera()
            try:
                with urllib.request.urlopen(printer.camera_url(), timeout=10) as r:
                    return self.send(200, r.read(), r.headers.get("Content-Type", "image/jpeg"))
            except OSError as e:
                return self.send(502, {"error": f"camera: {e}"})
        if p == "/api/designs":
            return self.send(200, designs())
        if p == "/api/start-status":   # a start that is loading heads first (it answered 202): the page and Claude follow it
            return self.send(200, start_status())
        if p == "/api/boot":   # cheap: the page asks every 30 s and reloads when Workshop restarted
            return self.send(200, {"boot": BOOT, "people": CFG.get("people", [])})   # people: the who-are-you buttons
        if p == "/api/info":
            import orca
            try:
                orca.orca_cli()
                slicer = True
            except SystemExit:
                slicer = False
            live = screen = None
            try:   # the printer's own webcam list names the live player (U1 Extended Firmware: /webcam/webrtc) and the screen
                with moonraker("GET", "/server/webcams/list", timeout=3) as r:
                    cams = json.load(r)["result"]["webcams"]
                host = f"http://{CFG['printer']}"
                for c in cams:
                    url = c.get("stream_url") or ""
                    full = url if url.startswith("http") else host + url if url.startswith("/") else None
                    if not full:
                        continue
                    if c.get("service", "").startswith("webrtc") and not live:
                        live = full
                    elif c.get("service") == "iframe" and "/screen" in url:
                        screen = full
            except (OSError, ValueError, KeyError):
                pass
            conf = printer_conf()
            push = (f'{conf.get("ntfy_server", "https://ntfy.sh").rstrip("/")}/{conf["ntfy_topic"]}' if conf.get("ntfy_topic") else None)
            return self.send(200, {"printer": CFG["printer"], "profile": CFG["profile"], "slicer": slicer, "live_camera": live, "live_relay": CFG.get("live_relay"), "printer_screen": screen, "push": push, "boot": BOOT,
                                   "presets": getattr(orca, "PRESET_WORDS", {}), "prices": filament_prices(CFG.get("register")),
                                   "models": sorted({os.path.splitext(n)[0] for n in (os.listdir(UPLOADS) if os.path.isdir(UPLOADS) else []) if n.lower().endswith((".stl", ".3mf"))})})
        m = re.fullmatch(r"/gallery-photo/([\w-]+\.jpg)", p)
        if m:
            f = os.path.join(GALLERY, m.group(1))
            return self.send(200, open(f, "rb").read(), "image/jpeg") if os.path.isfile(f) else self.send(404, {"error": "no such photo"})
        if p == "/api/shelf":
            return self.send(200, {"items": shelf()})
        if p == "/api/gallery":   # GET the finished-part photos; POST {"photo", "for"} says who a part was for
            try:
                if self.command == "POST" and isinstance(json.loads(self.body() or b"{}"), dict) and json.loads(self.body() or b"{}").get("skip"):
                    f = os.path.basename(str(json.loads(self.body())["skip"]))[:200]   # {"skip": "file.gcode"}: no gallery photo of that print
                    os.makedirs(GALLERY, exist_ok=True)
                    if f not in gallery_skipped():
                        open(os.path.join(GALLERY, "skip.txt"), "a", encoding="utf-8").write(f + "\n")
                    record("no gallery photo for this print", f, who=actor(self))
                    rows = gallery()
                elif self.command == "POST":
                    r = json.loads(self.body() or b"{}")
                    rows = gallery(str(r.get("photo", "")), r.get("for"))
                    record(f'tagged a finished part as for {str(r.get("for") or "nobody")[:60]}', str(r.get("photo", "")), who=actor(self))
                else:
                    rows = gallery()
            except (ValueError, AttributeError) as e:
                return self.send(400, {"error": str(e)})
            return self.send(200, rows)
        m = re.fullmatch(r"/calibration-photo/([\w-]+\.jpg)", p)
        if m:
            f = os.path.join(CAL_PHOTOS, m.group(1))
            return self.send(200, open(f, "rb").read(), "image/jpeg") if os.path.isfile(f) else self.send(404, {"error": "no such photo"})
        if p == "/api/requests":
            if self.command == "POST":
                try:
                    r = json.loads(self.body() or b"{}")
                    return self.send(201, requests_(r if isinstance(r, dict) else {}, who=actor(self))[0] if not (isinstance(r, dict) and r.get("id")) else {"ok": True})
                except (ValueError, TypeError) as e:
                    return self.send(400, {"error": str(e)})
            return self.send(200, requests_())
        if p == "/api/parts":   # cancel one part: GET lists them, POST {name} cancels that one only (after a person's yes)
            try:
                if self.command == "POST":
                    r = json.loads(self.body() or b"{}")
                    return self.send(*cancel_part(str(r.get("name", "")), actor(self)))
                return self.send(200, parts())
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"could not read the parts: {e}"})
        if p.startswith("/parts-map.png"):   # the bed from above: part outlines, ?mark=NAME filled red, layer 1 in blue
            q = urllib.parse.parse_qs(urllib.parse.urlparse(p).query)
            try:
                return self.send(200, parts_png((q.get("mark") or [None])[0]), "image/png", {"Cache-Control": "no-store"})
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": str(e)})
        if p == "/api/bed":
            if self.command == "POST":   # "I took it off": the bed is clear again, and who did it is logged
                b = bed()
                bed("clear", who=actor(self), file=b.get("file", ""))
                record("took the part off the bed", b.get("file", ""), who=actor(self))
            return self.send(200, bed())
        if p == "/api/outbox":   # GET the print-register rows waiting; POST {rows} takes exactly those out once committed
            try:
                if self.command == "POST":
                    r = json.loads(self.body() or b"{}")
                    out = outbox(done=(r.get("rows") if isinstance(r, dict) else None) or [])
                    if out.get("removed"):
                        record(f"took {out['removed']} print-register row{'s' if out['removed'] > 1 else ''} into the register", "", who=actor(self))
                    return self.send(200, out)
                return self.send(200, outbox())
            except (ValueError, OSError) as e:
                return self.send(400, {"error": str(e)})
        if p == "/api/plate":
            if self.command == "POST":   # {"plate": "smooth" | "textured"}: who swapped it is logged
                try:
                    name = str(json.loads(self.body() or b"{}").get("plate", ""))
                except (ValueError, AttributeError):
                    name = ""
                if name not in PLATES:
                    return self.send(400, {"error": "plate is textured or smooth"})
                plate(name, who=actor(self))
                record(f"put the {name} plate on", "", who=actor(self))
            return self.send(200, plate())
        if urllib.parse.urlparse(p).path == "/api/remind":   # GET the reminders; POST {job_id, file, at}; DELETE ?job_id= removes one
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if self.command == "POST":
                try:
                    r = json.loads(self.body() or b"{}")
                    at = float(r["at"])
                    if not (time.time() - 60 < at < time.time() + 7 * 86400):
                        raise ValueError("pick a time in the next 7 days")
                    job = str(r["job_id"])[:40]
                    with _remind_lock:
                        rows = reminders([x for x in reminders() if x.get("job_id") != job] + [{"job_id": job, "file": str(r.get("file") or "")[:200], "at": at, "who": actor(self)}])
                except (KeyError, ValueError, TypeError) as e:
                    return self.send(400, {"error": str(e)})
                record(f"asked for a start reminder at {london_time(at).strftime('%H:%M')}", r.get("file") or "", who=actor(self))
                return self.send(200, rows)
            if self.command == "DELETE":
                job = (q.get("job_id") or [""])[0]
                if not job:
                    return self.send(400, {"error": "job_id is missing"})
                with _remind_lock:
                    rows = reminders([x for x in reminders() if x.get("job_id") != job])
                record("cancelled a start reminder", job, who=actor(self))
                return self.send(200, rows)
            return self.send(200, reminders())
        if p == "/api/why" and self.command == "POST":   # {job_id, why}: what went wrong with a cancelled or failed print
            try:
                r = json.loads(self.body() or b"{}")
                job, why = str(r["job_id"])[:40], r["why"]
                if why not in WHY_REASONS:
                    raise ValueError("why is one of: " + ", ".join(WHY_REASONS))
                try:
                    st = _get("/server/history/job?uid=" + urllib.parse.quote(job))["job"]
                except urllib.error.HTTPError:
                    return self.send(404, {"error": "no such print in the printer's history"})
                except OSError as e:
                    return self.send(502, {"error": f"could not check that print: {e}"})
                if RESULT.get(st.get("status")) not in ("cancelled", "error"):
                    raise ValueError("only a cancelled or failed print takes a reason")
            except (KeyError, ValueError, TypeError, AttributeError) as e:
                return self.send(400, {"error": str(e)})
            try:
                fail_why(job, why, who=actor(self))
            except OSError as e:
                return self.send(500, {"error": f"could not save the reason: {e}"})
            record("said why a print stopped: " + why, st.get("filename") or "", who=actor(self))
            return self.send(200, {"ok": True, "why": why})
        if p == "/api/dry" and self.command == "POST":   # {material, hours}: puts a drying run on the printer; the page queues it
            try:
                r = json.loads(self.body() or b"{}")
                name, text = dry_gcode(r.get("material"), r.get("hours"))
            except (ValueError, TypeError, AttributeError) as e:
                return self.send(400, {"error": str(e)})
            try:
                with _dry_lock:   # two taps at once make one file
                    with moonraker("GET", "/server/job_queue/status", timeout=5) as f:
                        if json.load(f)["result"]["queue_state"] in ("ready", "loading"):
                            return self.send(409, {"error": "the queue is running; hold it first, then add"})
                    with moonraker("GET", "/server/files/list?root=gcodes", timeout=10) as f:
                        files = {x.get("path") for x in json.load(f)["result"]}
                    there = False
                    for cand in (name, name.replace(".gcode", "-workshop.gcode")):
                        # never write over a file (it may be the one running now), and reuse one only if it is byte for byte
                        # this run: anyone can upload a dry-pla-55c-4h through Files, and Khalid's hand-made ones differ
                        if cand not in files:
                            name, there = cand, False
                            break
                        with moonraker("GET", "/server/files/gcodes/" + urllib.parse.quote(cand), timeout=60) as f:
                            if f.read().decode(errors="replace").replace("\r\n", "\n") == text:
                                name, there = cand, True
                                break
                    else:
                        return self.send(409, {"error": f"{name} and its -workshop copy on the printer are not Workshop's drying run: rename or delete one, then try again"})
                    if not there:
                        import tempfile
                        with tempfile.TemporaryDirectory() as d:
                            path = os.path.join(d, name)
                            with open(path, "w", encoding="utf-8", newline="\n") as f:
                                f.write(text)
                            upload_gcode(path, name)
                        record("made a drying run", name, who=actor(self))
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"could not put the drying run on the printer: {e}"})
            return self.send(200, {"file": name, "made": not there})
        if p == "/api/print-who" and self.command == "POST":   # {job_id, who}: who printed one started outside Workshop
            try:
                r = json.loads(self.body() or b"{}")
                job, name = str(r["job_id"])[:40], r["who"]
                try:
                    st = _get("/server/history/job?uid=" + urllib.parse.quote(job))["job"]
                except urllib.error.HTTPError:
                    return self.send(404, {"error": "no such print in the printer's history"})
                except OSError as e:
                    return self.send(502, {"error": f"could not check that print: {e}"})
                if is_drying(st.get("filename"), st.get("metadata") or {}):
                    raise ValueError("a filament drying run is not a print")
                if starter_lookup().logged(st):
                    raise ValueError("Workshop already logged who started this print")
                saved = print_who(job, name, by=actor(self))[job]["who"]
            except (KeyError, ValueError, TypeError, AttributeError) as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(500, {"error": f"could not save the name: {e}"})
            record("said who printed it: " + saved, st.get("filename") or "", who=actor(self))
            return self.send(200, {"ok": True, "who": saved})
        if p == "/api/needs":   # what needs a person now: the morning alert's lines, any time of day
            try:
                return self.send(200, needs_now(bed()))
            except Exception as e:   # always an answer, never a dropped connection
                return self.send(502, {"error": str(e)})
        if p == "/api/maintenance":   # GET the list; POST {"task"} marks one done (who did it is logged)
            try:
                task = str(json.loads(self.body() or b"{}").get("task", "")) if self.command == "POST" else None
                rows = maintenance(task, who=actor(self))
            except (OSError, ValueError, KeyError, AttributeError) as e:
                return self.send(400 if isinstance(e, ValueError) else 502, {"error": str(e)})
            if task:
                record("did maintenance: " + MAINT_TASKS[task][0].split(":")[0].lower(), "", who=actor(self))
            return self.send(200, rows)
        if p.startswith("/api/filament-check"):   # before a start: would any spool run out mid-print?
            f = (urllib.parse.parse_qs(urllib.parse.urlparse(p).query).get("file") or [""])[0]
            try:
                meta = _get("/server/files/metadata?filename=" + urllib.parse.quote(f), timeout=10)
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"could not read {f}: {e}"})
            bed_only = False
            if is_drying(f, meta):   # no filament in its metadata: read the file itself (small) before the sheet says spools may stay
                import printer
                try:
                    with moonraker("GET", "/server/files/gcodes/" + urllib.parse.quote(f), timeout=60) as r:
                        bed_only = printer.only_heats_bed(r.read().decode(errors="replace"))
                except OSError:
                    pass   # unknown: the sheet keeps the normal "bed is empty" wording
            try:   # what each head holds now: a record for another spool than the one loaded is not counted
                tc = _get("/printer/objects/query?print_task_config", timeout=5)["status"].get("print_task_config") or {}
            except (OSError, ValueError, KeyError):
                tc = {}
            return self.send(200, {"file": f, "short": filament_short(meta, tc=tc), "damp": damp_heads(meta), "bed_only": bed_only})
        if p == "/api/spools":
            if self.command == "POST":   # a new spool on a head: {head, spool, grams}; or {head, dried: true} after the dryer
                try:
                    r = json.loads(self.body() or b"{}")
                    head = str(r.get("head", "")).upper()
                    if not re.fullmatch(r"T[0-3]", head):
                        raise ValueError("head is T0 to T3")
                    if r.get("dried"):
                        with SPOOL_LOCK:
                            data = spools()
                            if head not in data:
                                raise ValueError(f"{head} has no spool recorded yet: use New spool first")
                            data[head]["dried"] = time.time()
                            spools(data)
                        record(f"dried the spool on {head}: {data[head]['spool']}", "", who=actor(self))
                        return self.send(200, data[head])
                    if "left" in r:   # weighed on a scale: what is left now, the spool and its history kept
                        if isinstance(r["left"], bool) or not isinstance(r["left"], (int, float)):
                            raise ValueError("left is a number of grams")
                        if self.printer_busy():   # the print's grams come off at its end: weighing now would count them twice
                            return self.send(409, {"error": "Weigh the spool when nothing is printing."})
                        sp = spool_weighed(head, float(r["left"]))
                        record(f"weighed the spool on {head}: {sp['spool']}, {float(r['left']):.0f} g left", "", who=actor(self))
                        return self.send(200, sp)
                    grams = float(r.get("grams") or 1000)
                    if not 10 <= grams <= 5000:
                        raise ValueError("grams is 10 to 5000")
                    with SPOOL_LOCK:
                        data = spools()
                        data[head] = {"spool": str(r.get("spool", "")).strip()[:60] or "spool", "start_g": grams, "used_g": 0, "since": time.time()}
                        spools(data)
                    record(f"new spool on {head}: {data[head]['spool']}, {grams:.0f} g", "", who=actor(self))
                    return self.send(201, data[head])
                except (ValueError, TypeError, KeyError) as e:
                    return self.send(400, {"error": str(e)})
            heads = spools()
            links = {h: filament_link(CFG.get("register"), v.get("spool")) for h, v in heads.items() if isinstance(v, dict)}
            return self.send(200, {"low_g": LOW_G, "heads": heads, "dry_days": DRY_DAYS, "links": {h: u for h, u in links.items() if u}})
        if p == "/api/timelapses":   # the printer's own videos (Extended Firmware makes one per print), newest first
            try:
                files = _get("/server/files/list?root=timelapse")
                names = {f["path"] for f in files}
                vids = sorted((f for f in files if f["path"].lower().endswith(".mp4")), key=lambda f: -f["modified"])
                return self.send(200, [{"file": f["path"], "size": f["size"], "t": f["modified"],
                                        "cover": f["path"][:-4] + "_cover.jpg" if f["path"][:-4] + "_cover.jpg" in names else None,
                                        "print": re.sub(r"_\d{14}$", "", f["path"][:-4])} for f in vids[:40]])
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": str(e)})
        if p == "/api/queue-order" and self.command == "POST":   # {order: [job_id, ...]}: the whole queue, in its new order
            try:
                order = [str(x)[:40] for x in json.loads(self.body() or b"{}")["order"]]
                jobs = _get("/server/job_queue/status", timeout=5).get("queued_jobs") or []
                jumps = queue_jumps([j.get("job_id") for j in jobs], order)
            except (KeyError, TypeError) as e:
                return self.send(400, {"error": "order is the list of queued job ids: " + str(e)})
            except ValueError as e:
                return self.send(409, {"error": str(e)})
            except OSError as e:
                return self.send(502, {"error": str(e)})
            try:
                for jid in jumps:
                    moonraker("POST", "/server/job_queue/jump?job_id=" + urllib.parse.quote(jid), timeout=10).read()
            except OSError as e:
                return self.send(502, {"error": f"the queue is only partly reordered: {e}; reload it"})
            files = {j.get("job_id"): j.get("filename") for j in jobs}
            record("put the queue in a new order: " + ", ".join(re.sub(r"\.gcode$", "", files.get(i) or i) for i in order), "", who=actor(self))
            return self.send(200, {"order": order})
        if p == "/api/update" and self.command == "POST":   # pull merged main into both checkouts, then restart (Khalid, 11 Dec:
            # Mohamed's Claude had no way to put a merged change live; he has no shell on the box). Idle printer only.
            try:
                st = _get("/printer/objects/query?print_stats", timeout=5)["status"]["print_stats"].get("state")
                qs = _get("/server/job_queue/status", timeout=5).get("queue_state")
            except OSError as e:
                return self.send(502, {"error": str(e)})
            if st in ("printing", "paused") or qs in ("ready", "loading") or BED_LOCK.locked():
                return self.send(409, {"error": f"the printer is busy ({st}, queue {qs}): update once it is idle, so a restart never drops a print's photos or bed move"})
            rows = self_update()
            changed = [r for r in rows if r["new"] != r["old"]]
            record("updated Workshop" if changed else "checked for a Workshop update: already current",
                   "; ".join(f"{os.path.basename(r['dir'])} {r['old']}->{r['new']}" + (f" ({r['error']})" if r.get("error") else "") for r in rows), who=actor(self))
            self.send(200, {"repos": rows, "restarting": bool(changed)})
            if changed:   # systemd (Restart=always) starts the new code a few seconds later
                _threading.Timer(1.5, os._exit, (0,)).start()
            return
        if p == "/api/queue-who":   # who added each queued job, from the activity log
            import printer
            try:
                jobs = _get("/server/job_queue/status", timeout=5).get("queued_jobs") or []
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": str(e)})
            if not jobs:
                return self.send(200, {})
            try:   # the log only grows: read its last 1 MB (thousands of entries; a queued job waits hours, not months)
                with open(printer.ACTIVITY, "rb") as f:
                    f.seek(max(0, os.path.getsize(printer.ACTIVITY) - 1_000_000))
                    lines = f.read().decode("utf-8", "replace").splitlines()
            except OSError:   # no log yet (a fresh install): nobody to name
                lines = []
            lines = [x for x in lines if '"queued"' in x or '"sliced and queued"' in x]
            return self.send(200, queue_who(jobs, lines))
        if p == "/api/week" and self.command == "GET":   # the Sunday recap's lines for the last 7 days, read-only (Khalid, 1 Dec)
            try:
                return self.send(200, {"lines": week_lines(history(200), time.time(), requests_())})
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"could not read it: {e}"})
        if p in ("/api/health", "/api/costs", "/api/plan", "/api/spoolman"):   # read-only views built by tools/insights.py
            try:
                return self.send(200, insight(p.rsplit("/", 1)[1]))
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"could not read it: {e}"})
        if p.startswith("/api/history") and self.command == "GET":   # past prints with result, grams per head and the gallery photo
            try:
                n = urllib.parse.parse_qs(urllib.parse.urlparse(p).query).get("limit", ["30"])[0]
                return self.send(200, history(int(n) if n.isdigit() else 30))
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"could not read the printer's history: {e}"})
        if p == "/api/accuracy":   # slicer vs printer from the printer's own history
            try:
                with moonraker("GET", "/server/history/list?limit=100&order=desc", timeout=15) as r:
                    return self.send(200, accuracy(json.load(r)["result"]["jobs"]))
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": str(e)})
        if p == "/api/doctor":   # the print doctor's reports, newest first
            rows = []
            try:
                for f in sorted(os.listdir(DOCTOR), reverse=True)[:10]:
                    rows.append(json.load(open(os.path.join(DOCTOR, f), encoding="utf-8")))
            except (OSError, ValueError):
                pass
            return self.send(200, {"reports": rows})
        if p.startswith("/api/claude-usage"):   # the weekly email's spend count: photo checks and doctor reports in the last N days
            q = urllib.parse.parse_qs(urllib.parse.urlparse(p).query)
            since, tok = time.time() - 86400 * min(31, int(q.get("days", ["7"])[0] or 7)), {"checks": 0, "input_tokens": 0, "output_tokens": 0}
            logs = [PHOTO_LOG] + [os.path.join(DOCTOR, f) for f in (os.listdir(DOCTOR) if os.path.isdir(DOCTOR) else [])]
            for path in logs:
                try:
                    lines = open(path, encoding="utf-8").read().splitlines() if path == PHOTO_LOG else [open(path, encoding="utf-8").read().replace("\n", " ")]
                except OSError:
                    continue
                for x in lines:
                    try:
                        d = json.loads(x)
                    except ValueError:
                        continue
                    if (d.get("t") or 0) >= since and d.get("usage"):
                        tok["checks"] += 1
                        tok["input_tokens"] += d["usage"].get("input_tokens") or 0
                        tok["output_tokens"] += d["usage"].get("output_tokens") or 0
            sp = api_spend()
            return self.send(200, {"model": PHOTO_MODEL, **tok, "month_usd": sp["usd"], "month_calls": sp["calls"],
                                   "by_job": sp["by_job"], "cap_usd": CFG.get("api_cap")})
        if p == "/api/photo-checks":   # the photo watch's recent verdicts, newest first (no photos, no keys)
            rows = []
            try:
                for x in open(PHOTO_LOG, encoding="utf-8").read().splitlines()[-30:][::-1]:
                    try:
                        d = json.loads(x)
                        rows.append({k: d.get(k) for k in ("t", "file", "layer", "verdict", "problem", "confidence", "reason", "error", "second_look", "final", "quality", "flaws", "advice", "usage")})
                    except ValueError:
                        pass
            except OSError:
                pass
            return self.send(200, {"enabled": bool(api_keys()), "every": PHOTO_EVERY, "checks": rows})
        if p == "/api/calibration":
            if self.command == "POST":
                try:
                    r = json.loads(self.body() or b"{}")
                    return self.send(201, calibration(r if isinstance(r, dict) else {}, who=actor(self))[0])
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
            return self.send(200, {"tests": CAL_TESTS, "results": calibration(), "made": sorted(cal_plans().values(), key=lambda x: -x["t"])[:12]})
        if p == "/api/calibration-test" and self.command == "POST":   # {test, head[, start, step, count, glue]}: built and uploaded, never started
            try:
                r = json.loads(self.body() or b"{}")
                code, out = cal_test(r if isinstance(r, dict) else {}, actor(self))
            except (ValueError, TypeError) as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(502, {"error": f"printer: {e}"})
            return self.send(code, out)
        if p.startswith("/api/activity"):
            import printer
            try:
                lines = open(printer.ACTIVITY, encoding="utf-8").read().splitlines()[-80:]
            except OSError:
                lines = []
            out = []
            for x in lines[::-1]:
                try:
                    out.append(json.loads(x))
                except ValueError:
                    pass
            return self.send(200, out)
        if p.startswith("/api/meta"):   # ?f=a.gcode&f=b.gcode: every file's slicer metadata in one answer
            try:
                return self.send(200, files_meta(urllib.parse.parse_qs(urllib.parse.urlsplit(p).query).get("f", [])))
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"printer: {e}"})
        if p.startswith("/api/toolpath"):   # ?file=: the live 3D view's shape, small and binary (see toolpath)
            f = urllib.parse.parse_qs(urllib.parse.urlsplit(p).query).get("file", [""])[0]
            if not f or ".." in f:
                return self.send(400, {"error": "give file"})
            try:
                raw, gz = toolpath(f, everything=urllib.parse.parse_qs(urllib.parse.urlsplit(p).query).get("all") == ["1"])
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"printer: {e}"})
            if "gzip" in (self.headers.get("Accept-Encoding") or ""):
                return self.send(200, gz, "application/octet-stream", {"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
            return self.send(200, raw, "application/octet-stream")
        if p.startswith("/api/tool-changes"):   # ?file=: where the head changes, for "tool change 12 of 40" on the page
            f = urllib.parse.parse_qs(urllib.parse.urlsplit(p).query).get("file", [""])[0]
            if not f or ".." in f:
                return self.send(400, {"error": "give file"})
            try:
                return self.send(200, tool_changes(f))
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": f"printer: {e}"})
        if p.startswith("/api/frames"):
            return self.send(200, frames(urllib.parse.parse_qs(urllib.parse.urlsplit(p).query).get("job", [""])[0]))
        m = re.fullmatch(r"/frames/([\w.-]+)/([\w-]+\.(jpg|mp4))", p)
        if m and not m.group(1).startswith("."):
            import printer
            f = os.path.join(printer.FRAMES, m.group(1), m.group(2))
            if not os.path.isfile(f):
                return self.send(404, {"error": "no such file"})
            data = open(f, "rb").read()
            if m.group(3) == "jpg":
                return self.send(200, data, "image/jpeg")
            # video: Safari on iPhone and iPad plays only with byte ranges
            rng = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if rng and (rng.group(1) or rng.group(2)):
                a = int(rng.group(1)) if rng.group(1) else max(len(data) - int(rng.group(2)), 0)
                b = min(int(rng.group(2)), len(data) - 1) if rng.group(1) and rng.group(2) else len(data) - 1
                if a > b or a >= len(data):
                    return self.send(416, b"", "video/mp4", {"Content-Range": f"bytes */{len(data)}"})
                return self.send(206, data[a:b + 1], "video/mp4", {"Content-Range": f"bytes {a}-{b}/{len(data)}", "Accept-Ranges": "bytes"})
            return self.send(200, data, "video/mp4", {"Accept-Ranges": "bytes"})
        if p.startswith("/api/look"):
            return self.look()
        if p == "/api/alerts":
            try:
                return self.send(200, alerts())
            except (OSError, ValueError, KeyError) as e:
                return self.send(502, {"error": str(e)})
        if p == "/api/filaments":
            import printer
            printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
            try:
                return self.send(200, printer.known_filaments())
            except (OSError, ValueError) as e:
                return self.send(502, {"error": f"could not read the printer's filament table: {e}"})
        if p == "/api/filament" and self.command == "POST":
            import printer
            printer.BASE, printer.CAMERA = CFG["moonraker"], CFG["camera"]
            try:
                r = json.loads(self.body() or b"{}")
                if not isinstance(r, dict):
                    raise ValueError
                head, ftype = str(r.get("head", "")), str(r.get("type", ""))
                vendor, sub, colour = str(r.get("vendor") or "generic"), str(r.get("sub") or "generic"), str(r.get("colour", ""))
            except ValueError:
                return self.send(400, {"error": "send head, type, vendor, sub and colour"})
            if not re.fullmatch(r"T?[0-3]", head, re.I):
                return self.send(400, {"error": "head is T0 to T3"})
            try:   # set_filament refuses during a job and checks every name against the printer's own table
                res = printer.set_filament("T" + head.upper().lstrip("T"), ftype, vendor, sub, colour)
                record("set filament", res, who=actor(self))
                return self.send(200, {"result": res})
            except SystemExit as e:
                return self.send(409, {"error": str(e.code)})
        if p == "/api/control" and self.command == "POST":   # the Printer tab's panel and Claude's tools: one set of rules
            try:
                req = json.loads(self.body() or b"{}")
                code, out = control(req if isinstance(req, dict) else {})
            except (ValueError, TypeError) as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(502, {"error": f"printer: {e}"})
            if code == 200:
                record(out["done"], req.get("action", ""), who=actor(self))
            return self.send(code, out)
        if p == "/api/view-bed" and self.command == "POST":   # bed up to the camera, gap kept above the tallest thing on it
            try:
                req = json.loads(self.body() or b"{}")
                tallest = req.get("tallest_mm") if isinstance(req, dict) else None
                v = view_bed(None if tallest is None else float(tallest))
            except (PermissionError, BedBusy) as e:
                return self.send(409, {"error": str(e)})
            except (ValueError, TypeError) as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(502, {"error": f"printer: {e}"})
            record("brought the bed up to the camera", f"Z {v['z']} mm" + (", homed first" if v["homed"] else ""), who=actor(self))
            return self.send(200, v)
        if p == "/api/bed-z":   # GET where the bed is; POST {z_mm | by_mm, tallest_mm?} moves it without homing
            if self.command not in ("GET", "POST"):
                return self.send(405, {"error": "GET to read, POST to move"})
            try:
                if self.command == "GET":
                    return self.send(200, bed_height())
                req = json.loads(self.body() or b"{}")
                req = req if isinstance(req, dict) else {}
                v = move_bed(req.get("z_mm"), req.get("by_mm"), req.get("tallest_mm"))
            except (PermissionError, BedBusy) as e:
                return self.send(409, {"error": str(e)})
            except KeyError as e:
                return self.send(502, {"error": f"printer: unexpected answer ({e})"})
            except (ValueError, TypeError) as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(502, {"error": f"printer: {e}"})
            if v["moved"]:
                record("moved the bed without homing", f"Z {v['z']} mm", who=actor(self))
            return self.send(200, v)
        if p == "/api/lower-bed" and self.command == "POST":   # bed down without homing, from the remembered Z
            try:
                req = json.loads(self.body() or b"{}")
                v = lower_bed(float((req if isinstance(req, dict) else {}).get("z_mm", 200)))
            except (PermissionError, BedBusy) as e:
                return self.send(409, {"error": str(e)})
            except (ValueError, TypeError) as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(502, {"error": f"printer: {e}"})
            if v["moved"]:
                record("lowered the bed without homing", f"Z {v['z']} mm", who=actor(self))
            return self.send(200, v)
        if p in ("/api/unload", "/api/load") and self.command == "POST":
            try:
                req = json.loads(self.body() or b"{}")
                head = str(req.get("head", "")) if isinstance(req, dict) else ""
            except ValueError:
                head = ""
            if not re.fullmatch(r"all|T?[0-3]", head, re.I):
                return self.send(400, {"error": "head is T0 to T3, or all"})
            action = p.rsplit("/", 1)[1]
            if self.printer_busy():
                return self.send(409, {"error": f"a job is running; {action} after it ends"})
            if not start_unload(head, action):
                return self.send(409, {"error": "a load or unload is already running; wait for it to finish"})
            record(action, head, who=actor(self))
            return self.send(202, {"started": head})
        if p.startswith("/api/upload-model") and self.command == "POST":   # ?name=part.stl&colour=1c1c1c&preset=lean&queue=1, body = the file
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(p).query).items()}
            n = int(self.headers.get("Content-Length") or 0)
            if n > MODEL_MAX:
                return self.send(400, {"error": "the file is bigger than 100 MB"})
            data = self.body() or b""
            req = {"preset": q.get("preset") or "lean", "colour": q.get("colour"), "queue": q.get("queue") == "1",
                   "upload": True, "allow_substitute": q.get("allow_substitute") == "1", "glue": q.get("glue") == "1",
                   "set": urllib.parse.parse_qs(urllib.parse.urlparse(p).query).get("set", [])}   # ?set=layer=0.08, filtered by SLICE_SETS
            code, res = slice_upload(q.get("name", ""), data, req)
            if code == 200:   # unlogged until 30 Nov, so the queue could not say who added an uploaded model
                record("sliced" + (" and queued" if res.get("queued") else ""), f'{res["file"]}: {res["time"]}, {res["total_g"]} g', who=actor(self))
            return self.send(code, res)
        if p == "/api/reslice" and self.command == "POST":
            try:
                req = json.loads(self.body() or b"{}")
                code, res = reslice(req) if isinstance(req, dict) else (400, {"error": "send a JSON object"})
                if code == 200:
                    record("sliced again for the loaded filament", f'{res["file"]}: {res["time"]}, {res["total_g"]} g', who=actor(self))
            except (OSError, ValueError, TypeError, AttributeError) as e:
                code, res = 500, {"error": str(e)}
            return self.send(code, res)
        if p == "/api/slice" and self.command == "POST":
            try:
                req = json.loads(self.body() or b"{}")
                code, res = slice_design(req) if isinstance(req, dict) else (400, {"error": "send a JSON object"})
                if code == 200:
                    record("sliced" + (" and queued" if res.get("queued") else ""), f'{res["file"]}: {res["time"]}, {res["total_g"]} g', who=actor(self))
            except (OSError, ValueError, TypeError, AttributeError) as e:
                code, res = 500, {"error": str(e)}
            return self.send(code, res)
        m = re.match(r"/bench/(\d+)/(.+)", p)
        if m and self.command == "GET" and int(m.group(1)) < len(CFG["benches"]):
            root = os.path.realpath(root_of(CFG["benches"][int(m.group(1))]))
            full = os.path.realpath(os.path.join(root, urllib.request.unquote(m.group(2).split("?")[0])))
            rel_parts = os.path.relpath(full, root).split(os.sep)
            if (not full.startswith(root + os.sep) or any(x.startswith(".") for x in rel_parts) or not os.path.isfile(full)
                    or os.path.splitext(full)[1].lower() not in SERVE):
                return self.send(404, {"error": "not found"})
            ctype = {".stl": "model/stl", ".scad": "text/plain; charset=utf-8", ".glb": "model/gltf-binary",
                     ".json": "application/json"}.get(os.path.splitext(full)[1].lower(), "application/octet-stream")
            return self.send(200, open(full, "rb").read(), ctype)
        return self.send(404, {"error": "not found"})

    do_GET = do_POST = do_DELETE = route


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--printer", default=os.environ.get("PRINTER_HOST"), help="printer address (or PRINTER_HOST)")
    ap.add_argument("--moonraker-port", type=int, default=7125)
    ap.add_argument("--camera", help="camera still path or URL (default: the snapshot Moonraker lists)")
    ap.add_argument("--bench", action="append", help="a bench.json (repeat for more); default examples/bench.json")
    ap.add_argument("--profile", default="u1", help="tools/orca.py printer setup for slicing")
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--allow-host", action="append", default=[], help="a host name the page may be opened by (IP addresses and localhost always work)")
    ap.add_argument("--live-relay", help="same-origin path of a live-video relay page (e.g. go2rtc behind Caddy: /relay/stream.html?src=u1); "
                    "pages opened by the https name use it instead of the printer's own WebRTC, which serves one viewer")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--register", help="a filament register (markdown table with Material and a price per kg in pounds) for print costs")
    ap.add_argument("--config-backup", help="a folder (e.g. almehdar's printer/u1-config) the printer's setup is copied into once a day while idle")
    ap.add_argument("--print-log", help="a print register (markdown table starting '| Date |', like registers/prints.md) to add a row to when a print ends")
    ap.add_argument("--preview", action="store_true", help="the page and API only: no watcher (photos, photo watch, print log, spools), so a second copy can be looked at safely")
    ap.add_argument("--people", default=os.environ.get("WORKSHOP_PEOPLE", ""),
                    help="first names offered as one-tap buttons for who is using the page, comma separated (or WORKSHOP_PEOPLE); "
                         "anyone else types theirs")
    ap.add_argument("--shelf", default=os.environ.get("WORKSHOP_SHELF"),
                    help="the family shelf (or WORKSHOP_SHELF): a JSON list of {title, file, note}, tried and tested prints "
                         "anyone can ask for, shown first on Designs")
    ap.add_argument("--api-cap", type=float, default=float(os.environ.get("WORKSHOP_API_CAP") or 0),
                    help="monthly Claude API budget in dollars (or WORKSHOP_API_CAP); past it Workshop makes no calls until "
                         "the 1st. 0 means no cap")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    if not a.printer:
        sys.exit("give --printer <address> (or set PRINTER_HOST)")
    benches = [os.path.realpath(os.path.expanduser(b)) for b in (a.bench or [os.path.join(REPO, "examples", "bench.json")])]
    CFG["people"] = [n.strip()[:24] for n in a.people.split(",") if n.strip()][:12]
    CFG["shelf"] = a.shelf and os.path.expanduser(a.shelf)
    CFG["api_cap"] = a.api_cap if a.api_cap and a.api_cap > 0 else None
    CFG.update(config_backup=a.config_backup and os.path.expanduser(a.config_backup), print_log=a.print_log and os.path.expanduser(a.print_log), register=a.register and os.path.expanduser(a.register), url=f"http://{a.bind if a.bind != '0.0.0.0' else lan_ip()}:{a.port}/", printer=a.printer, moonraker=f"http://{a.printer}:{a.moonraker_port}", camera=a.camera, benches=benches,
               profile=a.profile, verbose=a.verbose, allow_hosts=[h.lower() for h in a.allow_host], live_relay=a.live_relay, bed=json.load(open(benches[0], encoding="utf-8")).get("bed", 256))
    import threading
    if not a.preview:   # the watcher takes photos, pauses on failures and writes the print log: one copy only
        threading.Thread(target=watch_alerts, daemon=True).start()   # the console scrolls away in minutes; keep warnings
    class Server(http.server.ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            # a phone that closes a page or a video mid-download is normal: keep the log for real errors
            if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, TimeoutError)):
                return
            super().handle_error(request, client_address)
    srv = Server((a.bind, a.port), Handler)
    print(f"Workshop on http://{a.bind}:{a.port} for printer {a.printer} (Ctrl+C stops)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
