"""Slice overrides: only the whitelisted plain settings reach OrcaSlicer, with sane values; anything else is refused, never
dropped.  python tools/test_slice_sets.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402

w.PLATE = os.path.join(tempfile.mkdtemp(), "plate.json")
seen = {}
w._slice_into = lambda out, d, parts, heads, material, note, preset, sets, req, m3, orca: (seen.update(sets=list(sets)), (200, {"ok": True}))[1]
w.loaded_heads = lambda: [{"colour": "#080a0d", "material": "pla-snapspeed", "label": "PLA black"}]
d, part = {"id": "t", "name": "t"}, [("p", "a.stl", "#080a0d")]


def sliced(sets):
    seen.clear()
    return w.slice_parts(d, part, {"preset": "smooth", "set": sets})


code, _ = sliced(["prime-tower=off", "layer=0.08", "wall-speed=45", "wall-accel=1500", "infill=15"])
assert code == 200 and seen["sets"][:5] == ["prime-tower=off", "layer=0.08", "wall-speed=45", "wall-accel=1500", "infill=15"], seen
# 27 Nov: a bed-sized two-colour part has no room for the tower. 0.1 is not a whole Z step; 900 mm/s and raw keys are refused
for bad in ("prime-tower=maybe", "layer=0.1", "wall-speed=900", "post_process=rm -rf /", "machine_start_gcode=G28", "brim=wide"):
    code, res = sliced(["infill=15", bad])
    assert code == 400 and res["refused"] == [bad] and bad in res["error"] and "flush-infill" in res["error"], (bad, code, res)
    assert not seen, seen   # nothing sliced

# 8 Dec 2026: set=flush_into_infill=1 sliced without it; brim=outer_only and the flush settings now reach orca.py
code, _ = sliced(["brim=outer_only", "brim-width=4", "flush-infill=on", "flush-objects=off", "flush-support=on"])
assert code == 200 and seen["sets"][:5] == ["brim=outer_only", "brim-width=4", "flush-infill=on", "flush-objects=off", "flush-support=on"], seen
code, _ = sliced(["flush_into_infill=1", "flush_into_objects=0", "brim_type=outer_only", "brim_width=2.5"])   # OrcaSlicer's own names
assert code == 200 and seen["sets"][:4] == ["flush-infill=on", "flush-objects=off", "brim=outer_only", "brim-width=2.5"], seen
code, res = sliced(["flush_into_infill=2"])
assert code == 400 and res["refused"] == ["flush_into_infill=2"], res
import orca  # noqa: E402
assert set(w.SLICE_SETS) <= set(orca.ALIASES), set(w.SLICE_SETS) - set(orca.ALIASES)   # orca.py takes every one by name
print("slice set checks passed")
