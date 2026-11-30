"""Weighing a spool on the kitchen scale sets what is left and keeps its name, dates and use.  python tools/test_spool_weigh.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

workshop.SPOOLS = os.path.join(tempfile.mkdtemp(), "spools.json")
workshop.spools({"T0": {"spool": "Snapmaker PLA", "start_g": 1000, "used_g": 300, "since": 5, "dried": 9}})
sp = workshop.spool_weighed("T0", 420)
assert sp == {"spool": "Snapmaker PLA", "start_g": 720, "used_g": 300, "since": 5, "dried": 9}, sp
assert workshop.spools()["T0"]["start_g"] - workshop.spools()["T0"]["used_g"] == 420
for head, left in (("T1", 100), ("T0", -1), ("T0", 6000), ("T0", float("nan"))):
    try:
        workshop.spool_weighed(head, left)
        raise AssertionError((head, left))
    except ValueError:
        pass
print("ok")
