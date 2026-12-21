"""Floating bar groundwork: the light's maths, the status the assistant shares, the hotkey."""
import numpy as np
import pytest

import voice.assistant as assistant
from ui.glow import STATES as GLOW_STATES, rings
from ui.hotkey import parse
from ui.status import Status, db_to_level, speech_levels
from voice.listen import FRAME


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


# ---- the light ------------------------------------------------------------------------------

def test_every_status_state_has_a_light_colour():
    from ui.status import STATES
    assert set(STATES) <= set(GLOW_STATES)
    assert "offline" in GLOW_STATES


def test_light_grows_with_sound_only_while_listening_or_speaking():
    quiet = rings("listening", 0.0, 0.0)[1][-1].radius
    loud = rings("listening", 1.0, 0.0)[1][-1].radius
    assert loud > quiet
    assert rings("thinking", 1.0, 0.0) == rings("thinking", 0.0, 0.0)


def test_light_stays_inside_its_square_and_alpha_in_range():
    for state in GLOW_STATES:
        for level in (0.0, 0.5, 1.0):
            for t in (0.0, 0.3, 0.7):
                _, ring_list = rings(state, level, t)
                assert all(0 < r.radius <= 1 and 0 <= r.alpha <= 1 for r in ring_list)


# ---- loudness ---------------------------------------------------------------------------------

@pytest.mark.parametrize("db, level", [(-80, 0.0), (-60, 0.0), (-35, 0.5), (-10, 1.0), (0, 1.0)])
def test_db_to_level(db, level):
    assert db_to_level(db) == pytest.approx(level)


def test_speech_levels_follow_the_voice():
    silence = np.zeros(1280, dtype=np.int16)
    loud = (np.ones(1280) * 10000).astype(np.int16)
    levels = speech_levels(np.concatenate([silence, loud]), 1280)
    assert levels[0] == 0.0 and levels[1] > 0.8


# ---- status shared with the bar ----------------------------------------------------------------

def test_snapshot_reports_what_the_assistant_set():
    s = Status(clock=Clock())
    s.set(state="listening", language="FR", online=False, model="qwen3.5:4b")
    s.set_level(0.6)
    snap = s.snapshot()
    assert (snap.state, snap.level, snap.language, snap.online) == ("listening", 0.6, "FR", False)


def test_thinking_resets_the_level():
    s = Status(clock=Clock())
    s.set(state="listening")
    s.set_level(0.9)
    s.set(state="thinking")
    assert s.snapshot().level == 0.0


def test_unknown_state_is_refused():
    with pytest.raises(ValueError):
        Status().set(state="dancing")


def test_speaking_level_follows_the_voice_over_time():
    clock = Clock()
    s = Status(clock=clock)
    s.speaking([0.1, 0.9, 0.2], lead_seconds=0.15)
    assert s.snapshot().level == 0.0          # the short silence before the voice
    clock.now += 0.15 + 0.09
    assert s.snapshot().level == 0.9
    clock.now += 1.0
    assert s.snapshot().level == 0.0          # finished


def test_heard_and_said_lines_have_an_age_so_the_bar_can_fade_them():
    clock = Clock()
    s = Status(clock=clock)
    s.set(heard="open notepad")
    clock.now += 4
    assert s.snapshot().text_age == pytest.approx(4)


def test_commands_from_the_bar_arrive_in_order():
    s = Status()
    s.ask_listen()
    s.ask_typed("  what time is it?  ")
    s.ask_typed("   ")                       # empty: ignored
    assert s.take_command() == ("listen", "")
    assert s.take_command() == ("typed", "what time is it?")
    assert s.take_command() is None


def test_stop_button_calls_the_assistant():
    stopped = []
    s = Status()
    s.ask_stop()                             # nothing set yet: no error
    s.stop_speaking = lambda: stopped.append(True)
    s.ask_stop()
    assert stopped == [True]


# ---- hotkey -----------------------------------------------------------------------------------

def test_hotkey_parse():
    assert parse("ctrl+alt+e") == (0x0002 | 0x0001, ord("E"))
    assert parse("Win+Shift+F9") == (0x0008 | 0x0004, 0x78)


@pytest.mark.parametrize("combo", ["e", "ctrl+", "hyper+e", "ctrl+enter"])
def test_bad_hotkeys_are_refused(combo):
    with pytest.raises(ValueError):
        parse(combo)


# ---- the wake loop listens to the bar too -------------------------------------------------------

class FakeStream:
    def __init__(self, **_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        return np.zeros((n, 1), dtype=np.int16), False


class NeverWakes:
    def predict(self, frame):
        return {"evi": 0.0}


def test_hotkey_or_typed_sentence_ends_the_wait(monkeypatch):
    monkeypatch.setattr(assistant.sd, "InputStream", FakeStream)
    s = Status()
    s.ask_typed("open notepad")
    score, trigger, command = assistant.wait_for_wake(
        NeverWakes(), assistant.Debouncer(0.7), None, None, s)
    assert command == ("typed", "open notepad")
    assert trigger.size == FRAME
