"""Damp filament: a head's spool open longer than its material's limit since New spool or Dried is flagged before a print
(29 Nov: PETG strung from a spool open for days with no dryer). python tools/test_dryness.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402

DAY = 86400
now = 100 * DAY
meta = {"filament_type": "PETG;PLA;PETG", "filament_weight": [20.0, 5.0, 0.0]}
data = {"T0": {"spool": "SUNLU PETG white", "start_g": 1000, "since": now - 9 * DAY},
        "T1": {"spool": "PLA black", "start_g": 500, "since": now - 9 * DAY},
        "T2": {"spool": "PETG black", "start_g": 1000, "since": now - 30 * DAY}}

assert w.dry_days("PETG") == 7 and w.dry_days("PLA") == 30 and w.dry_days("PA12-CF") == 1 and w.dry_days("") == 14
out = w.damp_heads(meta, data, now=now)
assert len(out) == 1 and out[0].startswith("T0 PETG open 9 days without drying (limit 7)"), out   # T1 PLA is fine, T2 unused
data["T0"]["dried"] = now - 2 * DAY
assert w.damp_heads(meta, data, now=now) == [], "dried two days ago: fine"
data["T0"]["dried"] = now - 8 * DAY
assert "since it was dried" in w.damp_heads(meta, data, now=now)[0]
assert w.damp_heads({"filament_type": "PETG", "filament_weight": [20.0]}, {}, now=now) == [], "no spool recorded: not judged"
assert w.spool_mismatch("SUNLU PETG white", "PLA") == "PETG" and w.spool_mismatch("PETG", "PETG") == ""
assert w.spool_mismatch("Generic PLA", "NONE") == "" and w.spool_mismatch("Nylon white", "PA") == "" and w.spool_mismatch("PA12", "NYLON") == ""
assert w.spool_mismatch("Generic", "PLA") == "" and w.spool_mismatch("PLA+ white", "PLA") == "" and w.spool_mismatch("PA12", "PA12-CF") == ""
n = w.spool_notes({"T0": {"spool": "SUNLU PETG white", "start_g": 1000, "used_g": 300, "since": now - 9 * DAY},
                   "T1": {"spool": "PETG black", "start_g": 1000, "used_g": 0, "since": now - 9 * DAY},
                   "T3": {"spool": "PLA", "start_g": 500, "used_g": 0, "since": now - DAY}}, ["PLA", "PETG", "PLA", "PLA"], now=now)
assert "WRONG RECORD? it says PETG, the printer reports PLA" in n[0] and "about 700 g left" in n[0], n
assert "open 9 days, limit 7" in n[1] and "(" not in n[2], n
print("dryness checks passed")
