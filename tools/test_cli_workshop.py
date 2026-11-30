"""printer.py sends its changes through Workshop when WORKSHOP is set: logged under the Workshop user, refusals stop it,
and only an unreachable Workshop falls back to the printer.  python tools/test_cli_workshop.py"""
import http.server
import json
import os
import socket
import sys
import threading

sys.path.insert(0, os.path.dirname(__file__))
import printer  # noqa: E402

SEEN = []
BED = ["clear"]


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def handle_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        SEEN.append((self.server.name, self.command, self.path, self.headers.get("X-Workshop"), self.headers.get("X-Workshop-User")))
        code, body = (409, {"error": "the last print is still on the bed"}) if "refuse" in self.path else \
            (400, {"error": {"code": 400, "message": "File not found"}}) if "missing" in self.path else \
            (200, {"state": BED[0]}) if self.path == "/api/bed" and self.command == "GET" else \
            (200, {"result": "ok", "warning": "still in the queue"}) if "job_queue/start" in self.path else (200, {"result": "ok"})
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_DELETE = handle_any


def serve(name):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    s.name = name
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{s.server_address[1]}"


printer.BASE, ws = serve("printer"), serve("workshop")
os.environ["WORKSHOP_USER"] = "Khalid"

printer.WORKSHOP = ws
assert printer.act("/server/job_queue/job?filenames=a.gcode") == "ok"
assert SEEN[-1] == ("workshop", "POST", "/moonraker/server/job_queue/job?filenames=a.gcode", "1", "Khalid"), SEEN[-1]

try:
    printer.act("/printer/print/start?filename=refuse.gcode")
    raise AssertionError("a refusal must stop the command")
except SystemExit as e:
    assert "refused by Workshop: the last print is still on the bed" in str(e), e
assert not any(s[0] == "printer" for s in SEEN), "a refused change must never go round Workshop to the printer"

with socket.socket() as sk:   # a port nobody listens on: Workshop is down
    sk.bind(("127.0.0.1", 0))
    dead = f"http://127.0.0.1:{sk.getsockname()[1]}"
printer.WORKSHOP = dead
assert printer.act("/printer/print/pause") == "ok"
assert SEEN[-1][:3] == ("printer", "POST", "/printer/print/pause") and printer.WORKSHOP is None, SEEN[-1]

printer.WORKSHOP = ws
assert printer.workshop_api("/api/bed") == {"result": "ok"} and SEEN[-1][:3] == ("workshop", "POST", "/api/bed")

try:   # Moonraker's own error passed through the proxy reads as words, not a dict
    printer.act("/printer/print/start?filename=missing.gcode")
except SystemExit as e:
    assert str(e) == "refused by Workshop: File not found", e

n = len(SEEN)
printer.bed_clear_on_workshop()                      # Workshop already thinks the bed is clear: only a look
assert [s[1] for s in SEEN[n:]] == ["GET"], SEEN[n:]
BED[0] = "part waiting"
printer.bed_clear_on_workshop()
assert [s[1:3] for s in SEEN[-2:]] == [("GET", "/api/bed"), ("POST", "/api/bed")], SEEN[-2:]

import io, contextlib  # noqa: E401,E402
err = io.StringIO()
with contextlib.redirect_stderr(err):
    printer.act("/server/job_queue/start")
assert "Workshop: still in the queue" in err.getvalue()

printer.WORKSHOP = dead                              # start and resume never go round Workshop
try:
    printer.workshop_api("/api/bed")
    raise AssertionError("must stop")
except SystemExit as e:
    assert "never goes round Workshop" in str(e), e
print("ok")
