"""A filament drying run is not a print: no Claude look, no doctor, no spool use, its own phone alert, out of the recap.
python tools/test_drying.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import printer  # noqa: E402
import workshop  # noqa: E402

D = {"estimated_time": 21600, "slicer": "OrcaSlicer", "filament_total": None, "object_height": None}
assert workshop.is_drying("dry-petg-65c-6h.gcode") and workshop.is_drying("x/Drying_PLA.gcode")
assert workshop.is_drying("heat-cycle.gcode", D)
assert not workshop.is_drying("keychain.gcode", {"estimated_time": 600, "filament_total": 900, "object_height": 2})
assert not workshop.is_drying("dry-box-lid.gcode", {"estimated_time": 3000, "filament_total": 5000, "object_height": 20})   # a print
assert not workshop.is_drying("keychain.gcode", None) and not workshop.is_drying("dryer-clip.gcode")   # a part named dryer-...

pushes, beds, calls = [], [], []
printer.push = lambda *a, **k: pushes.append(a)
workshop.bed = lambda *a, **k: beds.append(a)
workshop.print_doctor = lambda *a, **k: calls.append("doctor")
workshop.finish_look = lambda *a, **k: calls.append("look")
workshop.lift_after_print = lambda *a, **k: calls.append("lift")
workshop.take_off_spools = lambda *a, **k: calls.append("spools")
workshop.log_print = lambda *a, **k: calls.append("log")


class R:
    def __init__(self, b): self.b = b
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def read(self): return self.b


workshop.moonraker = lambda *a, **k: R(b'{"result": %s}' % __import__("json").dumps(D).encode())
s = {"state": "complete", "file": "dry-petg-65c-6h.gcode", "printing_min": 0, "filament_used_m": 0}
workshop.alert_change("printing", s)
assert pushes[0][0] == "Drying finished: dry-petg-65c-6h.gcode", pushes
assert beds and beds[0][0] == "part waiting"          # the spools are still on the bed
import time; time.sleep(0.2)
assert calls == [], calls                               # no lift, look, doctor, spool use or print log

rows = [{"start": 100, "result": "done", "printing_s": 3600, "total_g": 10, "who": "Khalid"},
        {"start": 100, "result": "done", "printing_s": 0, "total_g": None, "who": "", "drying": True}]
assert workshop.week_lines(rows, 200)[0] == "1 print: 1 finished.", workshop.week_lines(rows, 200)
print("ok")
