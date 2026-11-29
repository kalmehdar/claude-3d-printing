"""Workshop says when a heater holds a target with nothing printing (29 Nov: T0 sat at 130 degrees for over an hour after a
print), once per stretch, and never while a print runs. The finished-print look can say unclear instead of good."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import workshop  # noqa: E402

IDLE = {"state": "complete", "bed": "56/55", "heads": {"extruder": "130/130", "extruder1": "29/0"}}


def test_idle_heater_warned_once_after_the_limit():
    since = {}
    assert workshop.idle_heat(IDLE, 0, since, minutes=30) == []
    assert workshop.idle_heat(IDLE, 29 * 60, since, minutes=30) == []
    told = workshop.idle_heat(IDLE, 31 * 60, since, minutes=30)
    assert sorted(n for n, _, _ in told) == ["T0", "bed"]
    assert dict((n, t) for n, t, _ in told) == {"T0": 130, "bed": 55}
    assert workshop.idle_heat(IDLE, 90 * 60, since, minutes=30) == []   # once per stretch


def test_printing_or_off_resets_the_clock():
    since = {}
    workshop.idle_heat(IDLE, 0, since, minutes=30)
    workshop.idle_heat({**IDLE, "state": "printing"}, 10 * 60, since, minutes=30)
    assert workshop.idle_heat(IDLE, 35 * 60, since, minutes=30) == []   # the clock restarted at 35 min
    off = {"state": "standby", "bed": "25/0", "heads": {"extruder": "40/0"}}
    assert workshop.idle_heat(off, 120 * 60, since, minutes=30) == []
    assert since == {}


def test_heater_switched_back_on_warns_again():
    since = {}
    workshop.idle_heat(IDLE, 0, since, minutes=30)
    assert workshop.idle_heat(IDLE, 31 * 60, since, minutes=30)
    workshop.idle_heat({"state": "standby", "bed": "50/0", "heads": {"extruder": "100/0"}}, 32 * 60, since, minutes=30)
    workshop.idle_heat(IDLE, 40 * 60, since, minutes=30)
    assert workshop.idle_heat(IDLE, 71 * 60, since, minutes=30)


def test_finished_look_can_say_unclear():
    assert "unclear" in workshop.FINISH_SCHEMA["properties"]["quality"]["enum"]
    assert "never good" in workshop.FINISH_PROMPT


def test_spoollink_card_warning_has_advice():
    m = "SpoolLink: E1 no spool found for card 8082C4E2"
    assert any(__import__("re").search(p, m, __import__("re").I) for p, _ in workshop.ADVICE)



def test_feeder_load_error_has_advice():
    import re
    m = "extruder[0]: state: load_feeding, error: wheel_speed! logic error!"
    adv = next((a for p, a in workshop.ADVICE if re.search(p, m, re.I)), "")
    assert "feeder could not pull" in adv, adv


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("idle heat and finished-look checks passed")
