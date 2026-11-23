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