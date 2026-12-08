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


def fake(homed="", z=45.0, state="standby", last_height=25.0, end_time=0, fail_on=None, state_after=None):
    sent = []
    calls = {"n": 0}

    def moonraker(method, path, timeout=None):
        if path.startswith("/printer/objects/query"):
            calls["n"] += 1
            now = state_after if (state_after and calls["n"] > 1) else state
            return io.BytesIO(json.dumps({"result": {"status": {"print_stats": {"state": now},
                                                                 "toolhead": {"homed_axes": homed, "position": [0, 0, z, 0]}}}}).encode())
        if path.startswith("/server/history"):
            return io.BytesIO(json.dumps({"result": {"jobs": [{"end_time": end_time, "metadata": {"object_height": last_height}}]}}).encode())
        cmd = urllib.parse.unquote(path.split("script=", 1)[1])
        if fail_on and cmd.startswith(fail_on):
            raise OSError("printer timed out")
        sent.append(cmd)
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
assert w.move_bed(z=1)["z"] == float(w.BED_FLOOR) == 10.0, s
w.bed("part waiting", file="a.gcode")
s = fake()
assert w.move_bed(z=1)["z"] == 25.0 + w.VIEW_GAP, s
s = fake()
assert w.move_bed(z=1, tallest=60)["z"] == 60.0 + w.VIEW_GAP
s = fake()   # tallest_mm only ever raises the limit: 0 can't take the gap over the last print away (review P0)
assert w.move_bed(z=1, tallest=0)["z"] == 25.0 + w.VIEW_GAP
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
# booleans and strings are not numbers (float(True) is 1.0)
assert refused(ValueError, z=True) and refused(ValueError, by="5") and refused(ValueError, by=-1, tallest=False)

# a part on the plate whose height can't be read: down is fine, up is refused without tallest_mm (review P0)
w.remember_z(150)
w.bed("part waiting", file="dry-petg.gcode")
s = fake(last_height=None)
assert refused(ValueError, by=-10) and s == []
s = fake(last_height=None)
assert w.move_bed(by=10)["z"] == 160.0
s = fake(last_height=None)
assert w.move_bed(by=-10, tallest=40)["z"] == 150.0

# once a job ends (or Workshop restarts, or a move fails) the height is forgotten: refuse, home instead (review P1)
w.bed("clear")
w.remember_z(30)
w.forget_z()
s = fake()
assert w.bed_height()["z"] is None and refused(ValueError, by=50) and s == []
# the watcher's own readings: only while homed and not printing
s = fake(homed="xyz", z=33.0, state="printing")
w.remember_z()
assert w.trusted_z() is None
s = fake(homed="xyz", z=33.0)
w.remember_z()
assert w.trusted_z() == 33.0

# one move at a time: a second while one runs is refused, never stacked (review P0)
w.remember_z(100)
assert w.BED_LOCK.acquire(blocking=False)
s = fake()
assert refused(w.BedBusy, by=-1) and s == []
w.BED_LOCK.release()

# a failed move still turns the motors off again (unhomed), and lets go of the lock (review P1)
s = fake(fail_on="G1 ")
try:
    w.move_bed(by=10)
    raise AssertionError("no error")
except OSError:
    pass
assert s[-1] == "M84" and not w.BED_LOCK.locked() and w.trusted_z() is None, s   # and the height is forgotten
w.remember_z(100)
# ...but never under a print that started meanwhile
s = fake(fail_on="G1 ", state_after="printing")
try:
    w.move_bed(by=10)
except OSError:
    pass
assert "M84" not in s, s
w.remember_z(100)

# an unknown part: tallest_mm 0 does not unlock raising
w.bed("part waiting", file="dry.gcode")
s = fake(last_height=None)
assert refused(ValueError, by=-10, tallest=0) and s == []
w.bed("clear")

# the lift after a print never waits on a bed move, and never runs once someone has found the bed (review P0)
def fake_lift(homed="", state="complete"):
    sent = []

    def moonraker(method, path, timeout=None):
        if path.startswith("/server/files/metadata"):
            return io.BytesIO(json.dumps({"result": {"object_height": 30.0}}).encode())
        if path.startswith("/printer/objects/query"):
            return io.BytesIO(json.dumps({"result": {"status": {"print_stats": {"state": state}, "idle_timeout": {"state": "Idle"},
                                                                 "toolhead": {"homed_axes": homed}}}}).encode())
        sent.append(urllib.parse.unquote(path.split("script=", 1)[1]))
        return io.BytesIO(b"{}")
    w.moonraker = moonraker
    return sent


w.forget_z()
assert w.BED_LOCK.acquire(blocking=False)
s = fake_lift()
assert w.lift_after_print("a.gcode", wait=1) is None and s == [], s   # a move is running: leave it
w.BED_LOCK.release()
w.remember_z(50)   # someone homed and raised the bed since PRINT_END
s = fake_lift()
assert w.lift_after_print("a.gcode", wait=1) is None and s == [], s
w.forget_z()
s = fake_lift()
assert w.lift_after_print("a.gcode", wait=1) == w.view_height(30.0) and s[0] == "SET_KINEMATIC_POSITION Z=200", s

# a failed lift forgets the height and turns the motors off (review round 3)
w.forget_z()
s = fake_lift()
def failing(method, path, timeout=None, _inner=w.moonraker):
    if "script=G1" in path:
        raise OSError("timed out")
    return _inner(method, path, timeout)
w.moonraker = failing
try:
    w.lift_after_print("a.gcode", wait=1)
    raise AssertionError("no error")
except OSError:
    pass
assert w.trusted_z() is None and s[-1] == "M84", s

# a start forgets the height at once (it must not stay trusted through the print and the cancel)
w.remember_z(200)
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "workshop.py"), encoding="utf-8").read()
assert "forget_z()   # from here the print decides where the bed goes" in src
assert '(prev in ("printing", "paused")) != (s["state"] in ("printing", "paused"))' in src

# view_bed: a smaller tallest_mm can't lower the gap over a part still on the plate
w.bed("part waiting", file="a.gcode")
s = fake(last_height=60.0)
w.remember_z(200)
v = w.view_bed(tallest=0)
assert v["z"] == 60.0 + w.VIEW_GAP, (v, s)
try:
    w.view_bed(tallest=True)
    raise AssertionError("took true as a height")
except ValueError:
    pass
print("bed height checks passed")
