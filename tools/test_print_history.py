"""Print history: past prints with result, grams per head, who started them and the gallery photo, for the History tab
(/api/history) and printer_history. The jobs follow the U1's real Moonraker history (28 Nov). Read-only: a POST is not served.
python tools/test_print_history.py  (no printer: Moonraker, the gallery and the activity log are faked)"""
import http.server
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402
import printer_mcp  # noqa: E402

META2 = {"filament_used_mm": [0.0, 0.0, 764.71, 7168.92], "filament_weight": [0.0, 0.0, 2.26, 21.38], "filament_weight_total": 23.64}
JOBS = [
    {"job_id": "00003B", "filename": "kc.gcode", "status": "in_progress", "start_time": 1795990000.0, "end_time": None,
     "print_duration": 600.0, "total_duration": 700.0, "filament_used": 1000.0, "metadata": META2},
    {"job_id": "000039", "filename": "scraper-ergonomic-fine.gcode", "status": "completed", "start_time": 1795901476.4, "end_time": 1795905176.9,
     "print_duration": 3300.2, "total_duration": 3700.4, "filament_used": 7372.99,
     "metadata": {"filament_used_mm": [0, 0, 0, 7377.69], "filament_weight": [0, 0, 0, 22.0], "filament_weight_total": 22.0}},
    {"job_id": "000038", "filename": "kc.gcode", "status": "cancelled", "start_time": 1795890000.0, "end_time": 1795891000.0,
     "print_duration": 900.0, "total_duration": 1000.0, "filament_used": 3966.8, "metadata": META2},
    {"job_id": "000037", "filename": "old.gcode", "status": "klippy_shutdown", "start_time": 1795800000.0, "end_time": 1795800500.0,
     "print_duration": 400.0, "total_duration": 500.0, "filament_used": 0.0, "metadata": {}, "exists": False},
]
PHOTOS = [{"t": 1795905212.7, "file": "scraper-ergonomic-fine.gcode", "photo": "20261128-223332-scraper-ergonomic-fine.jpg"},
          {"t": 1795891100.0, "file": "kc.gcode", "photo": "cancelled-should-not-match.jpg"},
          {"t": 1795700000.0, "file": "scraper-ergonomic-fine.gcode", "photo": "an-older-run.jpg"}]
who = lambda j: "Khalid" if j["job_id"] == "000039" else None  # noqa: E731

rows = w.history(jobs=JOBS, photos=PHOTOS, who=who)
assert [r["result"] for r in rows] == ["printing", "done", "cancelled", "error"], rows
done = rows[1]
assert done["photo"] == "20261128-223332-scraper-ergonomic-fine.jpg" and done["who"] == "Khalid", done   # the photo from that run, not an older one
assert done["grams"] == {"T3": round(7372.99 * 22.0 / 7377.69, 1)} and done["total_g"] == 22.0, done
assert done["duration_s"] == 3700 and done["printing_s"] == 3300 and done["start"] == 1795901476.4
stopped = rows[2]
assert stopped["photo"] is None, stopped                                # a cancelled print gets no gallery photo
assert stopped["grams"] == {"T2": round(3966.8 * 764.71 / 7933.63 * 2.26 / 764.71, 1), "T3": round(3966.8 * 7168.92 / 7933.63 * 21.38 / 7168.92, 1)}, stopped
assert rows[3]["grams"] == {} and rows[3]["total_g"] is None and rows[3]["exists"] is False   # no metadata: grams unknown
assert rows[0]["end"] is None and rows[0]["photo"] is None

# starter_lookup: a start logged within two minutes of the job's start, including a queue start
tmp = tempfile.mkdtemp()
import printer  # noqa: E402
printer.ACTIVITY = os.path.join(tmp, "activity.jsonl")
with open(printer.ACTIVITY, "w") as f:
    f.write(json.dumps({"t": 1795901476.4 - 70, "what": "started the next queued job", "detail": "scraper-ergonomic-fine.gcode", "who": "Mohamed"}) + "\n")
    f.write("not json\n")
assert w.starter_lookup()(JOBS[1]) == "Mohamed" and w.starter_lookup()(JOBS[2]) is None

# /api/history over HTTP: GET answers, POST is not served (read-only)
w._get = lambda path, timeout=15: {"jobs": JOBS} if path.startswith("/server/history/list?limit=5&") else (_ for _ in ()).throw(AssertionError(path))
w.gallery = lambda photo=None, who_for=None: PHOTOS
w.CFG.update(allow_hosts=[], verbose=False)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), w.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
got = json.load(urllib.request.urlopen(base + "/api/history?limit=5", timeout=10))
assert [r["result"] for r in got] == ["printing", "done", "cancelled", "error"] and got[1]["who"] == "Mohamed", got
try:
    urllib.request.urlopen(urllib.request.Request(base + "/api/history?limit=5", data=b"{}", method="POST",
                                                  headers={"X-Workshop": "1", "Content-Type": "application/json"}), timeout=10)
    raise AssertionError("POST /api/history must not be served")
except urllib.error.HTTPError as e:
    assert e.code in (403, 404), e.code
srv.shutdown()

# printer_history: one line per print with result, time, grams per head, who, photo link
printer_mcp.http = lambda m, path, *a, **k: (path.startswith("/api/history?limit=3") or (_ for _ in ()).throw(AssertionError(path))) and got[:3]
out = printer_mcp.t_history({"count": 3}).splitlines()
assert len(out) == 3, out
assert "printing " in out[0] and " done      1 h 02 min  scraper-ergonomic-fine.gcode  (T3 22 g)  started by Mohamed  photo: " in out[1], out
assert out[1].endswith("/gallery-photo/20261128-223332-scraper-ergonomic-fine.jpg") and "cancelled" in out[2], out
print("print history checks passed")
