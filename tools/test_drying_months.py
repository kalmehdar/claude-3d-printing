"""Drying runs in the months and the Sunday recap: not prints, but their hours per material show (Khalid, 1 Dec).
A run stopped inside 10 minutes was a false start and is left out. python tools/test_drying_months.py"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import insights  # noqa: E402
import workshop  # noqa: E402

assert workshop.dry_material("dry-petg-65c-6h.gcode") == "PETG"
assert workshop.dry_material("dry-pla-55c-4h-workshop.gcode") == "PLA"
assert workshop.dry_material("drying_abs.gcode") == "ABS"
assert workshop.dry_material("bed-warm.gcode") == "filament"

nov = datetime.datetime(2026, 11, 30, 14, 0).timestamp()
dec = datetime.datetime(2026, 12, 2, 9, 0).timestamp()
jobs = [{"filename": "dry-petg-65c-6h.gcode", "status": "completed", "start_time": nov, "total_duration": 21631, "filament_used": 0},
        {"filename": "dry-petg-65c-6h.gcode", "status": "cancelled", "start_time": nov - 400, "total_duration": 128, "filament_used": 0},  # false start
        {"filename": "part.gcode", "status": "completed", "start_time": nov, "total_duration": 3600, "filament_used": 1000,
         "metadata": {"filament_type": "PLA"}},
        {"filename": "dry-pla-55c-4h.gcode", "status": "cancelled", "start_time": dec, "total_duration": 5400, "filament_used": 0},
        {"filename": "dry-pla-55c-2h.gcode", "status": "in_progress", "start_time": dec, "total_duration": 9000, "filament_used": 0}]
drying = lambda j: workshop.dry_material(j["filename"]) if workshop.is_drying(j["filename"], j.get("metadata")) else None
c = insights.costs(jobs, {"PLA": 20}, {}, drying=drying)
assert c["dried"] == {"2026-11": {"PETG": {"runs": 1, "hours": 6.0}}, "2026-12": {"PLA": {"runs": 1, "hours": 1.5}}}, c["dried"]
assert c["months"]["2026-11"]["prints"] == 1 and c["months"]["2026-12"]["prints"] == 0, c["months"]   # only-drying month still listed
assert [r["file"] for r in c["prints"]] == ["part.gcode"] and list(c["people"]) == ["Not via Workshop"] and c["people"]["Not via Workshop"]["prints"] == 1, c
assert "dried" in insights.costs(jobs, {}) and insights.costs(jobs, {})["dried"] == {}   # no predicate: as before

now = datetime.datetime(2026, 12, 6, 19, 30, tzinfo=datetime.timezone.utc).timestamp()
rows = [{"start": now - 3600, "result": "done", "printing_s": 7200, "total_g": 40, "who": "Khalid"},
        {"start": now - 86400, "result": "done", "file": "dry-petg-65c-6h.gcode", "duration_s": 21600, "drying": True},
        {"start": now - 2 * 86400, "result": "cancelled", "file": "dry-pla-55c-4h.gcode", "duration_s": 5400, "drying": True},
        {"start": now - 2 * 86400, "result": "cancelled", "file": "dry-pla-55c-4h.gcode", "duration_s": 100, "drying": True},   # false start
        {"start": now - 60, "result": "printing", "file": "dry-pla-55c-2h.gcode", "duration_s": 3000, "drying": True},        # still going
        {"start": now - 8 * 86400, "result": "done", "file": "dry-pla-55c-8h.gcode", "duration_s": 28800, "drying": True}]   # last week
lines = workshop.week_lines(rows, now)
assert lines[0] == "1 print: 1 finished." and lines[-1] == "Dried PETG 6 h, PLA 1.5 h.", lines
assert workshop.week_lines(rows[1:], now) == ["Dried PETG 6 h, PLA 1.5 h."]   # a week of only drying still gets a recap
assert workshop.week_lines(rows[3:], now) == []

page = "".join(open(_f, encoding="utf-8").read() for _f in sorted(__import__("glob").glob(os.path.join(os.path.dirname(__file__), "workshop", "*.*"))))
assert "c.dried" in page and "dried ${m}" in page
assert 'rec.drying ? "Dried for" : "Took"' in page and "rec.drying ? rec.duration_s : rec.printing_s" in page   # not "Took 0 min"
assert '.test(sp.spool || "")' in page   # dried buttons also match Workshop's spool name, not only the head's loaded type
assert 'r.drying ? ["dried " + hm(j.total_duration)]' in page and 'hm(r.drying ? j.total_duration : j.print_duration)' in page   # History rows: not "0 min, 0.0 m"
assert '["Filament", r.drying ? ""' in page
print("ok")
