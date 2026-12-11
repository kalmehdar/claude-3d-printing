"""Checks queue_jumps(): jumping the wanted order backwards leaves the queue in that order; a stale page moves nothing.
python tools/test_queue_order.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop as w  # noqa: E402


def after(queue, jumps):   # what Moonraker's jump does: one job to the front
    q = list(queue)
    for j in jumps:
        q.remove(j)
        q.insert(0, j)
    return q


now = ["a", "b", "c", "d"]
for want in (["b", "a", "c", "d"], ["a", "b", "d", "c"], ["d", "c", "b", "a"], now):
    assert after(now, w.queue_jumps(now, want)) == want, want
for stale in (["a", "b", "c"], ["a", "b", "c", "e"], ["a", "a", "b", "c"]):
    try:
        w.queue_jumps(now, stale)
        raise AssertionError("a stale order must be refused: " + str(stale))
    except ValueError:
        pass
print("queue order checks passed")
