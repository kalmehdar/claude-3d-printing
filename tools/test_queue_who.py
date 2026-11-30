"""The queue says who added each job, from the activity log.  python tools/test_queue_who.py"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

log = [json.dumps(x) for x in (
    {"t": 1000, "who": "Khalid", "what": "queued", "detail": "a.gcode"},
    {"t": 5000, "who": "Mohamed", "what": "sliced and queued", "detail": "b.gcode: 1h 2m, 30 g"},
    {"t": 5010, "who": "Khalid", "what": "queued", "detail": "a.gcode"},
    {"t": 9000, "who": "Khalid", "what": "started", "detail": "c.gcode"},
    {"t": 20000, "who": "Mohamed", "what": "queued", "detail": "d.gcode,e.gcode"})] + ["not json"]
jobs = [{"job_id": "1", "filename": "a.gcode", "time_added": 5008}, {"job_id": "2", "filename": "b.gcode", "time_added": 4990},
        {"job_id": "3", "filename": "c.gcode", "time_added": 9000}, {"job_id": "4", "filename": "a.gcode", "time_added": 99999},
        {"job_id": "5", "filename": "e.gcode", "time_added": 20001}]
got = workshop.queue_who(jobs, log)
assert got == {"1": "Khalid", "2": "Mohamed", "5": "Mohamed"}, got   # nearest add wins; a start is not an add; too far away says nothing
print("ok")
