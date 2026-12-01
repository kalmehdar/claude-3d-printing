"""The History tab shows the Sunday recap's lines for the last 7 days, read-only (Khalid, 1 Dec).  python tools/test_week_card.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop  # noqa: E402

src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "workshop.py"), encoding="utf-8").read()
assert 'p == "/api/week" and self.command == "GET"' in src and '{"lines": week_lines(history(200), time.time())}' in src
page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "workshop.html"), encoding="utf-8").read()
assert 'id="weekCard" hidden' in page and 'api("/api/week")' in page and "loadWeek(); loadCosts();" in page
assert "An empty week sends no recap." in page   # matches weekly_recap: no lines, no push
assert workshop.week_lines([], 1_800_000_000) == []
print("ok")
