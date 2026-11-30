"""A stopped print takes a one-tap reason; History shows it; only the listed reasons are accepted.
python tools/test_fail_why.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

workshop.WHY = os.path.join(tempfile.mkdtemp(), "fail-why.json")
assert workshop.fail_why() == {}
workshop.fail_why("00A1", "came off the bed", who="Khalid", now=5)
workshop.fail_why("00A2", "spaghetti", who="Mohamed")
workshop.fail_why("00A1", "layer shift", who="Khalid")             # a mis-tap is changed, not doubled
d = workshop.fail_why()
assert d["00A1"]["why"] == "layer shift" and d["00A2"]["who"] == "Mohamed" and len(d) == 2
try:
    workshop.fail_why("00A3", "the cat did it")
    raise SystemExit("an unlisted reason was saved")
except ValueError:
    pass
assert "00A3" not in workshop.fail_why()

jobs = [{"job_id": "00A1", "filename": "a.gcode", "status": "cancelled", "start_time": 1, "end_time": 2},
        {"job_id": "00A9", "filename": "b.gcode", "status": "completed", "start_time": 1, "end_time": 2}]
rows = workshop.history(jobs=jobs, photos=[], who=lambda j: "")
assert rows[0]["why"] == "layer shift" and rows[1]["why"] is None
print("ok")
assert workshop.past_reasons("a.gcode", rows + [{"file": "a.gcode", "why": "layer shift"}, {"file": "b.gcode", "why": "spaghetti"}]) \
    == {"layer shift": 2}
print("ok past reasons")
