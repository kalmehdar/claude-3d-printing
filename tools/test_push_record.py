"""Every phone push leaves a line in the activity log (sent or failed, with its title), so a check after the fact
(the first Drying finished alert, the Sunday recap) can see that the alert went out. No topic set: nothing sent, nothing logged.
python tools/test_push_record.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import printer  # noqa: E402

printer.ACTIVITY = os.path.join(tempfile.mkdtemp(), "activity.jsonl")
rows = lambda: [json.loads(x) for x in open(printer.ACTIVITY, encoding="utf-8")] if os.path.exists(printer.ACTIVITY) else []
sent = []


class Ok:
    def read(self):
        return b"{}"


def up(req, timeout=0):
    sent.append(json.loads(req.data))
    return Ok()


printer.urllib.request.urlopen = up
printer.load_conf = lambda: {}
assert printer.push("Drying finished: dry-petg-65c-6h.gcode") is None and not sent and rows() == [], "no topic: nothing sent or logged"

printer.load_conf = lambda: {"ntfy_topic": "secret-topic-name"}
assert printer.push("Drying finished: dry-petg-65c-6h.gcode", "Let the spools cool", "good") is True
r = rows()[-1]
assert (r["what"], r["detail"], r["who"], r["via"]) == ("phone alert sent", "Drying finished: dry-petg-65c-6h.gcode", "Workshop", "ntfy"), r
assert "secret-topic-name" not in open(printer.ACTIVITY, encoding="utf-8").read(), "the topic is the only key: never logged"


def down(req, timeout=0):
    raise OSError("ntfy unreachable")


printer.urllib.request.urlopen = down
assert printer.push("Workshop this week", "3 prints") is False
assert rows()[-1]["what"] == "phone alert failed" and rows()[-1]["detail"] == "Workshop this week", rows()[-1]
assert len(rows()) == 2
print("ok")
