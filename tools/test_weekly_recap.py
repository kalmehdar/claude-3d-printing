"""The Sunday recap: the week's prints by result, hours, grams, who, what went wrong; once a week, from 19:00 London.
python tools/test_weekly_recap.py"""
import datetime
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import printer  # noqa: E402
import workshop  # noqa: E402

now = datetime.datetime(2026, 12, 6, 19, 30, tzinfo=datetime.timezone.utc).timestamp()   # Sunday, GMT = London in winter
rows = [{"start": now - 3600, "result": "done", "printing_s": 7200, "total_g": 40, "who": "Khalid"},
        {"start": now - 86400, "result": "cancelled", "printing_s": 1800, "total_g": 5, "who": "Mohamed", "why": "came off the bed"},
        {"start": now - 2 * 86400, "result": "error", "printing_s": 0, "total_g": None, "who": "Khalid", "why": "came off the bed"},
        {"start": now - 60, "result": "printing", "printing_s": 60, "who": "Khalid"},             # still going: not in the recap
        {"start": now - 8 * 86400, "result": "done", "printing_s": 9999, "who": "Khalid"}]          # last week
lines = workshop.week_lines(rows, now)
assert lines[0] == "3 prints: 1 finished, 1 cancelled, 1 failed.", lines
assert lines[1] == "2.5 h printing, about 45 g of filament.", lines
assert lines[2] == "Started by Khalid 2 · Mohamed 1", lines
assert workshop.week_lines([dict(rows[0], who="")], now)[2] == "Started by someone outside Workshop 1"
assert lines[3] == "What went wrong: came off the bed (2).", lines
assert workshop.week_lines(rows[3:], now) == []

workshop.WEEKLY = os.path.join(tempfile.mkdtemp(), "weekly.txt")
pushes = []
printer.push = lambda *a, **k: pushes.append(a)
workshop.record = lambda *a, **k: None
workshop.history = lambda n=30: rows
assert workshop.weekly_recap(now - 3600) is None and not pushes            # 18:30: not yet
assert workshop.weekly_recap(now - 86400) is None and not pushes           # Saturday
assert workshop.weekly_recap(now) == lines and len(pushes) == 1
assert workshop.weekly_recap(now + 600) is None and len(pushes) == 1       # once a week, even after a restart
workshop.history = lambda n=30: []
os.remove(workshop.WEEKLY)
assert workshop.weekly_recap(now) is None and len(pushes) == 1             # a quiet week sends nothing
print("ok")

# the family's lines (8 Dec 2026): made for whom, asked and waiting, roughly what the filament cost
reqs = [{"what": "Name keychain", "who": "Sara", "state": "done", "t": now - 3600, "t_state": now - 600},
        {"what": "Bathroom hook", "who": "Mum", "state": "open", "t": now - 7200},
        {"what": "Old ask", "who": "Ali", "state": "done", "t": now - 30 * 86400, "t_state": now - 20 * 86400}]
fam = workshop.family_lines(reqs, [{"total_g": 200}, {"total_g": 300}], now, prices={"PLA": 20.0, "PETG": 30.0})
assert fam == ["Made for the family: Name keychain for Sara.", "2 asked for this week, 1 still waiting.",
               "Filament this week cost about £12.50."], fam
assert workshop.family_lines([], [], now, prices={}) == []
assert workshop.week_lines(rows, now, reqs=[])[:len(lines)] == lines   # no requests: the same recap as before
