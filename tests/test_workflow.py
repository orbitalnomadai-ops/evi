"""Workflows: several known commands in one sentence (2026-12-22). A fake hub records requests."""
import pytest

from core import tools
from core.language import load_language
from voice import file_turn
from voice.turn import Session, handle_text
from voice.workflow import split_steps

EN, FR, TR = (load_language(c) for c in ("en", "fr", "tr"))
APPS = ["notepad", "calculator"]


@pytest.fixture(autouse=True)
def fresh():
    file_turn._last.update(file=None, at=0.0)
    yield
    file_turn._last.update(file=None, at=0.0)


class Hub:
    """Answers each action; `fail` names actions that do not work; close_app needs a yes."""

    def __init__(self, fail=()):
        self.sent, self.fail = [], set(fail)

    def __call__(self, request):
        self.sent.append(request)
        action = request["action"]
        if action in self.fail:
            return {"status": "allowed", "executed": False, "error": "Word is not open"}
        if action == "close_app":
            return {"status": "needs_confirmation", "pending_id": "p1", "action": action,
                    "params": request["params"]}
        result = {
            "save_pdf": {"pdf": "Report.pdf", "path": "C:/Users/x/Documents/Report.pdf"},
            "mail_draft": {"to": "Ahmet Yilmaz", "drafted": True,
                           "attached": "Report.pdf" if request["params"].get("attachment") else ""},
            "dark_mode": {"dark_mode": True},
            "lock_screen": {"locked": True},
            "find_files": {"found": [{"name": "March invoice.pdf", "path": "C:/Users/x/Documents/March invoice.pdf",
                                      "folder": "Documents", "modified": 0, "size": 9, "exact": True}]},
            "read_file": {"text": "Total 500 euros, due Friday.", "truncated": False},
            "open_app": {"opened": request["params"].get("name")},
        }[action]
        return {"status": "allowed", "executed": True, "result": result}


def turn(said, hub, lang=EN, session=None):
    return handle_text(said, APPS, {}, 3, hub, None, lang, session=session)


def actions(hub):
    return [r["action"] for r in hub.sent]


@pytest.mark.parametrize("said, lang, parts", [
    ("Save this as PDF, then draft an email to Ahmet with it", EN,
     ["Save this as PDF", "draft an email to Ahmet with it"]),
    ("find the March invoice and then summarise it", EN, ["find the March invoice", "summarise it"]),
    ("open notepad and calculator", EN, ["open notepad and calculator"]),
    ("enregistre ceci en pdf, puis prépare un mail pour Ahmet avec ce fichier", FR,
     ["enregistre ceci en pdf", "prépare un mail pour Ahmet avec ce fichier"]),
    ("bunu pdf olarak kaydet sonra Ahmet için bunu ekleyerek mail taslağı hazırla", TR,
     ["bunu pdf olarak kaydet", "Ahmet için bunu ekleyerek mail taslağı hazırla"]),
])
def test_split(said, lang, parts):
    assert split_steps(said, lang) == parts


def test_pdf_then_draft_with_it():
    hub = Hub()
    r = turn("Save this as PDF, then draft an email to Ahmet with it", hub)
    assert actions(hub) == ["save_pdf", "mail_draft"]
    assert hub.sent[1]["params"]["attachment"] == "C:/Users/x/Documents/Report.pdf"
    assert r.source == "workflow"
    assert r.spoken == ("Saved Report.pdf, next to the original. The draft to Ahmet Yilmaz with "
                        "Report.pdf is open in Outlook. Check it and send it yourself.")


def test_find_then_read_it():
    hub = Hub()
    r = turn("find the March invoice and then read it", hub)
    assert actions(hub) == ["find_files", "read_file"]
    assert "Total 500 euros, due Friday." in r.spoken


def test_first_failure_stops_the_rest():
    hub = Hub(fail={"save_pdf"})
    r = turn("save this as PDF then lock the screen", hub)
    assert actions(hub) == ["save_pdf"]
    assert r.spoken.endswith("Step 1 did not work, so I stopped there.")


def test_it_without_a_file_fails():
    hub = Hub()
    r = turn("dark mode then draft an email to Ahmet with it then lock the screen", hub)
    assert actions(hub) == ["dark_mode"]
    assert "Which file?" in r.spoken and "Step 2 did not work" in r.spoken


def test_unknown_step_runs_nothing():
    hub = Hub()
    r = turn("dark mode then lock the screen then do a backflip", hub)
    assert hub.sent == []
    assert r.spoken == 'I did not understand step 3: "do a backflip". I ran nothing.'


def test_more_than_five_steps_runs_nothing():
    hub = Hub()
    r = turn(" then ".join(["dark mode"] * 6), hub)
    assert hub.sent == [] and r.spoken == "That is more than 5 steps. I ran nothing."


def test_a_blocked_word_anywhere_stops_every_step():
    hub = Hub()
    r = turn("dark mode then delete my files", hub)
    assert hub.sent == [] and r.spoken == "I cannot do that yet."


def test_mail_body_with_then_stays_one_command():
    hub = Hub()
    r = turn("draft an email to Ali saying I will eat then sleep", hub)
    assert actions(hub) == ["mail_draft"]
    assert hub.sent[0]["params"]["body"] == "I will eat then sleep"


class ConfirmHub:
    def __init__(self):
        self.calls = []

    def confirm(self, pid, approve, pin=None):
        self.calls.append((pid, approve))
        if not approve:
            return {"status": "declined"}
        return {"status": "approved", "executed": True, "result": {"closed": "notepad"}}


def test_a_step_that_needs_a_yes_waits_then_the_rest_runs():
    hub, session = Hub(), Session(ConfirmHub())
    r = turn("dark mode then close notepad then lock the screen", hub, session=session)
    assert actions(hub) == ["dark_mode", "close_app"] and session.current() == "confirm"
    yes = turn("yes", hub, session=session)
    assert session.hub.calls == [("p1", True)] and yes.then is not None
    spoken, lines = yes.then()
    assert actions(hub) == ["dark_mode", "close_app", "lock_screen"]
    assert spoken == "Locking the screen."


def test_no_to_the_waiting_step_cancels_the_rest():
    hub, session = Hub(), Session(ConfirmHub())
    turn("dark mode then close notepad then lock the screen", hub, session=session)
    no = turn("no", hub, session=session)
    assert no.then is None and "I did not run the other steps." in no.spoken
    assert actions(hub) == ["dark_mode", "close_app"]


def test_attachment_rules(tmp_path, monkeypatch):
    from core import office
    root = tmp_path / "Documents"
    root.mkdir()
    good = root / "Report.pdf"
    good.write_bytes(b"%PDF")
    (root / "passwords.pdf").write_bytes(b"%PDF")
    (root / "setup.exe").write_bytes(b"MZ")
    outside = tmp_path / "other.pdf"
    outside.write_bytes(b"%PDF")
    seen = []
    monkeypatch.setattr(tools, "_allowed_roots", lambda: [root.resolve()])
    monkeypatch.setattr(office, "mail_draft", lambda to, s, b, a="": seen.append(a) or {"to": to})
    tools.mail_draft({"to": "Ahmet", "attachment": str(good)})
    assert seen == [str(good.resolve())]
    for bad in (root / "passwords.pdf", root / "setup.exe", outside, root / "missing.pdf"):
        with pytest.raises(tools.ToolError):
            tools.mail_draft({"to": "Ahmet", "attachment": str(bad)})
    assert len(seen) == 1


def test_no_joining_word_is_blocked():
    from core.brain import blocked_word, near_blocked_word
    for lang in (EN, FR, TR):
        for joiner in lang.workflow["joiners"]:
            assert not blocked_word(joiner, lang) and not near_blocked_word(joiner, lang), \
                (lang.code, joiner)
