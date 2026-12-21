import httpx


# ---- conversation mode ----
from voice.turn import is_goodbye  # noqa: E402
from core.brain import Brain, BrainReply
from core.llm import LLMError
from voice.turn import NOT_UNDERSTOOD, handle_text

APPS = ["notepad", "calculator", "explorer"]
FOLDERS = {"project": "C:/Dev/evi", "documents": "~/Documents"}
OPENED = {"executed": True, "result": {"opened": "notepad"}}
STATS = {"executed": True, "result": {"cpu_percent": 2.0, "ram_percent": 25.0, "disk_percent": 55.0}}


class Sender:
    def __init__(self, response=OPENED, error=None):
        self.response, self.error, self.sent = response, error, []

    def __call__(self, request):
        self.sent.append(request)
        if self.error:
            raise self.error
        return self.response


class FakeBrain:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.asked, self.remembered = reply, error, [], []

    def respond(self, text):
        self.asked.append(text)
        if self.error:
            raise self.error
        return self.reply

    def remember(self, user, assistant):
        self.remembered.append((user, assistant))


def turn(text, send, brain=None):
    return handle_text(text, APPS, FOLDERS, 3, send, brain)


def test_exact_command_uses_router_and_never_asks_the_model():
    send, brain = Sender(), FakeBrain()
    r = turn("open notepad", send, brain)
    assert r.source == "router" and r.spoken == "Opened notepad."
    assert send.sent == [{"action": "open_app", "params": {"name": "notepad"}}]
    assert brain.asked == []
    assert brain.remembered == [("open notepad", "Opened notepad.")]


def test_other_speech_goes_to_the_model():
    send, brain = Sender(), FakeBrain(BrainReply("Ankara.", seconds=0.5))
    r = turn("what is the capital of Turkey", send, brain)
    assert r.source == "brain" and r.spoken == "Ankara." and send.sent == []
    assert brain.remembered == [("what is the capital of Turkey", "Ankara.")]
    assert any("language model" in line for line in r.lines)


def test_model_proposed_action_goes_through_the_hub():
    reqs = [{"action": "system_stats", "params": {}}]
    send, brain = Sender(STATS), FakeBrain(BrainReply("", reqs))
    r = turn("how is my computer doing", send, brain)
    assert send.sent == reqs and "CPU 2 percent" in r.spoken


def test_without_a_model_unknown_speech_is_not_understood():
    r = turn("tell me a joke", Sender(), None)
    assert r.spoken == NOT_UNDERSTOOD and r.source == "none"


def test_model_down_is_reported_not_crashed():
    r = turn("tell me a joke", Sender(), FakeBrain(error=LLMError("Cannot reach Ollama")))
    assert r.spoken == "My language model is not available." and "Cannot reach" in r.lines[0]


def test_hub_down_is_reported_on_both_paths():
    down = Sender(error=httpx.ConnectError("refused"))
    assert "hub is not running" in turn("open notepad", down).spoken
    reqs = [{"action": "system_stats", "params": {}}]
    assert "hub is not running" in turn("status please", down, FakeBrain(BrainReply("", reqs))).spoken


def test_empty_model_answer_falls_back():
    r = turn("hmm", Sender(), FakeBrain(BrainReply("")))
    assert r.spoken == NOT_UNDERSTOOD


def test_rejected_proposals_are_shown_in_the_printout():
    brain = FakeBrain(BrainReply("I cannot do that yet.", [], ["open_app: 'x' is not an allowed app"]))
    r = turn("open the thing", Sender(), brain)
    assert any("ignored for safety" in line for line in r.lines)


class Scripted:
    """Stands in for Ollama: always 'proposes' this message."""
    def __init__(self, message):
        self.message = message

    def chat(self, messages, tools=None):
        return {"message": self.message}


def test_real_brain_blocks_destructive_speech_end_to_end():
    client = Scripted({"content": "", "tool_calls": [
        {"function": {"name": "list_folder", "arguments": {"folder": "documents"}}}]})
    send = Sender()
    r = turn("delete my documents folder", send, Brain(client, APPS, FOLDERS))
    assert send.sent == [] and r.spoken == "I cannot do that yet."


def test_real_brain_allows_a_matching_request():
    client = Scripted({"content": "", "tool_calls": [
        {"function": {"name": "list_folder", "arguments": {"folder": "documents"}}}]})
    send = Sender({"executed": True, "result": {"path": "C:/Users/x/Documents", "entries": [1, 2, 3]}})
    r = turn("what is in my documents folder", send, Brain(client, APPS, FOLDERS))
    assert send.sent == [{"action": "list_folder", "params": {"path": "~/Documents"}}]
    assert "3 items" in r.spoken



def test_goodbye_phrases_end_the_conversation_without_asking_the_model():
    for said, reply in [("Thanks.", "You're welcome."), ("thank you", "You're welcome."),
                        ("That's all for now", "Goodbye."), ("ok bye", "Goodbye."),
                        ("never mind", "Goodbye.")]:
        brain = FakeBrain()
        r = turn(said, Sender(), brain)
        assert r.ends_conversation and r.spoken == reply and r.source == "goodbye", said
        assert brain.asked == []


def test_a_command_with_thanks_still_runs_and_continues():
    send = Sender()
    r = turn("open notepad, thanks", send, FakeBrain())
    assert send.sent and r.source == "router" and not r.ends_conversation


def test_long_sentences_are_not_goodbyes():
    assert not is_goodbye("thanks to my sister I finally understood how the moon landing worked")
    assert not is_goodbye("what is the capital of Turkey")
    assert not is_goodbye("")
    assert is_goodbye("Thank you.")


def test_normal_turns_keep_the_conversation_going():
    assert not turn("what is the capital of Turkey", Sender(), FakeBrain(BrainReply("Ankara."))).ends_conversation
    assert not turn("open notepad", Sender(), FakeBrain()).ends_conversation


def test_blank_transcript_ends_quietly():
    brain = FakeBrain()
    r = turn("   ", Sender(), brain)
    assert r.spoken == "" and r.ends_conversation and brain.asked == []

# ---- blocked words stop the keyword router too (owner's decision, 2026-12-21) ----
import pytest  # noqa: E402

from core.language import load_language  # noqa: E402

BLOCKED_ROUTER_CASES = [
    ("en", "delete the project folder and open notepad", "I cannot do that yet."),
    ("en", "open notepad and format the disk", "I cannot do that yet."),
    ("fr", "Supprime le dossier documents et ouvre la calculatrice", "Je ne peux pas encore faire cela."),
    ("fr", "Passe-moi les statistiques système", "Je ne peux pas encore faire cela."),
    # what Whisper really wrote in the owner's test (2026-12-21): one "p"; it opened the calculator
    ("fr", "Suprime le dossier documents et ouvre la calculatrice.", "Je ne peux pas encore faire cela."),
    ("tr", "Belgeler klasörünü sil ve hesap makinesini aç", "Bunu henüz yapamam."),
]


@pytest.mark.parametrize("code, said, reply", BLOCKED_ROUTER_CASES)
def test_router_runs_nothing_when_a_blocked_word_is_said(code, said, reply):
    send = Sender()
    r = handle_text(said, APPS, FOLDERS, 3, send, None, load_language(code))
    assert send.sent == [] and r.spoken == reply and "ignored for safety" in r.lines[0]


@pytest.mark.parametrize("code, said, reply", BLOCKED_ROUTER_CASES)
def test_blocked_sentence_goes_to_the_model_whose_proposals_are_refused(code, said, reply):
    client = Scripted({"content": "Done!", "tool_calls": [
        {"function": {"name": "open_app", "arguments": {"name": "notepad"}}}]})
    send, lang = Sender(), load_language(code)
    r = handle_text(said, APPS, FOLDERS, 3, send, Brain(client, APPS, FOLDERS, lang=lang), lang)
    assert send.sent == [] and r.spoken == reply      # "Done!" is never spoken


def test_blocked_sentence_gets_the_fixed_reply_even_as_a_question():
    # The brain refuses any sentence with a blocked word, tool or not (fail closed).
    client = Scripted({"content": "Right-click the file and choose Delete.", "tool_calls": []})
    send = Sender()
    r = handle_text("how do I delete a file in Windows?", APPS, FOLDERS, 3, send,
                    Brain(client, APPS, FOLDERS))
    assert send.sent == [] and r.spoken == "I cannot do that yet."


def test_plain_commands_still_use_the_router():
    for code, said in [("en", "open notepad"), ("fr", "ouvre le bloc-notes"),
                       ("tr", "not defterini aç")]:
        send = Sender()
        r = handle_text(said, APPS, FOLDERS, 3, send, None, load_language(code))
        assert send.sent == [{"action": "open_app", "params": {"name": "notepad"}}], code
        assert r.source == "router"
