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
# colour: a swap between two heads of the same material (7 Dec: white and black PETG on T2 and T3)
assert w.colour_word("E2DEDBFF") == "white" and w.colour_word("080A0DFF") == "black" and w.colour_word("C8102EFF") == "red"
assert w.colour_word("F4C032FF") == "yellow" and w.colour_word("808080") == "grey" and w.colour_word("") == ""
assert w.spool_mismatch("SUNLU PETG black", "PETG", "F2F2F2FF") == "black" and w.spool_mismatch("SUNLU PETG white", "PETG", "F2F2F2FF") == ""
assert w.spool_mismatch("SUNLU PETG white", "PLA", "080A0DFF") == "PETG", "the material is said first"
assert w.spool_mismatch("PETG grey", "PETG", "1C1C1CFF") == "" and w.spool_mismatch("PLA orange", "PLA", "C8102EFF") == "", "a shade apart"
assert w.spool_mismatch("Generic PETG", "PETG", "080A0DFF") == "" and w.spool_mismatch("PETG black", "PETG") == "", "nothing to compare"
c = w.spool_notes({"T3": {"spool": "SUNLU PETG black", "start_g": 618, "used_g": 180}}, ["PETG"] * 4, now=now,
                  colours=["", "", "", "F2F2F2FF"])
assert "WRONG RECORD? it says black, the printer reports white" in c[0], c
n = w.spool_notes({"T0": {"spool": "SUNLU PETG white", "start_g": 1000, "used_g": 300, "since": now - 9 * DAY},
                   "T1": {"spool": "PETG black", "start_g": 1000, "used_g": 0, "since": now - 9 * DAY},
                   "T3": {"spool": "PLA", "start_g": 500, "used_g": 0, "since": now - DAY}}, ["PLA", "PETG", "PLA", "PLA"], now=now)
assert "WRONG RECORD? it says PETG, the printer reports PLA" in n[0] and "about 700 g left" in n[0], n
assert "open 9 days, limit 7" in n[1] and "(" not in n[2], n
print("dryness checks passed")
