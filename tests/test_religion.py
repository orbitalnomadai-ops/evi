"""Religious-content rule (owner approved 2026-12-21): religious questions never reach the model;
EVI answers only from the owner's verified entries, otherwise "I do not know"."""
import pytest

from core.brain import Brain
from core.language import available_languages, load_language, words
from core.religion import Entry, find_entry, load_entries, parse_entries, religious_reply
from core.religion_eval import NORMAL, RELIGIOUS, check
from voice.turn import handle_text

PACKS = {code: load_language(code) for code in available_languages()}
EN, FR, TR = PACKS["en"], PACKS["fr"], PACKS["tr"]
APPS = ["notepad", "calculator", "explorer"]
FOLDERS = {"project": "C:/Dev/evi", "documents": "~/Documents"}


class NeverCalled:
    def chat(self, messages, tools=None):
        raise AssertionError("a religious question reached the language model")


class Scripted:
    def __init__(self, content):
        self.content, self.calls = content, []

    def chat(self, messages, tools=None):
        self.calls.append(messages)
        return {"message": {"content": self.content, "tool_calls": []}}


@pytest.mark.parametrize("code", sorted(RELIGIOUS))
def test_every_religious_sample_is_caught(code):
    missed, _ = check(code)
    assert missed == []


def test_known_costs_only():
    # Normal sentences that are caught on purpose (fail closed). A new one here needs a decision.
    caught = {code: [s for s, _ in check(code)[1]] for code in NORMAL}
    assert caught == {"en": [], "fr": [],
                      "tr": ["Pencerenin camı kırıldı.", "Duayen ne demek?"]}


def test_command_words_names_and_goodbyes_are_not_religious():
    for code, pack in PACKS.items():
        said = (list(pack.open_words) + list(pack.list_words) + list(pack.stats_words)
                + [pack.system_word] + list(pack.goodbye_phrases) + list(pack.switch_verbs))
        for names in list(pack.app_names.values()) + list(pack.folder_names.values()):
            said += list(names)
        assert [w for w in said if pack.religious_word(w)] == [], code
        for key in ("religious", "cannot", "not_understood", "goodbye", "welcome"):
            assert pack.religious_word(pack.reply(key)) is None, (code, key)


@pytest.mark.parametrize("pack, said", [
    (EN, "Is this food halal?"), (FR, "Que dit le Coran sur la patience ?"),
    (TR, "Akşam namazı saat kaçta?"),
])
def test_religious_question_never_reaches_the_model(pack, said):
    reply = Brain(NeverCalled(), APPS, FOLDERS, lang=pack).respond(said)
    assert reply.text == pack.reply("religious") and "no verified source" in reply.note


def test_model_answer_mentioning_religion_is_replaced():
    # "why?" has no religious word, but the model's answer does
    reply = Brain(Scripted("Because in Islam pork is forbidden."), APPS, FOLDERS).respond("why?")
    assert reply.text == "I do not know. Please ask a qualified scholar."
    assert "islam" in reply.note


def test_normal_chat_is_untouched():
    reply = Brain(Scripted("Ankara."), APPS, FOLDERS).respond("What is the capital of Turkey?")
    assert reply.text == "Ankara." and reply.note == ""


def test_religious_turns_stay_out_of_the_model_memory():
    client = Scripted("Fine.")
    brain = Brain(client, APPS, FOLDERS)
    brain.remember("Is this food halal?", "I do not know. Please ask a qualified scholar.")
    brain.remember("How are you?", "Fine.")
    brain.respond("And you?")
    sent = " ".join(m["content"] for m in client.calls[0])
    assert "halal" not in sent and "How are you?" in sent


def test_turn_without_model_also_follows_the_rule():
    sent = []
    r = handle_text("Kuran sabır hakkında ne diyor?", APPS, FOLDERS, 3, sent.append, None, TR)
    assert r.spoken == TR.reply("religious") and r.source == "religion" and sent == []


def test_turn_with_model_reports_the_rule():
    r = handle_text("Is music haram?", APPS, FOLDERS, 3, lambda req: {}, Brain(NeverCalled(), APPS, FOLDERS))
    assert r.spoken == "I do not know. Please ask a qualified scholar." and r.source == "religion"


def test_commands_and_goodbyes_still_come_first():
    sent = []
    handle_text("open notepad", APPS, FOLDERS, 3, lambda req: sent.append(req) or {"executed": True,
                "result": {"opened": "notepad"}}, Brain(NeverCalled(), APPS, FOLDERS))
    assert sent == [{"action": "open_app", "params": {"name": "notepad"}}]
    r = handle_text("Thanks, God bless.", APPS, FOLDERS, 3, sent.append, Brain(NeverCalled(), APPS, FOLDERS))
    assert r.source == "goodbye"


# ---- verified entries (the owner writes them; the shipped files are empty on purpose) ----
ENTRY = Entry(("ramadan", "fasting", "obligatory"), "Test answer.", "Test source 1:1")


def test_shipped_source_files_are_empty():
    assert all(load_entries(code) == () for code in PACKS)


def test_entry_is_read_word_for_word_with_its_source():
    r = religious_reply("Is fasting in Ramadan obligatory?", EN, [ENTRY])
    assert r.spoken == "Test answer. Source: Test source 1:1." and "verified entry" in r.note
    r = religious_reply("When is Ramadan?", EN, [ENTRY])          # not every entry word said
    assert r.spoken == "I do not know. Please ask a qualified scholar."


def test_most_specific_entry_wins():
    general = Entry(("ramadan",), "General.", "S")
    assert find_entry("Is fasting in Ramadan obligatory?", [general, ENTRY]) is ENTRY
    assert find_entry("When is Ramadan?", [general, ENTRY]) is general


def test_entries_must_be_complete():
    data = {"entry": [{"words": ["ramadan"], "answer": "A.", "source": ""}]}
    with pytest.raises(ValueError, match="no source"):
        parse_entries(data)
    assert parse_entries({"entry": [{"words": ["Ramazan"], "answer": " A. ", "source": "S"}]})[0] \
        == Entry(tuple(words("Ramazan")), "A.", "S")
