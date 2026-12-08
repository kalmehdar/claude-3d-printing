"""A start whose only problem is a head with its spool parked at the feeder (preload_finish): Workshop loads the head, waits
out "auto feeding batch is in progress", then starts, answering 202 at once with /api/start-status to follow. Anything
else in the way still refuses as before, and a load that fails starts nothing (8 Dec 2026: T3 took 75 s of manual load
and retries).  Pretend printer, no real commands.  python tools/test_start_loads_heads.py"""
import io
import json
import os
import sys
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402
import printer  # noqa: E402
import printer_mcp  # noqa: E402

H = w.Handler
w.CFG.update(moonraker="http://test", camera="http://test/cam")
w.START_RETRY = 0
LOG = []
w.record = lambda what, detail="", who="", via="": LOG.append((what, detail, who))


class U1:
    """Feeder states, the queue, the bed and Moonraker's answers to a start."""
    def __init__(self, states=None, start_answers=(), queue_state="ready_paused", soft=(0, 0, 0, 0)):
        self.states = dict(states or {0: "load_finish", 1: "load_finish", 2: "load_finish", 3: "preload_finish"})
        self.start_answers = list(start_answers)   # each an error message (HTTP 400) or None (ok); then ok for ever
        self.queue_state, self.soft, self.calls, self.loads = queue_state, list(soft), [], []
        self.bed = "clear"
        self.load_fails = None
        self.load_leaves = False
        self.jobs = [{"job_id": "J1", "filename": "part.gcode"}]

    def heads_not_loaded(self, fname):
        return [f"T{i} not loaded into the head ({st})" for i, st in sorted(self.states.items())
                if st != "load_finish" and i in (0, 3)]   # the file uses T0 and T3

    def query(self, *objs):
        return {"print_task_config": {"filament_soft": self.soft}}

    def channel_state(self, i):
        return self.states[i]

    def load(self, which):
        self.loads.append(which)
        assert self.start_attempts() == 0, "nothing starts before the load"
        if self.load_fails:
            raise SystemExit(self.load_fails)
        if not self.load_leaves:
            for h in which.split(","):
                self.states[int(h[1])] = "load_finish"

    def start_attempts(self):
        return sum(1 for m, p in self.calls if m == "POST" and p.startswith("/printer/print/start"))

    def moonraker(self, method, path, body=None, headers=None, timeout=30):
        self.calls.append((method, path))
        if path == "/server/job_queue/status":
            return io.BytesIO(json.dumps({"result": {"queue_state": self.queue_state, "queued_jobs": self.jobs}}).encode())
        if path.startswith("/printer/objects/query"):
            return io.BytesIO(json.dumps({"result": {"status": {"print_stats": {"state": "standby"}}}}).encode())
        if method == "POST" and path.startswith("/printer/print/start") and self.start_answers:
            msg = self.start_answers.pop(0)
            if msg:
                raise urllib.error.HTTPError(path, 400, "Bad Request", {}, io.BytesIO(json.dumps({"error": {"code": 400, "message": msg}}).encode()))
        return io.BytesIO(b'{"result": "ok"}')

    def install(self):
        printer.heads_not_loaded, printer.query, printer.channel_state, printer.load = \
            self.heads_not_loaded, self.query, self.channel_state, self.load
        w.moonraker = self.moonraker
        w.bed = lambda *a, **k: {"state": self.bed}
        return self


def request(path):
    h = H.__new__(H)
    h.command, h.path, h.headers = "POST", "/moonraker" + path, {"X-Workshop-User": "Khalid"}
    h.sent = []
    h.send = lambda code, body=None, *a: h.sent.append((code, body))
    h.allowed = lambda: True
    h.body = lambda: b""
    h.proxy = lambda *a, **k: h.sent.append(("PROXY", a[0]))
    h.route()
    return h.sent[0]


def finish():
    if w._unloading:
        w._unloading[0].join(10)
    return dict(w._start_job)


def guard(path):
    g = H.__new__(H)
    g.command, g.headers = "POST", {}
    g.body = lambda: b""
    g.printer_busy = lambda: False
    return g.guard(path), g.__dict__.get("_load_first")


START = "/printer/print/start?filename=part.gcode"
FEEDING = "auto feeding batch is in progress, cannot start print!"

# which refusals may load first: every problem a parked head, nothing soft
assert w.parked_heads(["T3 not loaded into the head (preload_finish)"], U1().install()) == [3]
assert w.parked_heads(["T0 not loaded into the head (preload_finish)", "T3 not loaded into the head (preload_finish)"], printer) == [0, 3]
assert w.parked_heads(["T3 not loaded into the head (preload_finish)", "T0 not loaded into the head (unload_finish)"], printer) == []
assert w.parked_heads(["T3 not loaded into the head (preload_finish)", "the file heats the bed to 0 C (re-slice for the real plate)"], printer) == []
assert w.parked_heads([], printer) == []
U1(soft=(0, 0, 0, 1)).install()
assert w.parked_heads(["T3 not loaded into the head (preload_finish)"], printer) == []   # soft filament: only from the screen
assert w.head_words([3]) == "head 4" and w.head_words([0, 3]) == "heads 1 and 4" and w.head_words([0, 1, 3]) == "heads 1, 2 and 4"

# the guard still refuses with the same words, and notes the heads only when nothing else is in the way
u = U1().install()
assert guard(START) == ("T3 not loaded into the head (preload_finish)", [3])
u.bed = "part waiting"
why, heads = guard(START)
assert "still on the bed" in why and not heads, (why, heads)
u.bed, u.queue_state = "clear", "ready"
why, heads = guard(START)
assert "queue is running" in why and not heads, (why, heads)
u.queue_state, u.states[0] = "ready_paused", "unload_finish"   # T0 empty, T3 parked: no load, the refusal names both
why, heads = guard(START)
assert "T0 not loaded" in why and "T3 not loaded" in why and not heads, (why, heads)

# no parked head: the start goes straight to the printer as before
u = U1(states={0: "load_finish", 1: "load_finish", 2: "load_finish", 3: "load_finish"}).install()
assert request(START) == ("PROXY", START) and not u.loads

# an empty head is still refused outright, nothing loaded
u = U1(states={0: "unload_finish", 1: "load_finish", 2: "load_finish", 3: "load_finish"}).install()
code, body = request(START)
assert code == 409 and "T0 not loaded" in body["error"] and not u.loads, (code, body)

# the bed not marked clear: refused, nothing loaded
u = U1().install()
u.bed = "part waiting"
code, body = request(START)
assert code == 409 and "still on the bed" in body["error"] and not u.loads, (code, body)

# the friction: T3 parked. One start loads it, waits out "auto feeding batch is in progress", then starts
LOG.clear()
u = U1(start_answers=[FEEDING, FEEDING]).install()
code, body = request(START)
assert code == 202 and body["loading"] == ["T3"] and body["status"] == "/api/start-status", (code, body)
assert body["message"] == "Loading head 4, then starting part.gcode", body
job = finish()
assert job["state"] == "started" and job["message"] == "Loaded head 4 and started part.gcode", job
assert u.loads == ["T3"] and u.start_attempts() == 3, (u.loads, u.calls)
assert ("loading, then starting", "part.gcode: head 4 (T3)", "Khalid") in LOG and ("started", "part.gcode", "Khalid") in LOG, LOG

# two parked heads load in one batch
u = U1(states={0: "preload_finish", 1: "load_finish", 2: "load_finish", 3: "preload_finish"}).install()
code, body = request(START)
assert code == 202 and body["message"].startswith("Loading heads 1 and 4"), body
assert finish()["state"] == "started" and u.loads == ["T0,T3"], u.loads

# the load fails: nothing starts, and it says why
LOG.clear()
u = U1().install()
u.load_fails = "AUTO_FEEDING_BATCH ACTION=START: the printer did not finish in 240 s; check it"
assert request(START)[0] == 202
job = finish()
assert job["state"] == "failed" and "loading head 4 failed" in job["message"] and "Nothing was started" in job["message"], job
assert u.start_attempts() == 0 and any(x[0] == "did not start" for x in LOG), (u.calls, LOG)

# the load ends but the head is still parked: nothing starts
u = U1().install()
u.load_leaves = True
assert request(START)[0] == 202
job = finish()
assert job["state"] == "failed" and "head 4 did not load" in job["message"] and u.start_attempts() == 0, job

# the printer refuses for another reason after the load: not retried, not started
u = U1(start_answers=["Printer is already printing"]).install()
assert request(START)[0] == 202
job = finish()
assert job["state"] == "failed" and "already printing" in job["message"] and u.start_attempts() == 1, job

# the feed batch never clears: gives up, says so
w.START_AFTER_LOAD = 0
u = U1(start_answers=[FEEDING] * 50).install()
assert request(START)[0] == 202
job = finish()
assert job["state"] == "failed" and "still refused" in job["message"] and u.start_attempts() == 1, job
w.START_AFTER_LOAD = 240

# the bed is marked not clear while the head loads: the start after the load goes through the guard again and stops
u = U1().install()
real_load = u.load
def load_then_part_appears(which):
    real_load(which)
    u.bed = "part waiting"
printer.load = load_then_part_appears
assert request(START)[0] == 202
job = finish()
assert job["state"] == "failed" and "still on the bed" in job["message"] and u.start_attempts() == 0, job

# while one load-then-start runs, another start (or a Load) waits; the status names each head's feed step
import threading  # noqa: E402
gate = threading.Event()
u = U1().install()
def slow_load(which):
    u.loads.append(which)
    u.states[3] = "load_feeding"
    gate.wait(10)
    u.states[3] = "load_finish"
printer.load = slow_load
assert request(START)[0] == 202
code, body = request(START)
assert code == 409 and "Workshop is loading T3" in body["error"], (code, body)
assert not w.start_unload("T1", "load"), "a Load while the start's load runs would fight it for the feeder"
st = w.start_status()
assert st["state"] == "loading" and st["steps"] == {"T3": "load_feeding"} and "(head 4: feeding)" in st["message"], st
gate.set()
assert finish()["state"] == "started"

# the queue: the job the guard checked is loaded for, then started off the queue with the queue held
u = U1(start_answers=[FEEDING]).install()
code, body = request("/server/job_queue/start?expect=part.gcode")
assert code == 202 and body["file"] == "part.gcode", (code, body)
job = finish()
assert job["state"] == "started", job
assert ("DELETE", "/server/job_queue/job?job_ids=J1") in u.calls and u.start_attempts() == 2, u.calls
assert not any("job_queue/start" in p for _, p in u.calls), u.calls   # the queue never runs

# Claude (printer_mcp) follows a 202 to the end and says what happened
printer_mcp.START_EVERY = 0
answers = [{"state": "loading", "message": "Loading head 4, then starting part.gcode (head 4: feeding)"},
           {"state": "started", "message": "Loaded head 4 and started part.gcode"}]
printer_mcp.http = lambda m, p, *a, **k: answers.pop(0)
r202 = {"loading": ["T3"], "file": "part.gcode", "message": "Loading head 4, then starting part.gcode"}
assert printer_mcp.follow_start(r202, "Started part.gcode.") == "Loaded head 4 and started part.gcode."
assert printer_mcp.follow_start("ok", "Started part.gcode.") == "Started part.gcode."
printer_mcp.http = lambda m, p, *a, **k: {"state": "failed", "message": "loading head 4 failed: x. Nothing was started"}
try:
    printer_mcp.follow_start(r202, "Started.")
    raise AssertionError("a failed load must not read as started")
except RuntimeError as e:
    assert str(e).startswith("Not started: loading head 4 failed"), e

# printer.load takes several heads for one batch
class Feeder:
    def __init__(self):
        self.ch, self.sent = {1: "preload_finish", 3: "preload_finish"}, []

    def call(self, path, method="GET", body=None, timeout=15, raw=False):
        cmd = printer.urllib.parse.unquote(path.split("script=", 1)[1]) if "script=" in path else path
        self.sent.append(cmd)
        if "STAGE=prepare" in cmd:
            self.ch[int(cmd.split("EXTRUDER=")[1].split()[0])] = "load_finish"
        return {}

    def query(self, o):
        if o == "print_stats":
            return {o: {"state": "standby"}}
        if o == "print_task_config":
            return {o: {"filament_exist": [1] * 4, "filament_soft": [0] * 4}}
        if o == "machine_state_manager":
            return {o: {"main_state": 0}}
        if o.startswith("filament_feed"):
            return {o: {f"extruder{i}": {"channel_state": self.ch.get(i, "load_finish")} for i in range(4)}}
        return {o: {"target": 0, "temperature": 0}}


import importlib  # noqa: E402
importlib.reload(printer)   # the real load and channel_state again
printer.time.sleep = lambda s: None
f = Feeder()
printer.call, printer.query = f.call, f.query
printer.load("T1,T3")
preps = [c for c in f.sent if "STAGE=prepare" in c]
assert len(preps) == 2 and "EXTRUDER=1 NEXT_EXTRUDER=3" in preps[0] and "EXTRUDER=3 LOAD=1" in preps[1], f.sent
assert f.sent.count("AUTO_FEEDING_BATCH ACTION=START") == 1 and f.sent[-1] == "AUTO_FEEDING_BATCH ACTION=STOP", f.sent
print("start loads parked heads checks passed")
