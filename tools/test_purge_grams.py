"""Purge grams per file: extrusion inside the prime tower, per head, from the file's own density and diameter, for the
Files list and printer_files. The fixture follows a real U1 OrcaSlicer 2.5.2 file (spy-x-family-keychains-standard, 28 Nov):
the tool change sits inside ;TYPE:Prime tower, the U1's own SM_PRINT_PREEXTRUDE_FILAMENT macro carries no E.
python tools/test_purge_grams.py  (no printer: files in memory, Moonraker faked)"""
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402
import printer_mcp  # noqa: E402

GCODE = b"""; filament_density: 1.27,1.27,1.23,1.24
; filament_diameter: 1.75,1.75,1.75,1.75
M83 ; use relative distances for extrusion
T3
SM_PRINT_PREEXTRUDE_FILAMENT INDEX=3
;TYPE:Outer wall
G1 X10 Y10 E40
;TYPE:Prime tower
;WIDTH:0.5
; CP TOOLCHANGE START
; CP TOOLCHANGE UNLOAD
G1  X77.371  E0.0714
G1  X51.250  E2.0788
G1 E-5 F1800
M104 S0 T3
T2
SM_PRINT_PREEXTRUDE_FILAMENT INDEX=2
G1  X79.750 Y259.230 F30000
; CP TOOLCHANGE WIPE
G1  X79.000  E10.0 F1782
G1  X51.000  E10.0 F2025
G92 E0
; CP TOOLCHANGE END
;TYPE:Prime tower
G1  Y259.480  E20.0 F5400
;TYPE:Inner wall
G1 X20 E999
"""
area = 3.14159265 * 0.875 ** 2
t3 = round((0.0714 + 2.0788 - 5) * area * 1.24 / 1000, 1)        # the old head's unload: negative after its retract
t2 = round(40.0 * area * 1.23 / 1000, 1)                           # the new head's wipe and tower, at T2's density
r = w.tool_changes("kc.gcode", read=io.BytesIO(GCODE))
assert r["tower_by_head"] == ({"T2": t2} if t3 < 0.05 else {"T2": t2, "T3": t3}), r
assert r["total"] == 1 and r["tower_g"] == t2, r

tmp = tempfile.mkdtemp()
w.PURGE_FILE = os.path.join(tmp, "purge-grams.json")
w._purge["cache"] = None
two = {"filament_weights": [0.0, 0.0, 2.26, 21.38]}
assert w.purge_grams("one.gcode", 1, {"filament_weights": [0, 98.5, 0, 0]}) == {"purge_g": 0.0, "purge_by_head": {}}   # one head: no tower, never read
assert w.purge_grams("kc.gcode", 5, two) is None                                         # not counted yet
got = w.purge_grams("kc.gcode", 5, two, read=io.BytesIO(GCODE))
assert got == {"purge_g": t2, "purge_by_head": {"T2": t2}, "tool_changes": 1}, got
assert json.load(open(w.PURGE_FILE))["kc.gcode|5"] == got                                # kept on disk per file version
w._purge["cache"] = None
assert w.purge_grams("kc.gcode", 5, two) == got                                          # read back after a restart
assert w.purge_grams("kc.gcode", 6, two) is None                                         # a re-sliced file is counted again

# files_meta: counted files carry purge_g; an uncounted one says pending and is queued, never read in the request
queued = []
w.purge_queue = lambda f, mod, m: queued.append((f, mod))
assert w.with_purge("kc.gcode", 5, two)["purge_g"] == t2
assert w.with_purge("new.gcode", 9, two)["purge_pending"] is True and queued == [("new.gcode", 9)]
assert w.with_purge("gone.gcode", 9, {}) == {}                                          # metadata failed: left alone

# printer_files: grams per head and the purge on each line; one file in detail
meta = {"kc.gcode": {"estimated_time": 3120, "filament_weights": [0, 0, 2.26, 21.38], "purge_g": 0.6, "purge_by_head": {"T3": 0.6}, "tool_changes": 1,
                     "layer_height": 0.2, "object_height": 4.0, "filament_type": "PETG;PETG;PLA;PLA"},
        "new.gcode": {"filament_weights": [10, 5, 0, 0], "purge_pending": True}}
printer_mcp.mr = lambda m, path, **k: [{"path": "kc.gcode", "modified": 2}, {"path": "new.gcode", "modified": 1}]
printer_mcp.http = lambda m, path, *a, **k: {n: v for n, v in meta.items() if "f=" + n in path}
out = printer_mcp.t_files({})
assert "kc.gcode  (52 min, T2 2 g, T3 21 g, purge 0.6 g (T3 0.6 g), 1 tool changes)" in out, out
assert "new.gcode  (T0 10 g, T1 5 g, purge still being counted)" in out, out
one = printer_mcp.t_files({"file": "kc.gcode"})
assert one.startswith("kc.gcode: 52 min, T2 2 g, T3 21 g, purge 0.6 g") and "prime tower" in one, one
try:
    printer_mcp.t_files({"file": "nope.gcode"})
    raise AssertionError("an unknown file must be refused")
except ValueError:
    pass
print("purge grams checks passed")
