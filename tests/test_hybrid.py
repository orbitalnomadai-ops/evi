"""Online brain (Claude) and offline fallback: no network, fake clients only."""
from types import SimpleNamespace as NS

import pytest

from core.brain import Brain
from core.hybrid import HybridClient
from core.language import available_languages, load_language, words
from core.llm import ClaudeClient, LLMError, LLMOffline
from core.spend import SpendLog, answer_cost
from voice.turn import handle_text

APPS = ["notepad", "calculator"]
FOLDERS = {"documents": "C:/Users/me/Documents"}
OPEN_TOOL = [{"type": "function", "function": {
    "name": "open_app", "description": "Open an app",
    "parameters": {"type": "object", "properties": {"name": {"type": "string"}},
                   "required": ["name"]}}}]


# ---- fakes ---------------------------------------------------------------------------------

class APIConnectionError(Exception):
    """Same name as the SDK's error, so ClaudeClient maps it to 'offline'."""


class FakeSDK:
    """Stands in for anthropic.Anthropic(): records the request, returns a fixed answer."""

    def __init__(self, content=(), stop_reason="end_turn", error=None):
        self.calls = []
        self._content, self._stop, self._error = list(content), stop_reason, error
        self.messages = NS(create=self._create)
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return NS(content=self._content, stop_reason=self._stop,
                  usage=NS(input_tokens=1000, output_tokens=100,
                           cache_creation_input_tokens=0, cache_read_input_tokens=0))


def text(t):
    return NS(type="text", text=t)


def tool(tool_name, **args):
    return NS(type="tool_use", name=tool_name, input=args)


class Fixed:
    """A chat client that always says the same thing, or fails."""

    def __init__(self, content="", calls=(), error=None, model="fake"):
        self.model, self.used, self._error = model, 0, error
        self._reply = {"message": {"content": content, "tool_calls": list(calls)}}

    def chat(self, messages, tools=None):
        self.used += 1
        if self._error:
            raise self._error
        return self._reply


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


# ---- ClaudeClient ---------------------------------------------------------------------------

def test_claude_answer_has_the_local_model_shape():
    sdk = FakeSDK([text("Opening it."), tool("open_app", name="notepad")])
    reply = ClaudeClient("claude-haiku-5-5", client=sdk).chat(
        [{"role": "system", "content": "rules"}, {"role": "user", "content": "open notepad"}],
        OPEN_TOOL)
    assert reply == {"message": {"content": "Opening it.", "tool_calls": [
        {"function": {"name": "open_app", "arguments": {"name": "notepad"}}}]}}


def test_claude_request_moves_the_system_prompt_and_makes_tools_strict():
    sdk = FakeSDK([text("hi")])
    ClaudeClient("claude-haiku-5-5", client=sdk).chat(
        [{"role": "system", "content": "rules"}, {"role": "user", "content": "hello"}], OPEN_TOOL)
    call = sdk.calls[0]
    assert call["system"] == "rules"
    assert call["messages"] == [{"role": "user", "content": "hello"}]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"] == {"effort": "low"}
    (t,) = call["tools"]
    assert t["name"] == "open_app" and t["strict"] is True
    assert t["input_schema"]["additionalProperties"] is False
    assert "temperature" not in call          # current models reject sampling settings


def test_sonnet_gets_the_refusal_fallback_and_haiku_does_not():
    sdk = FakeSDK([text("hi")])
    ClaudeClient("claude-sonnet-5-5", client=sdk).chat([{"role": "user", "content": "hi"}])
    assert sdk.calls[0]["fallbacks"] == "default"
    sdk = FakeSDK([text("hi")])
    ClaudeClient("claude-haiku-5-5", client=sdk).chat([{"role": "user", "content": "hi"}])
    assert "fallbacks" not in sdk.calls[0]


def test_a_refusal_proposes_nothing():
    sdk = FakeSDK([tool("open_app", name="notepad")], stop_reason="refusal")
    reply = ClaudeClient(client=sdk).chat([{"role": "user", "content": "x"}], OPEN_TOOL)
    assert reply["message"]["tool_calls"] == []


def test_no_connection_is_reported_as_offline():
    sdk = FakeSDK(error=APIConnectionError("no route"))
    with pytest.raises(LLMOffline):
        ClaudeClient(client=sdk).chat([{"role": "user", "content": "x"}])


def test_every_answer_is_counted():
    seen = []
    sdk = FakeSDK([text("hi")])
    ClaudeClient("claude-haiku-5-5", client=sdk, on_usage=lambda m, u: seen.append(m)).chat(
        [{"role": "user", "content": "hi"}])
    assert seen == ["claude-haiku-5-5"]


# ---- the safety checks still decide (the model only proposes) --------------------------------

def test_claude_cannot_open_an_app_that_was_not_asked_for():
    sdk = FakeSDK([tool("open_app", name="calculator")])
    brain = Brain(ClaudeClient(client=sdk), APPS, FOLDERS)
    reply = brain.respond("open notepad")
    assert reply.requests == []
    assert reply.rejected


def test_claude_never_sees_a_religious_question():
    sdk = FakeSDK([text("anything")])
    reply = Brain(ClaudeClient(client=sdk), APPS, FOLDERS).respond("Is music haram?")
    assert sdk.calls == []
    assert reply.text == load_language("en").reply("religious")


# ---- spending ---------------------------------------------------------------------------------

def test_answer_cost_uses_the_price_list():
    usage = NS(input_tokens=1_000_000, output_tokens=1_000_000)
    assert answer_cost("claude-haiku-5-5", usage) == pytest.approx(0.60)
    assert answer_cost("claude-sonnet-5-5", usage) == pytest.approx(12.0)


def test_spend_log_adds_up_per_month(tmp_path):
    log = SpendLog(tmp_path / "spend.json")
    usage = NS(input_tokens=1500, output_tokens=300)
    log.record("claude-haiku-5-5", usage)
    log.record("claude-haiku-5-5", usage)
    total = log.this_month()
    assert total.answers == 2
    assert total.dollars == pytest.approx(2 * (1500 * 0.10 + 300 * 0.50) / 1_000_000)


@pytest.mark.parametrize("code, amount, said", [
    ("en", 0.0, "0 cents"), ("en", 0.37, "37 cents"), ("en", 5.0, "5 dollars"),
    ("fr", 1.25, "1,25 dollars"), ("tr", 0.5, "50 sent")])
def test_money_is_said_in_each_language(code, amount, said):
    assert load_language(code).money(amount) == said


# ---- online, offline, back online -------------------------------------------------------------

def test_auto_uses_claude_when_it_works():
    online, local = Fixed("online"), Fixed("local")
    hybrid = HybridClient(online, local)
    assert hybrid.chat([])["message"]["content"] == "online"
    assert hybrid.state == "online" and local.used == 0
    assert hybrid.take_change() is None           # the first answer is not a switch


def test_going_offline_and_back_is_announced_once():
    clock = Clock()
    online, local = Fixed("online"), Fixed("local")
    hybrid = HybridClient(online, local, clock=clock)
    hybrid.chat([])
    online._error = LLMOffline("no internet")
    assert hybrid.chat([])["message"]["content"] == "local"
    assert hybrid.take_change() == "offline"
    assert hybrid.take_change() is None
    online._error = None
    hybrid.chat([])                               # too soon: stays local without trying
    assert online.used == 2 and hybrid.state == "offline"
    clock.now = 61
    hybrid.chat([])
    assert hybrid.state == "online" and hybrid.take_change() == "online"


def test_local_mode_never_goes_online():
    online, local = Fixed("online"), Fixed("local")
    hybrid = HybridClient(online, local, mode="local")
    hybrid.chat([])
    assert online.used == 0 and hybrid.state == "offline"


def test_online_mode_does_not_fall_back():
    hybrid = HybridClient(Fixed(error=LLMOffline("down")), Fixed("local"), mode="online")
    with pytest.raises(LLMError):
        hybrid.chat([])


def test_the_monthly_limit_switches_to_the_local_model(tmp_path):
    log = SpendLog(tmp_path / "spend.json")
    online, local = Fixed("online"), Fixed("local")
    hybrid = HybridClient(online, local, spend=log, cap=0.001)
    hybrid.chat([])
    assert hybrid.state == "online"
    log.record("claude-sonnet-5-5", NS(input_tokens=1000, output_tokens=1000))
    assert hybrid.chat([])["message"]["content"] == "local"
    assert hybrid.take_change() == "cap"
    hybrid.chat([])
    assert hybrid.take_change() is None           # said once, not every turn
    assert online.used == 1


# ---- spoken commands --------------------------------------------------------------------------

@pytest.mark.parametrize("code, said, command", [
    ("en", "Evi, go offline.", "offline"),
    ("en", "Go online.", "online"),
    ("en", "How much did I spend this month?", "spend"),
    ("fr", "Reste hors ligne.", "offline"),
    ("fr", "Va en ligne.", "online"),
    ("fr", "Combien ai-je dépensé ?", "spend"),
    ("tr", "Çevrimdışı ol.", "offline"),
    ("tr", "Çevrimiçi ol.", "online"),
    ("tr", "Ne kadar harcadım?", "spend"),
])
def test_connection_commands(code, said, command):
    assert load_language(code).connection_command(said) == command


@pytest.mark.parametrize("said", ["Open notepad", "Is the online shop open today?",
                                  "Tell me a long story about a robot who wanted to go offline forever"])
def test_other_sentences_are_not_connection_commands(said):
    assert load_language("en").connection_command(said) is None


@pytest.mark.parametrize("code", available_languages())
def test_connection_phrases_are_not_blocked_or_religious(code):
    lang = load_language(code)
    for phrases in lang.connection.values():
        for phrase in phrases:
            assert not any(lang.is_blocked(w) or lang.near_blocked(w) for w in words(phrase)), phrase
            assert lang.religious_word(phrase) is None, phrase


def _turn(said, brain, code="en"):
    return handle_text(said, APPS, FOLDERS, 3, lambda *a: {"status": "ok"}, brain, load_language(code))


def test_go_offline_by_voice():
    hybrid = HybridClient(Fixed("online"), Fixed("local"))
    brain = Brain(hybrid, APPS, FOLDERS)
    result = _turn("Evi, go offline", brain)
    assert result.spoken == load_language("en").reply("use_offline")
    assert hybrid.mode == "local"
    _turn("tell me a joke", brain)
    assert hybrid.online.used == 0
    _turn("go online", brain)
    assert hybrid.mode == "auto"


def test_spending_question_by_voice(tmp_path):
    log = SpendLog(tmp_path / "spend.json")
    log.record("claude-haiku-5-5", NS(input_tokens=1_000_000, output_tokens=0))
    brain = Brain(HybridClient(Fixed(), Fixed(), spend=log, cap=5.0), APPS, FOLDERS)
    said = _turn("How much did I spend?", brain).spoken
    assert said == "This month Claude cost 10 cents for 1 answers. The limit is 5 dollars."


def test_a_blocked_word_stops_a_connection_command():
    hybrid = HybridClient(Fixed("online"), Fixed("local"))
    result = _turn("go offline and delete my files", Brain(hybrid, APPS, FOLDERS))
    assert hybrid.mode == "auto"
    assert result.source != "connection"


def test_without_claude_evi_says_so():
    brain = Brain(HybridClient(None, Fixed("local"), mode="local"), APPS, FOLDERS)
    assert _turn("go online", brain).spoken == load_language("en").reply("no_online")


def test_the_switch_is_spoken_before_the_answer():
    clock = Clock()
    online, local = Fixed("Hello from Claude."), Fixed("Hello from here.")
    brain = Brain(HybridClient(online, local, clock=clock), APPS, FOLDERS)
    _turn("hello", brain)
    online._error = LLMOffline("no internet")
    result = _turn("hello again", brain)
    assert result.spoken.startswith(load_language("en").reply("went_offline"))
    assert result.spoken.endswith("Hello from here.")


def test_local_mode_keeps_claude_ready_for_go_online(monkeypatch):
    """Owner's rule (2026-12-21): local by default, online only when asked."""
    import core.llm
    from core.hybrid import make_client

    class FakeClaude:
        def __init__(self, *a, **k):
            pass
    monkeypatch.setattr(core.llm, "ClaudeClient", FakeClaude)
    client = make_client({"model": "qwen3.5:4b", "mode": "local"}, log=lambda *a: None)
    assert client.mode == "local" and client.online is not None
    client.set_mode("auto")
    assert client.mode == "auto"


def test_local_mode_without_claude_stays_quiet(monkeypatch):
    import core.llm
    from core.hybrid import make_client

    def missing(*a, **k):
        raise core.llm.LLMError("not installed")
    monkeypatch.setattr(core.llm, "ClaudeClient", missing)
    said = []
    client = make_client({"model": "qwen3.5:4b", "mode": "local"}, log=said.append)
    assert client.mode == "local" and client.online is None and said == []


def test_a_failed_go_online_is_announced():
    """2026-12-22: "go online", then Claude failed (no key) and the local model answered
    without a word, so EVI seemed to be online."""
    online, local = Fixed("Hello from Claude."), Fixed("Hello from here.")
    hybrid = HybridClient(online, local, mode="local")
    brain = Brain(hybrid, APPS, FOLDERS)
    hybrid.set_mode("auto")
    online._error = LLMError("Could not resolve authentication method")
    result = _turn("hello", brain)
    assert result.spoken.startswith(load_language("en").reply("went_offline"))
    assert any("Could not resolve authentication" in line for line in result.lines)


def test_a_working_go_online_is_not_announced_twice():
    online, local = Fixed("Hello from Claude."), Fixed("Hello from here.")
    hybrid = HybridClient(online, local, mode="local")
    brain = Brain(hybrid, APPS, FOLDERS)
    hybrid.set_mode("auto")
    assert _turn("hello", brain).spoken == "Hello from Claude."


def test_claude_credentials_are_checked_at_start(tmp_path):
    from core.llm import has_claude_credentials
    assert not has_claude_credentials({}, home=tmp_path)
    assert has_claude_credentials({"ANTHROPIC_API_KEY": "x"}, home=tmp_path)
    (tmp_path / ".config" / "anthropic").mkdir(parents=True)        # `ant auth login`
    assert has_claude_credentials({}, home=tmp_path)


def test_no_key_means_go_online_says_claude_is_not_set_up(monkeypatch, tmp_path):
    import core.llm
    from core.hybrid import make_client
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_PROFILE", raising=False)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path / "none"))
    client = make_client({"model": "qwen3.5:4b", "mode": "local"}, log=lambda *a: None)
    assert client.online is None
    brain = Brain(client, APPS, FOLDERS)
    assert _turn("go online", brain).spoken == load_language("en").reply("no_online")


@pytest.mark.parametrize("said", ["How much did I spent", "how much did I spend?",
                                  "Evi, how much have I spent", "how much I spent"])
def test_spend_question_as_typed(said):
    assert load_language("en").connection_command(said) == "spend"
