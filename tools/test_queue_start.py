"""Workshop's queue start: one job starts, it leaves the queue, and the queue is never told to run (starting it and
pausing straight after started nothing, 22 Nov 2026).  python tools/test_queue_start.py"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402

w.record = lambda *a, **k: None
calls = []


def moonraker(method, path, body=None, headers=None, timeout=30):
    calls.append((method, path))
    if path == "/server/job_queue/status":
        return io.BytesIO(json.dumps({"result": {"queued_jobs": [{"job_id": "A1", "filename": "seam test.gcode"},
                                                                  {"job_id": "B2", "filename": "next.gcode"}]}}).encode())
    return io.BytesIO(b'{"result": "ok"}')


w.moonraker = moonraker
H = next(v for v in vars(w).values() if isinstance(v, type) and hasattr(v, "guard"))
h = H.__new__(H)
h.command, h.path, h.headers = "POST", "/moonraker/server/job_queue/start", {"X-Workshop-User": "test"}
sent = []
h.send = lambda code, body=None, *a: sent.append((code, body))
h.guard = lambda path: setattr(h, "_checked", "seam test.gcode")   # the real guard notes the first job it checked
h.allowed = lambda: True
h.body = lambda: b""
h.proxy = lambda *a, **k: calls.append(("PROXY", a[0]))
h.route()
assert sent == [(200, {"result": "ok", "started": "seam test.gcode"})], sent
assert ("DELETE", "/server/job_queue/job?job_ids=A1") in calls and ("POST", "/printer/print/start?filename=seam%20test.gcode") in calls, calls
assert not any("job_queue/start" in p or "job_queue/pause" in p for _, p in calls), calls   # the queue never runs
# start first, then take the job off the queue: a failed start keeps it (round review, 25 Nov)
assert calls.index(("POST", "/printer/print/start?filename=seam%20test.gcode")) < calls.index(("DELETE", "/server/job_queue/job?job_ids=A1"))
calls.clear()
sent.clear()
ok = w.moonraker
def failing(method, path, **k):
    if path.startswith("/printer/print/start"):
        calls.append((method, path))
        raise OSError("Klippy not ready")
    return ok(method, path, **k)
w.moonraker = failing
h.route()
assert sent[0][0] == 502 and not any(m == "DELETE" for m, _ in calls), (sent, calls)
# started, but taking it off the queue failed: still a success, logged, with a warning (#54 review)
def no_delete(method, path, **k):
    if method == "DELETE":
        raise OSError("timed out")
    return ok(method, path, **k)
w.moonraker = no_delete
sent.clear()
h.route()
assert sent[0][0] == 200 and "still in the queue" in sent[0][1]["warning"], sent
w.moonraker = ok

# the first job changed between the guard's look and the start's look: nothing starts (#106 review)
calls.clear()
sent.clear()
h.guard = lambda path: setattr(h, "_checked", "drying run.gcode")
h.route()
assert sent[0][0] == 409 and not any(p.startswith("/printer/print/start") for _, p in calls), (sent, calls)

# the real guard: ?expect= names the job the person checked the bed for; another first job is refused
import printer  # noqa: E402
printer.heads_not_loaded = lambda f: []
w.bed = lambda *a, **k: {"state": "clear"}
G = H.guard
w.CFG.update(moonraker="http://test", camera="http://test/cam")
h2 = H.__new__(H)
h2.command, h2.headers, h2.body = "POST", {}, lambda: b""
h2.printer_busy = lambda: False
assert "queue changed" in G(h2, "/server/job_queue/start?expect=dry-pla-55c-4h.gcode")
assert G(h2, "/server/job_queue/start?expect=seam%20test.gcode") is None and h2._checked == "seam test.gcode"
assert G(h2, "/server/job_queue/start") is None   # Claude and older pages send no expect: the start still pins the job
print("queue start check passed")
