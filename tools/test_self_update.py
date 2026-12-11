"""Checks self_update(): a checkout on main fast-forwards to origin's main; one on another branch is left alone.
python tools/test_self_update.py"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402


def git(d, *a):
    return subprocess.run(["git", "-C", d, *a], capture_output=True, text=True, check=True).stdout.strip()


with tempfile.TemporaryDirectory() as t:
    origin, code, prof, seed = (os.path.join(t, n) for n in ("origin.git", "code", "prof", "seed"))
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
    subprocess.run(["git", "clone", "-q", origin, seed], check=True)
    for c in ("a", "b"):
        open(os.path.join(seed, c), "w").write(c)
        git(seed, "add", c); git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", c)
        if c == "a":
            git(seed, "push", "-q", "origin", "HEAD:main")
            for d in (code, prof):
                subprocess.run(["git", "clone", "-q", origin, d], check=True)
    git(seed, "push", "-q", "origin", "HEAD:main")   # main moves on to b after both checkouts were made
    git(prof, "switch", "-q", "-c", "trying-something")
    os.makedirs(os.path.join(prof, "profiles"))
    w.REPO, w.CFG["profile"], w.CFG["benches"] = code, os.path.join(prof, "profiles"), [os.path.join(code, "a")]
    rows = {os.path.basename(r["dir"]): r for r in w.self_update()}
    assert set(rows) == {"code", "prof"}, rows   # both repos found once each, from the code path, profile and bench
    assert rows["code"]["new"] == git(seed, "rev-parse", "--short", "HEAD") != rows["code"]["old"], rows["code"]
    assert rows["prof"]["new"] == rows["prof"]["old"] and "not main" in rows["prof"]["error"], rows["prof"]
print("ok")
