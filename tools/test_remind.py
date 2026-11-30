"""Start reminders never start a print: when the time comes and the printer is free they move the job to the front and
send one phone alert; a busy printer makes them wait; a job gone from the queue drops its reminder.
python tools/test_remind.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import printer  # noqa: E402
import workshop  # noqa: E402

rows = [{"job_id": "A", "file": "a.gcode", "at": 100, "who": "Khalid"}, {"job_id": "B", "file": "b.gcode", "at": 500},
        {"job_id": "C", "file": "gone.gcode", "at": 50}]
fire, keep = workshop.due_reminders(rows, 200, False, {"A", "B"})
assert [x["job_id"] for x in fire] == ["A"] and [x["job_id"] for x in keep] == ["B"]
two = rows + [{"job_id": "D", "at": 90}]
assert [x["job_id"] for x in workshop.due_reminders(two, 200, False, {"A", "B", "D"})[0]] == ["D"]   # one alert per pass, the earliest
fire, keep = workshop.due_reminders(rows, 200, True, {"A", "B"})
assert fire == [] and [x["job_id"] for x in keep] == ["A", "B"]           # printing: wait

workshop.REMIND = os.path.join(tempfile.mkdtemp(), "remind.json")
workshop.reminders(rows)
sent, pushes = [], []
workshop.CFG["url"] = "https://workshop.example"
QS = ["ready"]
workshop._get = lambda path, **k: {"status": {"print_stats": {"state": "complete"}}} if path.startswith("/printer/objects") \
    else {"queue_state": QS[0], "queued_jobs": [{"job_id": "A", "filename": "a.gcode"}, {"job_id": "B", "filename": "b.gcode"}]}


class R:
    def read(self):
        return b"{}"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


workshop.moonraker = lambda method, path, **k: sent.append((method, path)) or R()
workshop.record = lambda *a, **k: None
printer.push = lambda *a, **k: pushes.append((a, k))
assert workshop.fire_reminders(200) == [] and not sent    # the queue is running: it picks its own next job, so wait
QS[0] = "paused"
workshop.fire_reminders(200)
assert sent == [("POST", "/server/job_queue/jump?job_id=A")], sent       # only a reorder: no start of any kind
assert not any("start" in p for _, p in sent)
assert len(pushes) == 1 and pushes[0][0][0] == "a is ready to start" and pushes[0][1]["click"] == "https://workshop.example/#queue"
assert [x["job_id"] for x in workshop.reminders()] == ["B"]                 # fired and gone ones are removed
workshop.reminders([{"job_id": "B", "file": "b.gcode", "at": 500}])
H = workshop.Handler                                      # Cancel reminder: DELETE with the job in the query string
h = H.__new__(H)
h.command, h.path = "DELETE", "/api/remind?job_id=B"
h.headers = {"Host": "127.0.0.1:1", "X-Workshop": "1", "X-Workshop-User": "Khalid"}
out = []
h.send = lambda code, body=None, *a, **k: out.append((code, body))
h.route()
assert out and out[0][0] == 200 and workshop.reminders() == [], (out, workshop.reminders())
print("ok")
