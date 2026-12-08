"""move_bed(): the bed up or down freely without homing, against a fake printer.  python tools/test_bed_height.py"""
import io
import json
import os
import sys
import tempfile
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402

w.record = lambda *a, **k: None
d = tempfile.mkdtemp()
w.LAST_Z = os.path.join(d, "last-z.json")
w.BED = os.path.join(d, "bed.json")


def fake(homed="", z=45.0, state="standby", last_height=25.0):
    sent = []

    def moonraker(method, path, timeout=None):
        if path.startswith("/printer/objects/query"):
            return io.BytesIO(json.dumps({"result": {"status": {"print_stats": {"state": state},
                                                                 "toolhead": {"homed_axes": homed, "position": [0, 0, z, 0]}}}}).encode())
        if path.startswith("/server/history"):
            return io.BytesIO(json.dumps({"result": {"jobs": [{"metadata": {"object_height": last_height}}]}}).encode())
        sent.append(urllib.parse.unquote(path.split("script=", 1)[1]))
        return io.BytesIO(b"{}")
    w.moonraker = moonraker
    return sent


def refused(exc, **kw):
    try:
        w.move_bed(**kw)
    except exc:
        return True
    raise AssertionError(f"accepted {kw}")


# unhomed, from the remembered Z: Z only, the position set from memory, motors off again, memory updated
w.remember_z(200)
w.bed("clear")
s = fake()
v = w.move_bed(by=-10)
assert v["moved"] and v["z"] == 190.0 and v["source"] == "remembered", v
assert s == ["SET_KINEMATIC_POSITION Z=200.0", "G90", "G1 Z190.0 F900", "M400", "M84"], s
assert w.known_z() == 190.0
assert not any(c.startswith("G28") or " X" in c or " Y" in c for c in s), s   # never homes, never moves the head

# down, and to an absolute height
s = fake()
assert w.move_bed(z=220)["z"] == 220.0 and s[2] == "G1 Z220.0 F900", s
s = fake()
assert w.move_bed(by=500)["z"] == w.LOWER_MAX and s[2] == f"G1 Z{float(w.LOWER_MAX)} F900", s   # never past the bottom limit

# up is limited: bed cleared -> BED_FLOOR; a part may be on it -> 20 mm over the last print; tallest_mm overrides
s = fake()
assert w.move_bed(z=1)["z"] == float(w.BED_FLOOR), s
w.bed("part waiting", file="a.gcode")
s = fake()
assert w.move_bed(z=1)["z"] == 25.0 + w.VIEW_GAP, s
s = fake()
assert w.move_bed(z=1, tallest=60)["z"] == 60.0 + w.VIEW_GAP
assert w.bed_height()["min"] == 25.0 + w.VIEW_GAP

# already there: nothing sent
w.remember_z(100)
s = fake()
assert w.move_bed(z=100)["moved"] is False and s == [], s

# homed: the printer's own Z, no forced position, motors stay on
s = fake(homed="xyz", z=45.0)
v = w.move_bed(by=10)
assert v["z"] == 55.0 and v["source"] == "homed" and s == ["G90", "G1 Z55.0 F900", "M400"], (v, s)

# refusals: a job running, nothing known, bad input
fake(state="printing")
assert refused(PermissionError, by=-1)
os.remove(w.LAST_Z)
s = fake()
assert refused(ValueError, by=-1) and s == []
w.remember_z(100)
fake()
assert refused(ValueError) and refused(ValueError, z=50, by=1) and refused(ValueError, z=float("nan"))
assert refused(ValueError, by=-1, tallest=500) and refused(ValueError, by=-1, tallest=-5)
print("bed height checks passed")
