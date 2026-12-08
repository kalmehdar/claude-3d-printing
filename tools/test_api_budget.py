"""The family's Claude budget: every call in the ledger, priced; past the cap no call leaves Workshop."""
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402

w.API_LEDGER_DIR = tempfile.mkdtemp()
w.CFG["api_cap"] = None
assert w.api_spend() == {"usd": 0.0, "calls": 0, "by_job": {}}
assert abs(w.api_cost("claude-opus-5-5", 1_000_000, 100_000) - 6.0) < 1e-9   # $4 in + $2 out
assert w.api_cost("some-new-model", 1_000_000, 0) == 10.0   # an unknown model is priced high, never free

# a real call path, with the network replaced: answered calls land in the ledger under their job
sent = []


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(req, timeout=None):
    sent.append(req.full_url)
    return Resp(json.dumps({"stop_reason": "end_turn", "usage": {"input_tokens": 500_000, "output_tokens": 50_000},
                            "content": [{"type": "text", "text": json.dumps({"ok": True})}]}).encode())


w.urllib.request.urlopen = fake_urlopen
w.api_keys = lambda: ["k"]
v = w.ask_claude([{"type": "text", "text": "hi"}], {"type": "object"}, job="print-doctor")
assert v["ok"] and len(sent) == 1
sp = w.api_spend()
assert sp["calls"] == 1 and abs(sp["usd"] - 3.0) < 1e-9 and sp["by_job"] == {"print-doctor": 3.0}, sp

# the cap: at or over it, nothing is sent and the reason says when it comes back
w.CFG["api_cap"] = 3.0
try:
    w.ask_claude([{"type": "text", "text": "hi"}], {"type": "object"})
    raise AssertionError("called past the cap")
except w.BudgetReached as e:
    assert "1st" in str(e)
jpg = os.path.join(w.API_LEDGER_DIR, "x.jpg")
open(jpg, "wb").write(b"\xff\xd8\xff")
try:
    w.look_at_photo(jpg, 12)
    raise AssertionError("looked past the cap")
except w.BudgetReached:
    pass
assert len(sent) == 1   # neither call reached the network
assert isinstance(w.BudgetReached("x"), OSError)   # callers that already skip on OSError skip on the cap too
w.CFG["api_cap"] = 50.0
w.look_at_photo(jpg, 12)
assert w.api_spend()["by_job"]["photo-watch"] == 3.0 and len(sent) == 2
print("ok")
