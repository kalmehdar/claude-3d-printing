"""The family shelf (--shelf): read safely, bad rows dropped, only a G-code file name kept."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop  # noqa: E402

workshop.CFG["shelf"] = None
assert workshop.shelf() == []   # no --shelf: no shelf
d = tempfile.mkdtemp()
f = os.path.join(d, "shelf.json")
workshop.CFG["shelf"] = f
assert workshop.shelf() == []   # missing file: no shelf, no error
open(f, "w").write("{not json")
assert workshop.shelf() == []
json.dump([{"title": "Watch stand", "file": "watch-stand.gcode", "note": "red PETG"},
           {"title": "  ", "file": "x.gcode"},                        # no title: dropped
           "junk",                                                    # not an object: dropped
           {"title": "Escape", "file": "../../etc/passwd.gcode"},     # only the file's own name is kept
           {"title": "Not G-code", "file": "model.stl"},              # not a G-code file: ask only
           {"title": "Name keychain", "note": "tell us the name", "design": "name-keychain"}], open(f, "w"))
got = workshop.shelf()
assert got == [{"title": "Watch stand", "file": "watch-stand.gcode", "note": "red PETG", "design": ""},
               {"title": "Escape", "file": "passwd.gcode", "note": "", "design": ""},
               {"title": "Not G-code", "file": "", "note": "", "design": ""},
               {"title": "Name keychain", "file": "", "note": "tell us the name", "design": "name-keychain"}], got
json.dump([{"title": "t%d" % i} for i in range(40)], open(f, "w"))
assert len(workshop.shelf()) == 24
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "workshop.py"), encoding="utf-8").read()
assert 'if p == "/api/shelf":\n            return self.send(200, {"items": shelf()})' in src
print("ok")
