"""Workshop reminds the phones once when a finished part has sat on the bed for hours, never in the night.
python tools/test_bed_nudge.py"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

noon = time.mktime((2026, 11, 30, 12, 0, 0, 0, 0, -1))
night = time.mktime((2026, 11, 30, 3, 0, 0, 0, 0, -1))
waiting = {"state": "part waiting", "file": "turbo-granny.gcode", "t": noon - 3 * 3600}

told = set()
assert workshop.bed_nudge({**waiting, "t": noon - 3600}, noon, told) is None            # only an hour
text = workshop.bed_nudge(waiting, noon, told)
assert text and text.startswith("turbo-granny has been on the bed for 3 h"), text
assert workshop.bed_nudge(waiting, noon + 3600, told) is None                            # once per part
assert workshop.bed_nudge({**waiting, "t": night - 5 * 3600}, night, set()) is None       # 03:00: waits for the morning
assert workshop.bed_nudge({**waiting, "state": "clear"}, noon, set()) is None
print("ok")
