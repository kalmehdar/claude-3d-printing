"""printer_spools lists Workshop's own spool count and sets a weighed or new spool.  python tools/test_mcp_spools.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import printer_mcp  # noqa: E402

calls = []


def fake(method, path, body=None, **kw):
    calls.append((method, path, body))
    if path == "/api/spoolman":
        raise RuntimeError("Spoolman is not set up")
    if method == "POST":
        return {"spool": body.get("spool") or "Snapmaker PLA", "start_g": 1000 if "grams" in body else 700, "used_g": 200}
    return {"low_g": 200, "heads": {"T0": {"spool": "SUNLU PETG white", "start_g": 1000, "used_g": 504},
                                    "T1": {"spool": "PLA black", "start_g": 1000, "used_g": 850}}}


printer_mcp.http = fake
out = printer_mcp.t_spools({})
assert out == "T0 SUNLU PETG white: about 496 g left\nT1 PLA black: about 150 g left - LOW", out
assert printer_mcp.t_spools({"head": "t0", "left": 500}) == "T0 Snapmaker PLA: set to 500 g left."
assert calls[-1] == ("POST", "/api/spools", {"head": "T0", "left": 500})
assert printer_mcp.t_spools({"head": "T1", "spool": "Snapmaker PLA black", "grams": 1000}).startswith("T1: new spool Snapmaker PLA black, counting from 1000 g")
for half in ({"head": "T1", "spool": "PLA red"}, {"left": 500}, {"head": "T1", "grams": 0}):
    try:
        printer_mcp.t_spools(half)
        raise AssertionError(half)
    except RuntimeError as e:
        assert "to set a spool" in str(e)
print("ok")
