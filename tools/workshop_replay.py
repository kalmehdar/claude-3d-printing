"""Workshop replay: run the Workshop page on any computer, with no printer, from recorded answers.

Why: changing the page used to mean testing it on the live printer. This serves the page straight from
tools/workshop/ (so an edit shows on the next reload) and answers every GET the page makes from a recording,
so you can change the look or the layout and see it with real data, safely.

    python tools/workshop_replay.py --record http://<workshop>:8090   # 1. record (GETs only, nothing is sent)
    python tools/workshop_replay.py                                    # 2. replay on http://localhost:8091

Recording opens the page and every tab in a headless browser (needs `pip install playwright`) and saves each
GET answer under tools/.workshop-replay/ (git-ignored: it holds your printer's files, names and photos).
Replay refuses every POST, so a button press can never reach a printer. Standard library only for replay.
"""
import argparse
import hashlib
import http.server
import json
import mimetypes
import os
import sys
import urllib.parse
import urllib.request

TOOLS = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(TOOLS, "workshop")
STORE = os.environ.get("WORKSHOP_REPLAY_STORE") or os.path.join(TOOLS, ".workshop-replay")
TABS = ["now", "queue", "files", "designs", "printer", "history"]
RECORDED = ("/api/", "/moonraker/", "/cam.jpg", "/parts-map.png", "/gallery-photo/", "/frames/", "/timelapse/")


def key(path):
    """The recording key: the path and query, without the page's cache-busting t= stamp."""
    u = urllib.parse.urlsplit(path)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if k not in ("t", "_")]
    return u.path + ("?" + urllib.parse.urlencode(sorted(q)) if q else "")


def fname(k):
    return hashlib.sha1(k.encode()).hexdigest()[:16]


def load_index():
    try:
        with open(os.path.join(STORE, "index.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(k, status, ctype, body, index):
    os.makedirs(STORE, exist_ok=True)
    with open(os.path.join(STORE, fname(k)), "wb") as f:
        f.write(body)
    index[k] = {"status": status, "type": ctype, "file": fname(k)}


def record(base):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("recording needs playwright: pip install playwright && playwright install chromium")
    index = load_index()
    base = base.rstrip("/")

    def keep(resp):
        req = resp.request
        path = urllib.parse.urlsplit(resp.url)
        if req.method != "GET" or path.netloc != urllib.parse.urlsplit(base).netloc or not path.path.startswith(RECORDED):
            return
        try:
            body = resp.body()
        except Exception:
            return
        save(key(path.path + ("?" + path.query if path.query else "")), resp.status,
             resp.headers.get("content-type", "application/octet-stream"), body, index)

    with sync_playwright() as p:
        b = p.chromium.launch()
        c = b.new_context(viewport={"width": 1440, "height": 1000})
        c.add_init_script("try{localStorage.setItem('workshop-user','Replay')}catch(e){}")
        pg = c.new_page()
        # read only: anything but a GET is stopped in the browser before it leaves
        pg.route("**/*", lambda r: r.abort() if r.request.method not in ("GET", "HEAD") else r.continue_())
        pg.on("response", keep)
        for t in TABS:
            pg.goto(f"{base}/#{t}")
            pg.wait_for_timeout(4000)
        b.close()
    with open(os.path.join(STORE, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, indent=1, sort_keys=True)
    print(f"recorded {len(index)} answers into {STORE}")


class Replay(http.server.BaseHTTPRequestHandler):
    index = {}
    people = None   # --people: the who-are-you names, as Workshop's own --people gives them

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        if isinstance(body, (dict, list)):
            body, ctype = json.dumps(body).encode(), "application/json"
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/", "/index.html"):
            path = "/index.html"
        name = os.path.normpath(path.lstrip("/"))
        if path.startswith("/icon-"):
            return self.send(200, open(os.path.join(TOOLS, "workshop" + path.replace("/icon", "-icon")), "rb").read(), "image/png")
        if not name.startswith("..") and os.path.isfile(os.path.join(PAGE, name)):
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self.send(200, open(os.path.join(PAGE, name), "rb").read(), ctype)
        k = key(self.path)
        if k == "/api/boot" and self.people is not None:
            return self.send(200, {"boot": "replay", "people": self.people}, "")
        hit = self.index.get(k) or next((v for kk, v in self.index.items() if kk.split("?")[0] == k.split("?")[0]), None)
        if not hit:
            return self.send(404, {"error": f"replay: nothing recorded for {k}"}, "")
        return self.send(hit["status"], open(os.path.join(STORE, hit["file"]), "rb").read(), hit["type"])

    do_HEAD = do_GET

    def refuse(self):
        self.send(409, {"error": "replay: read-only, nothing was sent to a printer"}, "")

    do_POST = do_PUT = do_DELETE = do_PATCH = refuse


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", metavar="WORKSHOP_URL", help="record a live Workshop's GET answers (nothing is sent)")
    ap.add_argument("--port", type=int, default=8091)
    ap.add_argument("--store", help="the recording folder (default tools/.workshop-replay); keep one per state, e.g. printing and idle")
    ap.add_argument("--people", help="names for the who-are-you buttons, comma separated, like Workshop's --people")
    a = ap.parse_args()
    global STORE
    if a.store:
        STORE = os.path.abspath(a.store)
    if a.record:
        return record(a.record)
    Replay.index = load_index()
    if a.people is not None:
        Replay.people = [n.strip() for n in a.people.split(",") if n.strip()]
    if not Replay.index:
        print("nothing recorded yet: run with --record http://<workshop>:8090 first (the page still loads, empty)")
    print(f"Workshop replay on http://localhost:{a.port} (read-only, {len(Replay.index)} recorded answers)")
    http.server.ThreadingHTTPServer(("127.0.0.1", a.port), Replay).serve_forever()


if __name__ == "__main__":
    main()
