"""printer_maintenance lists the jobs and marks one done through Workshop's API.  python tools/test_mcp_maintenance.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import printer_mcp  # noqa: E402

ROWS = [{"task": "plate", "what": "Wash the PEI plate", "unit": "prints", "every": 10, "since": 44, "due": True, "who": "", "t": 0},
        {"task": "shafts", "what": "Grease the shafts", "unit": "days", "every": 30, "since": 3, "due": False, "who": "Khalid", "t": 0}]
calls = []
printer_mcp.http = lambda method, path, body=None, **kw: calls.append((method, path, body)) or ROWS

out = printer_mcp.t_maintenance({})
assert calls == [("GET", "/api/maintenance", None)], calls
assert "plate: Wash the PEI plate (44 of 10 prints) DUE" in out and "shafts: Grease the shafts (3 of 30 days, last by Khalid)" in out, out
out = printer_mcp.t_maintenance({"done": "plate"})
assert calls[-1] == ("POST", "/api/maintenance", {"task": "plate"}) and out.startswith("Marked plate done."), (calls, out)
assert any(t[0] == "printer_maintenance" for t in printer_mcp.TOOLS)
print("ok")
