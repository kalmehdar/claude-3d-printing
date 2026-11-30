"""Printer warnings carry what to do, including ones saved before their advice existed.  python tools/test_warning_advice.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

assert "not sitting square" in workshop.advice_for("PEI coated plate not positioned correctly")
assert "wash it" in workshop.advice_for("detected dirty bed")
assert workshop.advice_for("something new") == ""
workshop._scanned[0] = 9e12   # no console read in a test
workshop._alerts[:] = [{"t": 1, "text": "detected dirty bed", "advice": ""}, {"t": 2, "text": "x", "advice": "kept"}]
got = workshop.alerts()
assert got[0]["advice"] == "kept" and "wash it" in got[1]["advice"] and workshop._alerts[0]["advice"] == "", got
print("ok")
