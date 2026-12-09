"""A finished print that answers a request: the asker gets the photo and Claude's look, the request is done."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import printer  # noqa: E402
import workshop as w  # noqa: E402

d = tempfile.mkdtemp()
w.REQUESTS = os.path.join(d, "requests.json")
w.request_push = lambda *a: None
pushed = []
printer.push = lambda title, text="", level="info", click=None, attach=None: pushed.append((title, text, level, attach))
w.gallery = lambda *a, **k: [{"file": "keychain-sara.gcode", "photo": "20261209-keychain.jpg"}]
w.CFG["url"] = "http://192.168.1.225:8090/"

r1 = w.requests_({"what": "Name keychain", "qty": 1, "note": "From the family shelf (keychain-sara.gcode)"}, who="Sara")[0]
r2 = w.requests_({"what": "Bathroom hook", "qty": 1}, who="Mum")[0]
# nothing taken yet: no match, no alert
assert w.ready_to_collect("keychain-sara.gcode", {"quality": "good", "flaws": [], "reason": "Clean."}) is None and not pushed
w.requests_({"id": r1["id"], "state": "taken"}, who="Khalid")
w.requests_({"id": r2["id"], "state": "taken"}, who="Khalid")
# two taken, one names the file: that one
got = w.ready_to_collect("keychain-sara.gcode", {"quality": "good", "flaws": [], "reason": "Clean letters."})
assert got and got["id"] == r1["id"], got
assert pushed[-1] == ("Ready to collect: Name keychain", "For Sara. Claude's look: good. Clean letters.", "good",
                      "http://192.168.1.225:8090/gallery-photo/20261209-keychain.jpg"), pushed
assert next(r for r in w.requests_() if r["id"] == r1["id"])["state"] == "done"
# a failed or unclear print never says ready
assert w.ready_to_collect("hook.gcode", {"quality": "failed", "flaws": ["incomplete"]}) is None
assert w.ready_to_collect("hook.gcode", {"quality": "unclear", "flaws": []}) is None
# one taken left and the file names nothing: it is the one
n = len(pushed)
got = w.ready_to_collect("hook-v2.gcode", {"quality": "flaws", "flaws": ["stringing"], "reason": "A few strings."})
assert got and got["id"] == r2["id"] and pushed[-1][1].startswith("For Mum. Claude's look: flaws (stringing)") and pushed[-1][3] is None
# two taken, neither names the file: no guess
w.requests_({"id": w.requests_({"what": "A", "qty": 1}, who="X")[0]["id"], "state": "taken"}, who="K")
w.requests_({"id": w.requests_({"what": "B", "qty": 1}, who="Y")[0]["id"], "state": "taken"}, who="K")
assert w.ready_to_collect("other.gcode", {"quality": "good", "flaws": [], "reason": ""}) is None
print("ok")
