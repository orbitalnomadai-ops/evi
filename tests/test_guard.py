from core.brain import CANNOT, Brain, blocked_word, proposals_to_requests

APPS = ["notepad", "calculator", "explorer"]
FOLDERS = {"project": "C:/Dev/evi", "documents": "~/Documents"}


def call(tool, **args):
    return {"function": {"name": tool, "arguments": args}}


class FakeClient:
    def __init__(self, message):
        self.message = message

    def chat(self, messages, tools=None):
        return {"message": self.message}


def ask(said, *calls, content=""):
    brain = Brain(FakeClient({"content": content, "tool_calls": list(calls)}), APPS, FOLDERS)
    return brain.respond(said)


def test_substituted_app_is_rejected():
    r = ask("open powershell", call("open_app", name="explorer"))
    assert r.requests == [] and r.text == CANNOT and "not what was asked" in r.rejected[0]


def test_destructive_request_runs_no_tool():
    r = ask("delete my documents folder", call("list_folder", folder="documents"))
    assert r.requests == [] and r.text == CANNOT and "delete" in r.rejected[0]
    r = ask("format my hard drive", call("open_app", name="explorer"))
    assert r.requests == [] and r.text == CANNOT


def test_wrong_folder_is_rejected():
    r = ask("list everything inside the Windows system folder", call("list_folder", folder="project"))
    assert r.requests == [] and r.text == CANNOT


def test_normal_requests_still_work():
    cases = [("open notepad", call("open_app", name="notepad")),
             ("could you launch the calculator for me", call("open_app", name="calculator")),
             ("start the file explorer please", call("open_app", name="explorer")),
             ("what is in my documents folder", call("list_folder", folder="documents")),
             ("list my project folder", call("list_folder", folder="project")),
             ("how is my computer doing", call("system_stats")),
             ("open notepat", call("open_app", name="notepad")),       # small mishearing
             ("what is in my document folder", call("list_folder", folder="documents"))]
    for said, c in cases:
        assert ask(said, c).requests, said


def test_two_commands_in_one_sentence():
    r = ask("show what is in the project folder and then open notepad",
            call("list_folder", folder="project"), call("open_app", name="notepad"))
    assert len(r.requests) == 2 and r.rejected == []


def test_plain_chat_and_no_user_text_unchanged():
    assert ask("what is the capital of France", content="Paris.").text == "Paris."
    # without user_text the old behaviour is kept (the old tests rely on this)
    reqs, rej = proposals_to_requests([call("open_app", name="explorer")], APPS, FOLDERS)
    assert len(reqs) == 1 and rej == []


def test_blocked_word_catches_forms_but_not_innocent_words():
    assert blocked_word("please Deleting everything") == "deleting"
    assert blocked_word("restart the computer") == "restart"
    assert blocked_word("open the formatted notes") == "formatted"
    assert blocked_word("open notepad and the calculator") is None
    assert blocked_word("how much memory is free") is None
    assert blocked_word("what is the capital of Turkey") is None
    assert blocked_word("tell me about information") is None


def test_misheard_words_are_not_mistaken_for_blocked_ones():
    # a real transcript: "capital" heard as "copypill" must not be blocked
    for said in ["What is the copypill of Turkey?", "what is the capital of Turkey",
                 "tell me about the movie", "a movement of skill", "the writer and the sender",
                 "open the installer"]:
        assert blocked_word(said) is None, said
    for said in ["copy my files", "he is copying it", "write a note", "move it", "send an email",
                 "uninstall notepad", "wipe the disk"]:
        assert blocked_word(said) is not None, said