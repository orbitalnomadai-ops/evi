"""Routines (roadmap 11): the owner's fixed steps, checked at start, said then run.
No hub, no desktop: fake ones."""
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from core.config import load_config
from core.language import load_language
from core.reminders import Reminders
from core.routines import (MAX_STEPS, RoutineError, Routines, load_routines, parse_routine,
                           parse_step)
from ui.status import Status
from voice.turn import handle_text

EN, FR, TR = load_language("en"), load_language("fr"), load_language("tr")
APPS = ["notepad", "calculator", "explorer", "camera"]
TRT = timezone(timedelta(hours=3))
TUESDAY_7 = datetime(2026, 12, 22, 7, 0, 30, tzinfo=TRT)

MORNING = {"say": {"en": ["good morning"], "fr": ["bonjour"], "tr": ["günaydın"]},
           "title": {"en": "morning", "tr": "sabah"},
           "at": "07:00", "days": "weekdays",
           "steps": ["time_date", "say Have a good day.", "open notepad", "wait 2",
                     "maximize notepad", "volume 30"]}
NIGHT = {"say": ["good night"], "steps": ["reminders_tomorrow", "say Sleep well."]}


class FakeHub:
    def __init__(self, stopped=False):
        self.stopped = stopped

    def state(self):
        return {"stopped": self.stopped, "pin_set": False, "waiting": 0}


class FakeSession:
    def __init__(self, stopped=False):
        self.hub = FakeHub(stopped)

    def current(self):
        return None

    @property
    def secret(self):
        return False


def hub(answers=None):
    """A send() that records requests; answers maps an action to a response."""
    sent = []

    def send(request):
        sent.append(request)
        default = {"status": "allowed", "executed": True,
                   "result": {"opened": request["params"].get("name", "")}}
        return (answers or {}).get(request["action"], default)
    return send, sent


def make(tmp_path, routines=None, now=TUESDAY_7):
    slept = []
    found = load_routines(routines or {"morning": MORNING, "night": NIGHT}, APPS)
    rem = Reminders(tmp_path / "r.json", now=lambda: now)
    return Routines(found, reminders=rem, now=lambda: now, sleep=slept.append), slept


# ---- checked at start ------------------------------------------------------------------------

def test_steps_are_read():
    assert parse_step("open Notepad", APPS).params == {"name": "notepad"}
    assert parse_step("maximize calculator", APPS).params == {"name": "calculator",
                                                              "how": "maximize"}
    assert parse_step("volume 30", APPS).params == {"change": "set", "level": 30}
    assert parse_step("media next", APPS).params == {"key": "next"}
    assert parse_step("say Bismillah.", APPS).name == "Bismillah."
    assert parse_step("wait 3", APPS).kind == "wait"


@pytest.mark.parametrize("step, why", [
    ("open regedit", "not an allowed app"), ("close notepad", "not allowed in a routine"),
    ("type hello", "not allowed in a routine"), ("delete notepad", "not allowed in a routine"),
    ("wait 30", "1 to 10"), ("wait soon", "number of seconds"), ("volume 150", "0 to 100"),
    ("media pause", "play_pause"), ("dance", "unknown step"), ("say", "a sentence"),
])
def test_bad_steps_are_refused(step, why):
    with pytest.raises(RoutineError, match=why):
        parse_step(step, APPS)


def test_a_broken_routine_is_refused_whole():
    printed = []
    found = load_routines({"ok": NIGHT, "bad": {"say": ["x"], "steps": ["time_date",
                                                                      "open regedit"]}},
                          APPS, log=printed.append)
    assert list(found) == ["ok"] and "routine 'bad' refused" in printed[0]


def test_limits_and_times():
    with pytest.raises(RoutineError, match="at most"):
        parse_routine("long", {"say": ["x"], "steps": ["time_date"] * (MAX_STEPS + 1)}, APPS)
    with pytest.raises(RoutineError, match="could never start"):
        parse_routine("silent", {"steps": ["time_date"]}, APPS)
    with pytest.raises(RoutineError, match="'at'"):
        parse_routine("t", {"say": ["x"], "at": "25:00", "steps": ["time_date"]}, APPS)
    with pytest.raises(RoutineError, match="'days'"):
        parse_routine("t", {"say": ["x"], "days": "sometimes", "steps": ["time_date"]}, APPS)


def test_the_owners_config_loads_without_refusals():
    cfg = load_config()
    printed = []
    found = load_routines(cfg.get("routines", {}), list(cfg["tools"]["open_app"]["allowed"]),
                          log=printed.append)
    assert printed == [] and found


# ---- which routine ---------------------------------------------------------------------------

def test_the_phrase_must_be_the_whole_sentence(tmp_path):
    r, _ = make(tmp_path)
    assert r.find("Evi, good morning!", EN).name == "morning"
    assert r.find("Bonjour", FR).name == "morning"
    assert r.find("Günaydın", TR).name == "morning"
    assert r.find("good night", EN).name == "night"
    assert r.find("good morning, how are you?", EN) is None
    assert r.find("Evi", EN) is None


# ---- what it says, then what it does ---------------------------------------------------------

def test_spoken_steps_in_order(tmp_path):
    r, _ = make(tmp_path)
    assert r.spoken(r.routines["morning"], EN) == \
        "It is Tuesday, 22 December, 7:00 AM. Have a good day."


def test_actions_run_in_order_through_the_hub(tmp_path):
    r, slept = make(tmp_path)
    send, sent = hub()
    said, printed = r.run_actions(r.routines["morning"], send, EN)
    assert [q["action"] for q in sent] == ["open_app", "window_size", "volume"]
    assert sent[2]["params"] == {"change": "set", "level": 30}
    assert slept == [2.0] and said == ""


def test_a_failed_step_does_not_stop_the_others(tmp_path):
    r, _ = make(tmp_path)
    send, sent = hub({"open_app": {"status": "allowed", "executed": False,
                                   "error": "notepad is not installed"}})
    said, _ = r.run_actions(r.routines["morning"], send, EN)
    assert len(sent) == 3 and said == "Done, but these did not work: opening notepad."


def test_the_emergency_stop_ends_a_routine(tmp_path):
    r, _ = make(tmp_path)
    send, sent = hub({"open_app": {"status": "stopped"}})
    said, printed = r.run_actions(r.routines["morning"], send, EN)
    assert len(sent) == 1 and said == EN.reply("routine_stopped")


def test_no_hub_ends_a_routine(tmp_path):
    r, _ = make(tmp_path)

    def send(request):
        raise httpx.ConnectError("no hub")
    said, _ = r.run_actions(r.routines["morning"], send, EN)
    assert said == EN.reply("hub_down")


def test_system_stats_is_spoken(tmp_path):
    r, _ = make(tmp_path, {"work": {"say": ["work"], "steps": ["system_stats"]}})
    send, _ = hub({"system_stats": {"status": "allowed", "executed": True,
                                    "result": {"cpu_percent": 12.0, "ram_percent": 40.0,
                                               "disk_percent": 70.0}}})
    said, _ = r.run_actions(r.routines["work"], send, EN)
    assert "12" in said and "40" in said


# ---- in a turn -------------------------------------------------------------------------------

def turn(text, routines, send, session=None, voice_ok=None, typed=False, lang=EN):
    return handle_text(text, APPS, {}, 3, send, None, lang, session=session, typed=typed,
                       routines=routines, voice_ok=voice_ok)


def test_said_first_then_the_actions(tmp_path):
    r, _ = make(tmp_path)
    send, sent = hub()
    result = turn("Evi, good morning", r, send, FakeSession())
    assert result.source == "routine" and result.spoken.startswith("It is Tuesday")
    assert sent == []                                  # nothing ran before EVI spoke
    said, _ = result.then()
    assert len(sent) == 3 and said == ""


def test_a_routine_with_only_spoken_steps_has_nothing_after(tmp_path):
    r, _ = make(tmp_path)
    send, sent = hub()
    result = turn("good night", r, send, FakeSession())
    assert result.then is None and result.spoken == "No reminders tomorrow. Sleep well."


def test_no_routine_while_stopped(tmp_path):
    r, _ = make(tmp_path)
    send, sent = hub()
    result = turn("good morning", r, send, FakeSession(stopped=True))
    assert result.spoken == EN.reply("is_stopped") and result.then is None and sent == []


def test_a_blocked_word_is_never_a_routine(tmp_path):
    r, _ = make(tmp_path, {"x": {"say": ["delete everything"], "steps": ["time_date"]}})
    send, _ = hub()
    assert turn("delete everything", r, send, FakeSession()).source != "routine"


def test_typed_from_the_menu(tmp_path):
    r, _ = make(tmp_path)
    send, sent = hub()
    assert turn("good morning", r, send, FakeSession(), typed=True).source == "routine"


# ---- at a set time ---------------------------------------------------------------------------

def test_timed_routine_once_on_weekdays(tmp_path):
    r, _ = make(tmp_path)
    assert [x.name for x in r.due()] == ["morning"]
    assert r.due() == []                               # once a day
    saturday, _ = make(tmp_path, now=datetime(2026, 12, 26, 7, 0, 30, tzinfo=TRT))
    assert saturday.due() == []
    late, _ = make(tmp_path, now=TUESDAY_7 + timedelta(minutes=5))   # laptop was asleep
    assert late.due() == []


def test_timed_routine_with_actions_asks_first(tmp_path):
    r, _ = make(tmp_path)
    assert r.timed_text(r.routines["morning"], EN) == "Shall I run your morning routine?"
    assert r.timed_text(r.routines["morning"], TR) == "sabah rutininizi başlatayım mı?"
    assert r.offer() is r.routines["morning"]


def test_timed_routine_with_only_spoken_steps_is_said(tmp_path):
    r, _ = make(tmp_path, {"n": {**NIGHT, "at": "07:00"}})
    assert r.timed_text(r.routines["n"], EN) == "No reminders tomorrow. Sleep well."
    assert r.offer() is None


def test_the_owners_yes_runs_it(tmp_path):
    r, _ = make(tmp_path)
    r.timed_text(r.routines["morning"], EN)
    send, sent = hub()
    result = turn("yes", r, send, FakeSession(), voice_ok=lambda: (True, 0.8))
    assert result.source == "routine" and r.offer() is None
    result.then()
    assert len(sent) == 3


def test_a_strangers_yes_runs_nothing_and_the_question_waits(tmp_path):
    r, _ = make(tmp_path)
    r.timed_text(r.routines["morning"], EN)
    send, sent = hub()
    result = turn("yes", r, send, FakeSession(), voice_ok=lambda: (False, 0.3))
    assert result.source == "voice" and r.offer() is not None and sent == []


def test_no_declines(tmp_path):
    r, _ = make(tmp_path)
    r.timed_text(r.routines["morning"], EN)
    send, sent = hub()
    assert turn("no", r, send, FakeSession()).spoken == EN.reply("routine_declined")
    assert r.offer() is None and sent == []


def test_an_old_question_is_forgotten(tmp_path, monkeypatch):
    r, _ = make(tmp_path)
    r.offered = (r.routines["morning"], -1000.0)
    send, _ = hub()
    assert turn("yes", r, send, FakeSession()).source != "routine"


# ---- reminders on a day, and the menus -------------------------------------------------------

def test_reminders_on_a_day(tmp_path):
    rem = Reminders(tmp_path / "r.json", now=lambda: TUESDAY_7)
    rem.answer("remind me every day at 9 to take my medicine", EN)
    rem.answer("remind me tomorrow at 8 to call the bank", EN)
    rem.answer("set a timer for 5 minutes", EN)
    assert rem.on_day(date(2026, 12, 22), EN) == ["at 9:00 AM, take your medicine"]
    assert rem.on_day(date(2026, 12, 23), EN) == ["at 8:00 AM, call the bank",
                                                  "at 9:00 AM, take your medicine"]


def test_the_menus_list_routines_by_phrase(tmp_path):
    status = Status()
    assert status.routine_menu("en") == []
    status.routines, _ = make(tmp_path)
    assert status.routine_menu("fr") == [("Morning", "bonjour"), ("Night", "good night")]
