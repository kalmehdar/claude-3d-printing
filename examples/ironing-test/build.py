"""Ironing test plate: four numbered 40 mm tiles, each with its own ironing settings as per-object settings in one 3MF.
python examples/ironing-test/build.py <out.3mf> <stl dir with tile1..4.stl> [extruder]  (export from tile.scad, n=1..4)"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "seam-test"))
import build as plate  # noqa: E402  the seam test's per-object 3MF writer

# 11 Dec: the olive Yusuf (eSUN PLA+, 0.12 mm layers) streaked with the profile's untested ironing (10%, 0.15 mm).
# Orca scales ironing plastic with the layer height, so 0.12 mm layers need more flow than the 22 Nov PETG test's 25%.
ROUND1 = {
    1: {"ironing_type": "top", "ironing_flow": "10%", "ironing_spacing": "0.15", "ironing_speed": "30"},  # the Yusuf as printed
    2: {"ironing_type": "top", "ironing_flow": "20%", "ironing_spacing": "0.1", "ironing_speed": "30"},
    3: {"ironing_type": "top", "ironing_flow": "30%", "ironing_spacing": "0.1", "ironing_speed": "30"},
    4: {"ironing_type": "top", "ironing_flow": "40%", "ironing_spacing": "0.1", "ironing_speed": "30"},
}
# Round 1 (11 Dec): Khalid, "4 looked best but it can be improved a little more". Round 2: flow 40/50% x spacing 0.1/0.08.
IRON = {"ironing_type": "top", "ironing_speed": "30"}
ROUND2 = {
    1: {**IRON, "ironing_flow": "40%", "ironing_spacing": "0.1"},    # round 1's 4 again, as the reference
    2: {**IRON, "ironing_flow": "50%", "ironing_spacing": "0.1"},
    3: {**IRON, "ironing_flow": "40%", "ironing_spacing": "0.08"},
    4: {**IRON, "ironing_flow": "50%", "ironing_spacing": "0.08"},
}

if __name__ == "__main__":
    plate.VARIANTS = ROUND2
    spots = {1: (95, 175), 2: (175, 175), 3: (95, 95), 4: (175, 95)}   # 2 x 2, tiles centred on their spot
    plate.build(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1, name="tile", spots=spots)
