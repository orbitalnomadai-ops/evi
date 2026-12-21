import json

from core.brain import (Brain, BrainReply, build_tools, clean_for_speech,
                        proposals_to_requests)

APPS = ["notepad", "calculator"]
FOLDERS = {"project": "C:/Dev/evi", "documents": "~/Documents"}


def call(tool, **args):
    return {"function": {"name": tool, "arguments": args}}


class FakeClient:
    def __init__(self, message):
        self.message, self.seen = message, []

    def chat(self, messages, tools=None):
        self.seen.append((messages, tools))
        return {"message": self.message}


def test_tools_offer_only_allowed_choices():
    tools = {t["function"]["name"]: t["function"] for t in build_tools(APPS, FOLDERS)}
    assert tools["open_app"]["parameters"]["properties"]["name"]["enum"] == APPS
    assert tools["list_folder"]["parameters"]["properties"]["folder"]["enum"] == list(FOLDERS)
    assert set(tools) == {"open_app", "list_folder", "system_stats", "switch_to_app",
                          "window_size", "close_app", "media", "volume", "press_button"}
    assert "type_text" not in tools        # typing only through the exact "type ..." command


def test_valid_proposals_become_hub_requests():
    calls = [call("open_app", name="Notepad"), call("list_folder", folder="documents"),
             call("system_stats")]
    reqs, rejected = proposals_to_requests(calls, APPS, FOLDERS)
    assert reqs == [{"action": "open_app", "params": {"name": "notepad"}},
                    {"action": "list_folder", "params": {"path": "~/Documents"}},
                    {"action": "system_stats", "params": {}}]
    assert rejected == []


def test_model_cannot_open_an_app_that_is_not_allowed():
    reqs, rejected = proposals_to_requests([call("open_app", name="powershell")], APPS, FOLDERS)
    assert reqs == [] and "not an allowed app" in rejected[0]


def test_model_cannot_choose_its_own_path():
    reqs, rejected = proposals_to_requests(
        [call("list_folder", folder="C:/Windows/System32")], APPS, FOLDERS)
    assert reqs == [] and rejected


def test_unknown_and_dangerous_tools_are_rejected():
    reqs, rejected = proposals_to_requests([call("delete_file", path="x"),
                                            call("run_command", cmd="format c:")], APPS, FOLDERS)
    assert reqs == [] and len(rejected) == 2


def test_arguments_given_as_json_text_are_accepted():
    c = {"function": {"name": "open_app", "arguments": json.dumps({"name": "calculator"})}}
    assert proposals_to_requests([c], APPS, FOLDERS)[0] == [
        {"action": "open_app", "params": {"name": "calculator"}}]


def test_broken_arguments_are_rejected_not_crashed():
    c = {"function": {"name": "open_app", "arguments": "{not json"}}
    assert proposals_to_requests([c], APPS, FOLDERS) == ([], ["open_app: unreadable arguments"])
    assert proposals_to_requests([None, {}, {"function": None}], APPS, FOLDERS)[0] == []


def test_repeats_are_ignored_and_limit_is_enforced():
    reqs, _ = proposals_to_requests([call("system_stats")] * 3, APPS, FOLDERS)
    assert len(reqs) == 1
    many = [call("open_app", name="notepad"), call("open_app", name="calculator"),
            call("system_stats"), call("list_folder", folder="project")]
    reqs, rejected = proposals_to_requests(many, APPS, FOLDERS, limit=3)
    assert len(reqs) == 3 and "1 extra" in rejected[0]


def test_speech_cleaning():
    assert clean_for_speech("<think>plan</think>**Hello**\n\nthere # you") == "Hello there you"
    assert clean_for_speech("Answer. <think>unfinished") == "Answer."
    assert clean_for_speech(None) == ""


def test_brain_reply_with_tool_call():
    client = FakeClient({"content": "", "tool_calls": [call("open_app", name="notepad")]})
    reply = Brain(client, APPS, FOLDERS).respond("open notepad")
    assert isinstance(reply, BrainReply)
    assert reply.requests == [{"action": "open_app", "params": {"name": "notepad"}}]
    messages, tools = client.seen[0]
    assert messages[0]["role"] == "system" and messages[-1]["content"] == "open notepad"
    assert tools


def test_brain_plain_answer_has_no_requests():
    reply = Brain(FakeClient({"content": "Paris."}), APPS, FOLDERS).respond("capital of France")
    assert reply.text == "Paris." and reply.requests == []


def test_history_is_kept_in_whole_turns_and_trimmed():
    client = FakeClient({"content": "ok"})
    brain = Brain(client, APPS, FOLDERS, max_history_messages=4)
    for i in range(5):
        brain.remember(f"q{i}", f"a{i}")
    brain.respond("now")
    sent = client.seen[0][0]
    assert [m["content"] for m in sent[1:]] == ["q3", "a3", "q4", "a4", "now"]
    brain.forget()
    brain.respond("again")
    assert len(client.seen[1][0]) == 2          # system + the new question only


def test_zero_history_keeps_nothing():
    client = FakeClient({"content": "ok"})
    brain = Brain(client, APPS, FOLDERS, max_history_messages=0)
    brain.remember("q", "a")
    brain.respond("x")
    assert len(client.seen[0][0]) == 2


# ---- evaluation helpers ----
from core.llm_eval import build_cases, requests_match  # noqa: E402


def test_eval_cases_use_only_allowed_actions_and_are_well_formed():
    cases = build_cases({"project": "C:/Dev/evi", "documents": "~/Documents"})
    assert len(cases) >= 15
    for said, expected in cases:
        assert said and isinstance(expected, list)
        for r in expected:
            assert r["action"] in {"open_app", "list_folder", "system_stats", "switch_to_app",
                                   "window_size", "media", "volume"}
    for code in ("en", "fr", "tr"):              # every language has every sentence
        assert len(build_cases({"project": "x", "documents": "y"}, code)) == len(cases)


def test_requests_match_ignores_order_but_not_content():
    a = {"action": "open_app", "params": {"name": "notepad"}}
    b = {"action": "system_stats", "params": {}}
    assert requests_match([a, b], [b, a])
    assert not requests_match([a], [a, b])
    assert not requests_match([a], [{"action": "open_app", "params": {"name": "calculator"}}])
    assert requests_match([], [])

# ---- slow first load (2026-12-21: Ollama took over 2 minutes after the laptop started) ----
def test_timeout_is_reported_as_llm_timeout():
    import httpx
    import pytest
    from core.llm import LLMError, LLMTimeout, OllamaClient

    class Slow:
        def post(self, *a, **k):
            raise httpx.ReadTimeout("timed out")

    class Down:
        def post(self, *a, **k):
            raise httpx.ConnectError("refused")

    with pytest.raises(LLMTimeout):
        OllamaClient("m", client=Slow()).chat([])
    with pytest.raises(LLMError) as e:
        OllamaClient("m", client=Down()).chat([])
    assert not isinstance(e.value, LLMTimeout)


def test_assistant_keeps_a_slow_model_but_drops_a_missing_one(monkeypatch):
    import httpx
    from voice.assistant import load_brain

    cfg = {"llm": {"model": "m"}, "voice": {}}
    for error, kept in [(httpx.ReadTimeout("timed out"), True), (httpx.ConnectError("refused"), False)]:
        class Client:
            def __init__(self, *a, **k):
                pass

            def post(self, *a, **k):
                raise error
        monkeypatch.setattr(httpx, "Client", Client)
        assert (load_brain(cfg, ["notepad"], {}) is not None) == kept
