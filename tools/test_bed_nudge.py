"""Workshop reminds the phones once when a finished part has sat on the bed for hours, never in the night.
python tools/test_bed_nudge.py"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

import calendar  # noqa: E402
noon = calendar.timegm((2026, 11, 30, 12, 0, 0))     # London is on GMT in November
night = calendar.timegm((2026, 11, 30, 3, 0, 0))
summer_7am = calendar.timegm((2026, 7, 1, 6, 30, 0))  # 07:30 in London (BST), 06:30 on the box's UTC clock
waiting = {"state": "part waiting", "file": "turbo-granny.gcode", "t": noon - 3 * 3600}

told = set()
assert workshop.bed_nudge({**waiting, "t": noon - 3600}, noon, told) is None            # only an hour
text = workshop.bed_nudge(waiting, noon, told)
assert text and text.startswith("turbo-granny has been on the bed for 3 h"), text
assert workshop.bed_nudge(waiting, noon + 3600, told) is None                            # once per part
assert workshop.bed_nudge({**waiting, "t": night - 5 * 3600}, night, set()) is None       # 03:00: waits for the morning
assert workshop.bed_nudge({**waiting, "state": "clear"}, noon, set()) is None
assert workshop.london_hour(summer_7am) == 7 and workshop.bed_nudge({**waiting, "t": summer_7am - 5 * 3600}, summer_7am, set()) is None
assert workshop.london_hour(summer_7am + 3600) == 8 and workshop.bed_nudge({**waiting, "t": summer_7am - 5 * 3600}, summer_7am + 3600, set())
print("ok")
