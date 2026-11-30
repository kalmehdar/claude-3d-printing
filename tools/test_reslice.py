"""An old job's model, kept from the page's upload, is found from the G-code name so it can be sliced again for what is
loaded.  python tools/test_reslice.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

d = tempfile.mkdtemp()
for n in ("ikea-pins.stl", "doll-stand.3mf", "doll-stand.stl", "tag-fine.stl"):
    open(os.path.join(d, n), "wb").close()
P = ["standard", "fine", "fine-text", "quality"]
assert workshop.reslice_source("ikea-pins-standard.gcode", P, d) == (os.path.join(d, "ikea-pins.stl"), "ikea-pins", "standard")
os.utime(os.path.join(d, "doll-stand.stl"), (1e9, 1e9))
assert workshop.reslice_source("doll-stand-quality.gcode", P, d)[0].endswith("doll-stand.3mf")       # the newer of the two
assert workshop.reslice_source("tag-fine-text.gcode", P, d) is None                                   # model "tag" is not kept
assert workshop.reslice_source("tag-fine-fine.gcode", P, d) == (os.path.join(d, "tag-fine.stl"), "tag-fine", "fine")
assert workshop.reslice_source("u1-level-tool.gcode", P, d) is None and workshop.reslice_source("-standard.gcode", P, d) is None
assert workshop.reslice_source("../../etc/ikea-pins-standard.gcode", P, d)[1] == "ikea-pins"           # only the name counts
workshop.UPLOADS = d   # never the real uploads folder: a real model there would slice and go to the printer
workshop._get = lambda path, **k: {"status": {"print_stats": {"state": "printing", "filename": "busy-standard.gcode"}}} \
    if path.startswith("/printer/objects") else {"queued_jobs": [{"filename": "ikea-pins-standard.gcode"}]}
code, res = workshop.reslice({"file": "nothing-standard.gcode"})
assert code == 404 and "not on the Workshop computer" in res["error"], res
assert workshop.reslice({"file": "ikea-pins-standard.gcode"})[0] == 409          # queued
assert workshop.reslice({"file": "busy-standard.gcode"})[0] == 409               # printing
assert workshop.reslice({"file": "sub/ikea-pins-standard.gcode"})[0] == 400      # in a folder
os.utime(os.path.join(d, "doll-stand.stl"), (2e9, 2e9))                         # the STL was sent after the 3MF
assert workshop.reslice_source("doll-stand-quality.gcode", P, d)[0].endswith("doll-stand.stl")
print("ok")
