"""A print started at the printer's screen or in Fluidd can be given a name afterwards; History, the months and the
Sunday recap then use it, and a start Workshop logged always wins.  python tools/test_print_who.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import printer  # noqa: E402
import workshop  # noqa: E402

d = tempfile.mkdtemp()
workshop.WHO = os.path.join(d, "print-who.json")
printer.ACTIVITY = os.path.join(d, "activity.jsonl")
with open(printer.ACTIVITY, "w", encoding="utf-8") as f:
    f.write(json.dumps({"t": 6000, "who": "Mohamed", "what": "started", "detail": "logged.gcode"}) + "\n")

assert workshop.print_who() == {}
workshop.print_who("00B1", "Mohamad", by="Khalid", now=5)
workshop.print_who("00B1", "  Mohamed<script> ", by="Khalid")          # a mis-tap is changed, not doubled; markup is stripped
workshop.print_who("00B2", "Khalid", by="Khalid")
got = workshop.print_who()
assert got["00B1"]["who"] == "Mohamedscript" and got["00B1"]["by"] == "Khalid" and len(got) == 2, got
for bad in ("", "   ", "<>"):
    try:
        workshop.print_who("00B3", bad)
        raise SystemExit(f"an empty name was saved: {bad!r}")
    except ValueError:
        pass
assert "00B3" not in workshop.print_who()

jobs = [{"job_id": "00B2", "filename": "screen.gcode", "status": "completed", "start_time": 100, "end_time": 200},
        {"job_id": "00B4", "filename": "fluidd.gcode", "status": "completed", "start_time": 100, "end_time": 200},
        {"job_id": "00B5", "filename": "logged.gcode", "status": "completed", "start_time": 6030, "end_time": 7000}]
workshop.print_who("00B5", "Khalid")                                       # a logged start wins over a name added later
rows = workshop.history(jobs=jobs, photos=[], whys={})
by = {r["id"]: (r["who"], r["who_added"]) for r in rows}
assert by == {"00B2": ("Khalid", True), "00B4": (None, False), "00B5": ("Mohamed", False)}, by

who = workshop.starter_lookup()
assert who.logged(jobs[2]) and not who.logged(jobs[0])
import insights  # noqa: E402
found = {(j["filename"], int(j["start_time"] // 60)): w for j in jobs if (w := who(j))}
c = insights.costs([{**j, "filament_used": 1000, "metadata": {"filament_type": "PLA"}} for j in jobs], {"PLA": 20}, found)
assert {k: v["prints"] for k, v in c["people"].items()} == {"Khalid": 1, "Not via Workshop": 1, "Mohamed": 1}, c["people"]
print("ok")
