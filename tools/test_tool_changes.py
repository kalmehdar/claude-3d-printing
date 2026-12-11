"""Tool changes counted from a G-code file: only a T line naming another head counts (the start code repeats T0).
python tools/test_tool_changes.py  (no printer: the file is in memory)"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402

g = b"T0\nG28\nT0\nG1 X1\nT1\nG1 X2\nT1\nT0 ; back\nT3\nM104 T2 S0\n"
r = w.tool_changes("x.gcode", read=io.BytesIO(g))
assert r["total"] == 3, r                              # T0 -> T1 -> T0 -> T3; repeats and M104 T2 are not changes
assert [g[o:o + 2] for o in r["offsets"]] == [b"T1", b"T0", b"T3"], r
assert w.tool_changes("y.gcode", read=io.BytesIO(b"T0\nG1\n"))["total"] == 0
# prime tower grams per head: net relative extrusion inside ;TYPE:Prime tower, by each filament's density and diameter
g = (b"; filament_density: 1.27,1.24\n; filament_diameter: 1.75,1.75\nM83\nT0\n;TYPE:Outer wall\nG1 X1 E50\n"
     b";TYPE:Prime tower\nG1 X2 E100\nG1 E-10\nG1 E10\nT1\nG1 X3 E40\n;TYPE:Inner wall\nG1 X4 E999\n"
     b";TYPE:Prime tower\nG1 X5 E-0.8\n")
r = w.tool_changes("y.gcode", read=io.BytesIO(g))
area = 3.14159265 * 0.875 ** 2
assert r["tower_by_head"] == {"T0": round(100 * area * 1.27 / 1000, 1), "T1": round(39.2 * area * 1.24 / 1000, 1)}, r
assert r["tower_g"] == round(sum(r["tower_by_head"].values()), 1) and r["total"] == 1   # walls never count
assert w.tool_changes("z.gcode", read=io.BytesIO(b"T0\nG1 X1 E5\n"))["tower_g"] == 0     # no tower, no waste
# absolute extrusion (M82, or no M83 at all: Klipper's default) is not counted, so another slicer's file never reads as
# hundreds of grams of purge; a switch back to M83 counts again
assert w.tool_changes("a.gcode", read=io.BytesIO(b"M82\nT0\n;TYPE:Prime tower\nG1 X1 E500\nG1 X2 E520\n"))["tower_g"] == 0
assert w.tool_changes("b.gcode", read=io.BytesIO(b"T0\n;TYPE:Prime tower\nG1 X1 E500\n"))["tower_g"] == 0
assert w.tool_changes("c.gcode", read=io.BytesIO(b"M82\nT0\n;TYPE:Prime tower\nG1 X1 E500\nM83\nG1 X2 E100\n"))["tower_by_head"] == {"T0": 0.3}
# time left: the slicer's M73 minutes at the file position, scaled by how slow the print has really been
g = b"M73 P0 R100\nG1 X1\nM73 P1 R100\nM73 P50 R40\nG1 X2\nM73 P90 R10\nM73 P100 R0\n"
r = w.tool_changes("t.gcode", read=io.BytesIO(g))
assert [m for _, m in r["remain"]] == [100, 40, 10, 0], r["remain"]    # a repeated R is kept once
at40 = r["remain"][1][0]
assert w.time_left(r, at40, 60 * 60 * 2) == 40 * 7200 / 60             # 60 slicer minutes took 2 h: 40 left takes 80 min
assert w.time_left(r, at40 + 5, 7200) == w.time_left(r, at40, 7200)    # between markers: the last one read
assert w.time_left(r, 0, 600) is None                                   # nothing done yet: too early to scale
assert w.time_left({"remain": []}, 10, 600) is None and w.time_left(None, 10, 600) is None
print("tool change count check passed")
# keyed: paced from the first call that sees the slicer clock moving, so prep time before layer 1 never counts (10 Dec)
r2 = {"remain": [[0, 300], [10, 290], [20, 270]]}
assert w.time_left(r2, 5, 1500, key="a") is None                       # clock not moving yet: nothing to say
assert w.time_left(r2, 12, 1500, key="a") == 290 * 60.0                # first sighting, 25 min of prep in print_duration: slicer minutes
assert w.time_left(r2, 25, 1500 + 20 * 60, key="a") == 270 * 1200 / 20 # 20 slicer min took 20 real min: 270 min left, prep ignored

