"""The Workshop page is a folder (tools/workshop/): Workshop serves only its own .css and .js, nothing else."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop  # noqa: E402

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workshop")

assert workshop.page_asset("/ui.css") == (os.path.join(PAGE, "ui.css"), "text/css; charset=utf-8")
assert workshop.page_asset("/core.js")[1] == "text/javascript; charset=utf-8"
for bad in ("/index.html", "/missing.js", "/../workshop.py", "/..%2fworkshop.py", "/x/../core.js", "/sub/ui.css",
            "/..\\core.js", "/.hidden.js", "/workshop.py", "/tokens.css.bak", "/"):
    assert workshop.page_asset(bad) is None, bad

# every stylesheet and script the page names is in the folder (a missing one would leave the page half-styled)
page = open(os.path.join(PAGE, "index.html"), encoding="utf-8").read()
import re  # noqa: E402
for ref in re.findall(r'(?:href|src)="/([a-z0-9]+\.(?:css|js))"', page):
    assert workshop.page_asset("/" + ref), ref
print("ok")

# no two scripts declare the same function: the later one silently replaces the earlier everywhere (8 Dec: the
# Printer tab's colourWord, with pink and brown, replaced the spool check's colourWord that mirrors workshop.py)
import glob  # noqa: E402
seen = {}
for f in sorted(glob.glob(os.path.join(PAGE, "*.js"))):
    for name in re.findall(r"^(?:async )?function ([A-Za-z0-9_$]+)\(", open(f, encoding="utf-8").read(), re.M):
        assert name not in seen, f"{name} is declared in both {seen[name]} and {os.path.basename(f)}"
        seen[name] = os.path.basename(f)
print("ok: no repeated functions")
