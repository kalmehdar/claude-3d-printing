"""One push at 08:00 London time listing what needs a person, nothing when nothing does, once a day even across a restart.
python tools/test_morning_push.py"""
import calendar
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import printer  # noqa: E402
import workshop  # noqa: E402

lines = workshop.morning_lines({"state": "part waiting", "file": "turbo-granny.gcode", "t": 1},
                               [{"what": "Wash the PEI plate: dish soap", "due": True}, {"what": "Grease", "due": False}],
                               {"T0": {"spool": "PLA red", "start_g": 1000, "used_g": 850}, "T1": {"spool": "PLA white", "start_g": 1000, "used_g": 10}},
                               [{"filename": "a.gcode"}, {"filename": "b.gcode"}])
assert lines == ['turbo-granny is still on the bed: take it off and tap "I took it off".', "Maintenance due: Wash the PEI plate.",
                 "Running low: T0 PLA red about 150 g.", "2 jobs waiting in the queue: a.gcode and more."], lines
assert workshop.morning_lines({"state": "clear"}, [], {}, []) == []

d = tempfile.mkdtemp()
workshop.MORNING = os.path.join(d, "morning.txt")
pushed = []
printer.push = lambda *a, **k: pushed.append(a)
workshop.record = lambda *a, **k: None
workshop.bed = lambda *a, **k: {"state": "part waiting", "file": "x.gcode", "t": 42}
workshop.maintenance = lambda *a, **k: []
workshop.spools = lambda *a, **k: {}
workshop._get = lambda *a, **k: {"queued_jobs": []}
seven = calendar.timegm((2026, 11, 30, 7, 59, 0))
assert workshop.morning_summary(seven) is None and not pushed            # before 08:00
assert workshop.morning_summary(seven + 120) and len(pushed) == 1         # 08:01
assert workshop.morning_sent()[1] == 42                                   # remembered on disk: no separate bed reminder, even after a restart
told = []
printer.push = lambda *a, **k: told.append(a) or pushed.append(a)
workshop.bed_nudge = lambda *a, **k: "would remind"
workshop.warn_bed_waiting()
assert not told, told
printer.push = lambda *a, **k: pushed.append(a)
assert workshop.morning_summary(seven + 3600) is None and len(pushed) == 1  # once a day, the file remembers across a restart
workshop.maintenance = lambda *a, **k: (_ for _ in ()).throw(OSError("printer slow"))   # the summary still goes out
workshop.spools = lambda *a, **k: {"T0": {"spool": "PLA", "start_g": 100}}              # no used_g: no crash
summer = calendar.timegm((2026, 7, 1, 7, 1, 0))                            # 08:01 in London (BST), 07:01 UTC
assert workshop.morning_summary(summer) and len(pushed) == 2
print("ok")
