"""Emergency stop, spoken yes/no and the typed PIN in a turn (roadmap 8). No hub: a fake one."""
import httpx
import pytest

from core.language import load_language
from voice.turn import ANSWER_SECONDS, Session, handle_text, run_requests

EN = load_language("en")
FR = load_language("fr")
TR = load_language("tr")
APPS = ["notepad"]


class FakeHub:
    def __init__(self, resume_answers=("running",), confirm_answer="approved"):
        self.calls = []
        self.resume_answers = list(resume_answers)
        self.confirm_answer = confirm_answer

    def stop(self):
        self.calls.append(("stop",))
        return {"status": "stopped"}

    def resume(self, pin=None):
        self.calls.append(("resume", pin))
        return {"status": self.resume_answers.pop(0)}

    def confirm(self, pid, approve, pin=None):
        self.calls.append(("confirm", pid, approve, pin))
        if not approve:
            return {"status": "declined"}
        if self.confirm_answer == "approved":
            return {"status": "approved", "executed": True, "result": {"opened": "notepad"}}
        return {"status": self.confirm_answer}


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make(hub=None):
    clock = Clock()
    return Session(hub or FakeHub(), clock=clock), clock


def sent(log):
    def send(request):
        log.append(request)
        return {"status": "allowed", "executed": True, "result": {"opened": request["params"]["name"]}}
    return send


def turn(text, session, lang=EN, typed=False, log=None):
    return handle_text(text, APPS, {}, 3, sent([] if log is None else log), None, lang,
                       session=session, typed=typed)


def ask(session, status="needs_confirmation", lang=EN):
    """The hub answers an action with 'needs a yes' (or 'needs a PIN')."""
    response = {"status": status, "pending_id": "p1", "action": "write_file",
                "params": {"path": "C:/x/notes.txt"}}
    return run_requests([{"action": "write_file", "params": {"path": "C:/x/notes.txt"}}], {},
                        lambda r: response, lang, session)


# ---- emergency stop -------------------------------------------------------------------------

@pytest.mark.parametrize("said, lang", [("Evi, stop.", EN), ("Stop!", EN), ("Stop everything", EN),
                                        ("Arrête tout !", FR), ("Evi, arrête.", FR),
                                        ("Dur!", TR), ("Her şeyi durdur", TR)])
def test_stop_by_voice(said, lang):
    session, _ = make()
    result = turn(said, session, lang)
    assert session.hub.calls == [("stop",)]
    assert result.spoken == lang.reply("stopped") and result.hub_stopped is True
    assert result.ends_conversation


def test_stop_comes_before_everything_else():
    session, _ = make()
    ask(session)
    turn("Evi, stop", session)
    assert session.hub.calls == [("stop",)] and session.waiting is None


def test_stop_works_even_without_the_hub():
    class DownHub(FakeHub):
        def stop(self):
            raise httpx.ConnectError("down")
    session, _ = make(DownHub())
    assert turn("Stop!", session).spoken == EN.reply("stopped")


def test_stop_the_music_is_not_an_emergency_stop():
    session, _ = make()
    turn("stop the music", session)
    assert session.hub.calls == []


def test_resume_without_a_pin():
    session, _ = make()
    result = turn("Evi, resume", session)
    assert result.spoken == EN.reply("resumed") and result.hub_stopped is False


def test_resume_with_a_pin_wants_it_typed():
    session, _ = make(FakeHub(resume_answers=["needs_pin", "running"]))
    assert turn("Evi, resume", session).spoken == EN.reply("pin_ask")
    assert session.secret
    assert turn("4821", session).spoken == EN.reply("pin_typed_only")   # said aloud: refused
    result = turn("4821", session, typed=True)
    assert result.spoken == EN.reply("resumed")
    assert session.hub.calls[-1] == ("resume", "4821")


def test_wrong_resume_pin_can_be_tried_again():
    session, _ = make(FakeHub(resume_answers=["needs_pin", "pin_wrong", "running"]))
    turn("Evi, resume", session)
    assert turn("1111", session, typed=True).spoken == EN.reply("pin_wrong")
    assert session.secret                                    # still waiting
    assert turn("4821", session, typed=True).spoken == EN.reply("resumed")


# ---- yes / no for a MEDIUM action ------------------------------------------------------------

def test_evi_asks_and_names_the_action():
    session, _ = make()
    spoken, _ = ask(session)
    assert spoken == ["Shall I write the file notes.txt? Please say yes or no."]
    assert session.waiting == "confirm"


def test_yes_runs_it():
    session, _ = make()
    ask(session)
    turn("Yes please", session)
    assert session.hub.calls == [("confirm", "p1", True, None)]


def test_no_does_not():
    session, _ = make()
    ask(session)
    assert turn("No", session).spoken == EN.reply("declined")
    assert session.hub.calls == [("confirm", "p1", False, None)]


def test_anything_else_cancels_and_is_answered_normally():
    session, _ = make()
    ask(session)
    log = []
    turn("open notepad", session, log=log)
    assert session.hub.calls == [("confirm", "p1", False, None)]    # not done
    assert log == [{"action": "open_app", "params": {"name": "notepad"}}]


def test_a_yes_with_a_blocked_word_is_not_a_yes():
    session, _ = make()
    ask(session)
    turn("yes delete", session)
    assert ("confirm", "p1", True, None) not in session.hub.calls


def test_a_late_yes_does_nothing():
    session, clock = make()
    ask(session)
    clock.now = ANSWER_SECONDS + 1
    turn("yes", session)
    assert session.hub.calls == []


def test_french_and_turkish_questions():
    session, _ = make()
    assert ask(session, lang=FR)[0] == ["Dois-je écrire le fichier notes.txt ? Répondez oui ou non."]
    turn("Oui", session, FR)
    assert session.hub.calls[-1] == ("confirm", "p1", True, None)
    session, _ = make()
    ask(session, lang=TR)
    turn("Evet", session, TR)
    assert session.hub.calls[-1] == ("confirm", "p1", True, None)


def test_only_one_question_at_a_time():
    session, _ = make()
    response = {"status": "needs_confirmation", "pending_id": "p1", "action": "write_file", "params": {}}
    calls = []
    run_requests([{"action": "write_file", "params": {}}, {"action": "open_app", "params": {}}],
                 {}, lambda r: calls.append(r) or response, EN, session)
    assert len(calls) == 1                                    # the second waits for the answer


# ---- PIN for a HIGH action --------------------------------------------------------------------

def test_pin_is_asked_for_typed():
    session, _ = make()
    spoken, _ = ask(session, status="needs_pin")
    assert spoken == [EN.reply("pin_ask")] and session.secret


def test_a_spoken_pin_is_never_used():
    session, _ = make()
    ask(session, status="needs_pin")
    turn("4 8 2 1", session)
    assert session.hub.calls == [] and session.secret


def test_typed_pin_goes_to_the_hub_and_nowhere_else():
    session, _ = make()
    ask(session, status="needs_pin")
    result = turn("4821", session, typed=True)
    assert session.hub.calls == [("confirm", "p1", True, "4821")]
    assert "4821" not in " ".join(result.lines) + result.spoken
    assert not session.secret


def test_wrong_pin():
    session, _ = make(FakeHub(confirm_answer="pin_wrong"))
    ask(session, status="needs_pin")
    assert turn("1111", session, typed=True).spoken == EN.reply("pin_wrong")


def test_three_wrong_pins_say_wait():
    session, _ = make(FakeHub(confirm_answer="pin_wait"))
    ask(session, status="needs_pin")
    result = turn("1111", session, typed=True)
    assert result.spoken == EN.reply("pin_wait") and result.hub_stopped is True


def test_escape_cancels_the_pin():
    session, _ = make()
    ask(session, status="needs_pin")
    turn("cancel", session, typed=True)
    assert session.hub.calls == [("confirm", "p1", False, None)] and not session.secret


def test_stopped_hub_says_so():
    session, _ = make()
    spoken, _ = run_requests([{"action": "open_app", "params": {"name": "notepad"}}], {},
                             lambda r: {"status": "stopped"}, EN, session)
    assert spoken == [EN.reply("is_stopped")]


def test_a_blocked_stop_word_still_stops():
    """French "arrête" and Turkish "durdur" are blocked (no shutting the PC down), but the
    emergency stop is checked first and can only stop things."""
    for said, lang in (("Evi, arrête.", FR), ("Durdur!", TR)):
        session, _ = make()
        turn(said, session, lang)
        assert session.hub.calls == [("stop",)]


def test_shut_down_the_computer_is_still_blocked():
    session, _ = make()
    result = turn("arrête l'ordinateur", session, FR)
    assert session.hub.calls == [] and result.spoken == FR.reply("cannot")
