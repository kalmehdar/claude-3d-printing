"""Enough filament: a spool with less left than the file needs is flagged, and Claude's start refuses until the person
says to go ahead.  python tools/test_filament_check.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import printer_mcp as pm  # noqa: E402
import workshop as w  # noqa: E402

data = {"T0": {"spool": "PETG white", "start_g": 1000, "used_g": 100},   # 900 g left
        "T1": {"spool": "PETG black", "start_g": 400, "used_g": 320}}    # 80 g left
meta = {"filament_weight": [50.0, 120.0, 0.0, 0.0]}                    # T2, T3 unused: no spool needed
short = w.filament_short(meta, data)
assert short == ["T1 PETG black needs 120 g, about 80 g left"], short
# a head the file uses with no spool recorded has unknown grams: said, never passed
assert w.filament_short({"filament_weight": [50.0, 0.0, 30.0]}, data) == [
    "T2 needs 30 g, grams left unknown (no spool recorded): weigh the spool and press New spool"]

# 8 Dec: white and black PETG were swapped between T2 and T3 on the printer's screen (no New spool). T3's record was still
# the black spool, 438 g left, so iphone-watch-dock (125.8 g of white on T3) passed and ran out after 48 g.
dock = {"T2": {"spool": "SUNLU PETG white", "start_g": 538.0, "used_g": 416.6},
        "T3": {"spool": "SUNLU PETG black", "start_g": 618.0, "used_g": 180.0}}
tc = {"filament_type": ["PETG", "PLA", "PETG", "PETG"], "filament_color_rgba": ["C8102EFF", "F4C032FF", "080A0DFF", "F2F2F2FF"]}
need = {"filament_weight": [0.0, 0.0, 0.0, 125.85]}
assert w.filament_short(need, dock) == [], "without the printer's view the old record still reads as enough"
assert w.filament_short(need, dock, tc=tc) == [
    "T3 needs 126 g, grams left unknown (the record says SUNLU PETG black, the printer reports white): weigh the spool and press New spool"]
tc_ok = dict(tc, filament_color_rgba=["C8102EFF", "F4C032FF", "F2F2F2FF", "080A0DFF"])   # records match the heads again
assert w.filament_short(need, dock, tc=tc_ok) == []
assert w.filament_short({"filament_weight": [0.0, 0.0, 125.85]}, dock, tc=tc_ok) == ["T2 SUNLU PETG white needs 126 g, about 121 g left"]
tc_pla = dict(tc_ok, filament_type=["PETG", "PLA", "PETG", "PLA"])                     # a material swap still counts
assert "the printer reports PLA" in w.filament_short(need, dock, tc=tc_pla)[0]
assert w.filament_short({"filament_weight": [50.0, 75.0]}, data) == ["T1 PETG black needs 75 g, about 80 g left"]   # within the spare 10 g
assert w.filament_short({"filament_weight": [50.0, 60.0]}, data) == []

calls = []
pm.http = lambda m, path, *a, **k: calls.append((m, path)) or ({"short": short} if "filament-check" in path else {})
pm.mr = lambda m, path, *a, **k: calls.append((m, path)) or {}
try:
    pm.t_start({"filename": "x.gcode", "bed_clear": True})
    raise AssertionError("started with a short spool")
except RuntimeError as e:
    assert "T1 PETG black" in str(e) and not any("print/start" in p for _, p in calls), (e, calls)
assert "Started" in pm.t_start({"filename": "x.gcode", "bed_clear": True, "filament_ok": True})
assert any("print/start" in p for _, p in calls)
calls.clear()                                    # the queue start tells Workshop the bed is clear before starting
pm.t_queue({"action": "start", "bed_clear": True})
assert calls.index(("POST", "/api/bed")) < calls.index(("POST", "/server/job_queue/start")), calls
print("filament check passed")
