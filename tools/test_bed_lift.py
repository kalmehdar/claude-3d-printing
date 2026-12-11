"""Checks lift_after_print() against a fake printer: Z only, after PRINT_END's M84, never for tall parts or a homed
printer, motors off again at the end.  python tools/test_bed_lift.py"""
import io
import json
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402

w.record = lambda *a, **k: None
import tempfile  # noqa: E402
w.LAST_Z = os.path.join(tempfile.mkdtemp(), "last-z.json")   # never the real one in the home folder
w.forget_z()   # a print has just ended: nobody has found the bed since


def fake(height, homed=""):
    sent = []

    def moonraker(method, path, timeout=None):
        if path.startswith("/server/files/metadata"):
            return io.BytesIO(json.dumps({"result": {"object_height": height}}).encode())
        if path.startswith("/printer/objects/query"):
            return io.BytesIO(json.dumps({"result": {"status": {"print_stats": {"state": "complete"}, "idle_timeout": {"state": "Idle"},
                                                                 "toolhead": {"homed_axes": homed}}}}).encode())
        sent.append(urllib.parse.unquote(path.split("script=", 1)[1]))
        return io.BytesIO(b"{}")
    w.moonraker = moonraker
    return sent


s = fake(30.0)
z = w.lift_after_print("a.gcode", wait=1)
assert z == w.view_height(30.0) and s == ["SET_KINEMATIC_POSITION Z=200", "G90", f"G1 Z{z} F600", "M400", "M84"], s
assert not any(c.startswith(("G28", "G1 X", "G1 Y")) or " X" in c or " Y" in c for c in s), s   # Z only, never homes
# after the photos the bed goes all the way down from the Z the lift left, Z only, motors off (Khalid, 11 Dec)
s = fake(30.0)
assert w.bed_down_after_print("a.gcode") == w.BED_BOTTOM and s == [f"SET_KINEMATIC_POSITION Z={z}", "G90", "G1 Z270 F600", "M400", "M84"], s
s = fake(30.0)
assert w.bed_down_after_print("a.gcode") is None and s == []   # already at the bottom: nothing sent
w.forget_z()
s = fake(30.0)
assert w.bed_down_after_print("a.gcode") is None and s == []   # nobody vouches for Z: never moved from a guess
s = fake(195.0)
assert w.lift_after_print("tall.gcode", wait=1) is None and s == []   # PRINT_END does not park tall parts at Z200
s = fake(30.0, homed="xyz")
assert w.lift_after_print("a.gcode", wait=1) is None and s == []   # still homed: PRINT_END not done, nothing sent

# view_bed without homing: raise only, from the remembered Z (the bed can only have sunk below it since)
import tempfile  # noqa: E402
w.LAST_Z = os.path.join(tempfile.mkdtemp(), "last-z.json")


def fake_view(homed=""):
    sent = []

    def moonraker(method, path, timeout=None):
        if path.startswith("/printer/objects/query"):
            return io.BytesIO(json.dumps({"result": {"status": {"print_stats": {"state": "standby"}, "toolhead": {"homed_axes": homed, "position": [0, 0, 45.0, 0]}}}}).encode())
        if path.startswith("/server/history"):
            return io.BytesIO(json.dumps({"result": {"jobs": [{"end_time": 0, "metadata": {"object_height": 25.0}}]}}).encode())
        sent.append(urllib.parse.unquote(path.split("script=", 1)[1]))
        return io.BytesIO(b"{}")
    w.moonraker = moonraker
    return sent


w.remember_z(200)
s = fake_view()
v = w.view_bed()
assert v == {"z": 45.0, "homed": False} and s == ["SET_KINEMATIC_POSITION Z=200.0", "G90", "G1 Z45.0 F600", "M400", "M84"], (v, s)
assert w.known_z() == 45.0
s = fake_view()   # already at the view height: raising is not possible, so it homes as before (never moves down blind)
assert w.view_bed()["homed"] is True and s[0] == "G28" and s[-1] == "M400", s   # the photo waits for the bed
os.remove(w.LAST_Z)
s = fake_view()   # nothing remembered: homes
assert s == [] and w.view_bed()["homed"] is True and s[0] == "G28", s

# lower_bed without homing: down only, from the remembered Z, Z only, motors off after
w.remember_z(45)
s = fake_view()
v = w.lower_bed()
assert v == {"z": 200.0, "moved": True} and s == ["SET_KINEMATIC_POSITION Z=45.0", "G90", "G1 Z200.0 F900", "M400", "M84"], (v, s)
assert w.known_z() == 200.0
s = fake_view()
assert w.lower_bed(100) == {"z": 200.0, "moved": False} and s == [], s   # never up
s = fake_view(homed="xyz")   # homed: the printer's own Z (45), no forced position, motors stay on
assert w.lower_bed(150)["moved"] and s == ["G90", "G1 Z150.0 F900", "M400"], s
os.remove(w.LAST_Z)
s = fake_view()
try: w.lower_bed(); raise AssertionError("moved with no known Z")
except ValueError: pass
assert s == []
for bad in (0, 251):
    try: w.lower_bed(bad); raise AssertionError(f"accepted Z {bad}")
    except ValueError: pass
print("bed lift checks passed")
