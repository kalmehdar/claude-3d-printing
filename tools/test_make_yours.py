"""Make it yours: a person's values are checked, passed to OpenSCAD as plain -D values (no shell), then sliced."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
bench = json.load(open(os.path.join(HERE, "..", "examples", "bench.json"), encoding="utf-8"))
d = next(m for m in bench["models"] if m["id"] == "name-keychain")
assert d["scad"] and len(d["scad_parts"]) == len(d["parts"]) == 2


def ok(given):
    return w.yours_values(d, given)


def bad(given):
    try:
        w.yours_values(d, given)
    except ValueError:
        return True
    raise AssertionError(f"accepted {given!r}")


assert ok({"name": "Sara"})["name"] == "Sara"
assert ok({"name": "خالد", "font": "Amiri:style=Bold"})["name"] == "خالد"   # Arabic letters
assert ok({"name": "  Jo-Ann   O'Neil "})["name"] == "Jo-Ann O'Neil"   # spaces tidied
assert ok({})["name"] == d["params"][0]["default"]
assert ok({"name": "a" + chr(10) + "b"})["name"] == "a b"   # a line break is tidied into a space, never passed on
for g in ({"name": 'a"; x'}, {"name": "x\\y"}, {"name": "a$b"}, {"name": "x" * 40}, {"name": ""}, {"name": "-x"},
          {"name": "Sara."}, {"name": "Sara", "font": "Comic Sans"}, {"name": "Sara", "colour": "red"}, ["Sara"],
          {"name": "<b>"}):
    assert bad(g), g

# the render: a list of arguments (never a shell), one run per part, then slice_parts with this person's parts
calls, sliced = [], []


class Run:
    returncode, stderr = 0, ""


def fake_run(args, **kw):
    assert isinstance(args, list) and not kw.get("shell"), args
    calls.append(args)
    open(args[args.index("-o") + 1], "w").write("solid x\n" + "x" * 200)
    return Run()


w.subprocess.run = fake_run
w.shutil.which = lambda n: "/usr/bin/openscad"
w.loaded_heads = lambda: []
w.slice_parts = lambda dd, parts, req: (sliced.append((dd, parts)) or (200, {"file": dd["id"] + ".gcode"}))
code, res = w.make_yours(d, os.path.join(HERE, "..", "examples"), {"params": {"name": "Sara"}})
assert code == 200 and res["made_for"]["name"] == "Sara", (code, res)
assert len(calls) == 2 and ['-D', 'name="Sara"'] == calls[0][calls[0].index('-D', 4):calls[0].index('-D', 4) + 2] or 'name="Sara"' in calls[0]
assert sliced[0][0]["id"] == "name-keychain-Sara" and [p[0] for p in sliced[0][1]] == [e[0] for e in d["parts"]]
calls.clear(); sliced.clear()
code, res = w.make_yours(d, os.path.join(HERE, "..", "examples"), {"params": {"name": "خالد", "font": "Amiri:style=Bold"}})
assert code == 200 and sliced[0][0]["id"].startswith("name-keychain-n"), sliced[0][0]["id"]   # a stable tag for Arabic names
assert any(a == 'name="خالد"' for a in calls[0])   # the letters themselves, not escapes
# refusals before anything runs
calls.clear()
assert w.make_yours(d, os.path.join(HERE, "..", "examples"), {"params": {"name": 'x"'}})[0] == 400 and not calls
assert w.make_yours(d, os.path.join(HERE, "..", "examples"), {"params": {"name": "Sara"}, "colours": ["red", "#ffffff"]})[0] == 400
assert w.make_yours(dict(d, scad="../../etc/passwd"), os.path.join(HERE, "..", "examples"), {"params": {"name": "Sara"}})[0] == 404
# two colours on heads of different materials: refused with a reason
w.loaded_heads = lambda: [{"colour": "#1d1d1f", "material": "PETG"}, {"colour": "#f2f2f2", "material": "PLA"}]
code, res = w.make_yours(d, os.path.join(HERE, "..", "examples"), {"params": {"name": "Sara"}, "colours": ["#1d1d1f", "#f2f2f2"]})
assert code == 409 and res["mixed"] == ["PETG", "PLA"] and not calls, (code, res)
w.loaded_heads = lambda: [{"colour": "#f4c032", "material": "pla"}, {"colour": "#e2dedb", "material": "pla-snapspeed"}]
calls.clear()
code, res = w.make_yours(d, os.path.join(HERE, "..", "examples"), {"params": {"name": "Sara"}, "colours": ["#f4c032", "#e2dedb"]})
assert code == 200 and len(calls) == 2, (code, res)   # two PLA profiles are one material
w.shutil.which = lambda n: None
assert w.make_yours(d, os.path.join(HERE, "..", "examples"), {"params": {"name": "Sara"}})[0] == 422
print("ok")
