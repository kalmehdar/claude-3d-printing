"""A Bambu A1 project with whole-part colours slices on the U1 with its colours kept (29 Nov 2026, the MW017 tool box:
its model_settings matrices doubled the part offsets, the rehomed project failed with 'run found error', and the CLI
never passed the heads, so it printed in one colour).  python tools/test_a1_parts.py   (no OrcaSlicer needed)"""
import json
import os
import re
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orca  # noqa: E402

CUBE_V = [(x, y, z) for x in (-5, 5) for y in (-5, 5) for z in (-5, 5)]
CUBE_T = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]


def mesh(oid):
    v = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in CUBE_V)
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in CUBE_T)
    return f'<object id="{oid}" type="model"><mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh></object>'


NS = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'
ROOT = (f'<?xml version="1.0"?><model unit="millimeter" {NS}><resources><object id="3" type="model"><components>'
        '<component p:path="/3D/Objects/object_1.model" objectid="1" transform="1 0 0 0 1 0 0 0 1 100 100 5"/>'
        '<component p:path="/3D/Objects/object_1.model" objectid="2" transform="1 0 0 0 1 0 0 0 1 60 100 5"/>'
        '</components></object></resources><build><item objectid="3" transform="1 0 0 0 1 0 0 0 1 0 0 0"/></build></model>')
OBJS = f'<?xml version="1.0"?><model unit="millimeter" {NS}><resources>{mesh(1)}{mesh(2)}</resources></model>'
# The A1's own matrices: offsets doubled, as in the MW017 file. The parts must NOT be placed from these.
SETTINGS = ('<?xml version="1.0"?><config><object id="3"><metadata key="extruder" value="1"/>'
            '<part id="1"><metadata key="matrix" value="1 0 0 200 0 1 0 200 0 0 1 10 0 0 0 1"/><metadata key="extruder" value="1"/></part>'
            '<part id="2"><metadata key="matrix" value="1 0 0 120 0 1 0 200 0 0 1 10 0 0 0 1"/><metadata key="extruder" value="2"/></part>'
            '</object></config>')
PROJECT = {"printer_model": "Bambu Lab A1", "filament_colour": ["#FFFFFF", "#303431"]}

with tempfile.TemporaryDirectory() as t:
    src = os.path.join(t, "a1.3mf")
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("3D/3dmodel.model", ROOT)
        z.writestr("3D/Objects/object_1.model", OBJS)
        z.writestr("Metadata/model_settings.config", SETTINGS)
        z.writestr("Metadata/project_settings.config", json.dumps(PROJECT))
    assert not orca.painted(src)

    parts = orca.flatten_3mf(src, t, (135, 135), split=True)
    assert [k for _, k in parts] == [1, 2], parts   # each part keeps its own filament

    heads = ["#F2F2F0", "#1C1C1C", "#E2DEDB", "#080A0D"]
    dst, carried, kept = orca.rehome_3mf(src, t, heads, False, ["petg-white", "petg-black", "pla", "pla-snapspeed"])
    assert kept == [("#FFFFFF", 0), ("#303431", 1)], kept   # white to T0, dark grey to T1 black PETG
    out = orca.parts_project(src, t, (135, 135), heads, kept)
    with zipfile.ZipFile(out) as z:
        cfg = z.read("Metadata/model_settings.config").decode()
        model = z.read("3D/3dmodel.model").decode()
    assert re.findall(r'key="extruder" value="(\d)"', cfg)[1:] == ["1", "2"], cfg   # part 1 on head 1, part 2 on head 2
    xs = [float(x) for x in re.findall(r'<vertex x="([-\d.]+)"', model)]
    # in place: the two 10 mm cubes sit 40 mm apart (60 to 100), the pair 50 mm wide and centred, never 80 apart
    assert abs(max(xs) - min(xs) - 50) < 0.01, (min(xs), max(xs))
    assert abs((max(xs) + min(xs)) / 2) < 0.01

print("ok: an A1 project's part colours land on the right heads, placed from its meshes")
