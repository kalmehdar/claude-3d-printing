"""The Dry filament button: Workshop writes a drying run that only heats the bed (no move, no extrusion), named so
History and the T0 dried buttons know it, and its start needs no head loaded.  python tools/test_dry_run.py"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import printer  # noqa: E402
import workshop  # noqa: E402

name, text = workshop.dry_gcode("petg", 6)
assert name == "dry-petg-65c-6h.gcode", name
assert workshop.dry_gcode("PLA", 4)[0] == "dry-pla-55c-4h.gcode"
assert workshop.is_drying(name) and workshop.is_drying(workshop.dry_gcode("pla", 1)[0])
body = text[text.index("EXECUTABLE_BLOCK_START") + 22:text.index("EXECUTABLE_BLOCK_END")]
cmds = [c for c in (re.sub(";.*", "", x).strip() for x in body.splitlines()) if c]
assert not [c for c in cmds if re.match(r"G[0-3]\b|G28|T[0-3]$|M10[49]|M8[23]|BED_MESH|PROBE", c)], "a drying run must never move, extrude or heat a nozzle"
assert cmds[3:5] == ["M140 S65", "M190 S65"] and "M140 S0" in cmds[-4:], cmds[:6] + cmds[-4:]
assert sum(c == "G4 P30000" for c in cmds) == 6 * 60 * 2   # six hours of 30 s waits
assert "; estimated printing time (normal mode) = 6h 0m 0s" in text and "; total layer number: 360" in text
for bad in (("ABS", 4), ("PLA", 0), ("PLA", 13), ("PLA", "x"), (None, 4)):
    try:
        workshop.dry_gcode(*bad)
        raise SystemExit(f"a bad drying run was made: {bad}")
    except ValueError:
        pass

# the start's head check: a file with no moves needs no head loaded; a normal file still does
printer.call = lambda path, raw=False, timeout=0: (text if "dry-" in path else "G28\nT1\nG1 X10 E1\n").encode()
printer.channel_state = lambda i: "unloaded"
assert printer.heads_not_loaded(name) == [], printer.heads_not_loaded(name)
assert printer.heads_not_loaded("part.gcode") == ["T1 not loaded into the head (unloaded)"]
print("ok")
