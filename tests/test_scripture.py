"""Quoting the Quran and Sahih hadith. The passages here are made-up TEST TEXT, never scripture."""
import json

import pytest

from core.brain import Brain
from core.language import load_language
from core.religion import religious_reply
from core.scripture import (ALLOWED, Library, Passage, load_library, model_picker, parse_file,
                            parse_pick, quote)

EN = load_language("en")


def head(collection="quran", **extra):
    return json.dumps({"collection": collection, "language": "en", "translation": "Test Translation",
                       "source": "Test.org", "version": "1.0", **extra})


def line(ref, text):
    return json.dumps({"ref": ref, "text": text})


TEST_FILE = [head(), line("90:1", "TEST TEXT one about fasting in the month of patience."),
             line("90:2", "TEST TEXT two about charity given to the poor."),
             line("90:3", "TEST TEXT three about travel and rest.")]
HADITH_FILE = [head("bukhari"), line("7001", "TEST TEXT four about fasting and patience on a journey.")]


def library():
    return Library(parse_file(TEST_FILE, "quran.en.jsonl") + parse_file(HADITH_FILE, "bukhari.en.jsonl"))


def fixed_picker(numbers):
    return lambda question, candidates: numbers


class Scripted:
    """A model that answers the picking question with fixed text, and records what it saw."""

    def __init__(self, content):
        self.content, self.seen = content, []

    def chat(self, messages, tools=None):
        self.seen.append(messages)
        return {"message": {"content": self.content}}


# ---- only the approved collections ----------------------------------------------------------

def test_only_quran_bukhari_and_muslim_are_allowed():
    assert set(ALLOWED) == {"quran", "bukhari", "muslim", "agreed"}


@pytest.mark.parametrize("collection", ["tirmidhi", "abudawud", "ibnmajah", "nasai", "", None])
def test_other_collections_are_refused(collection):
    with pytest.raises(ValueError):
        parse_file([head(collection), line("1", "TEST TEXT")])


def test_a_file_must_say_where_it_comes_from():
    bare = json.dumps({"collection": "quran", "language": "en"})
    with pytest.raises(ValueError):
        parse_file([bare, line("1:1", "TEST TEXT")])


def test_a_refused_file_in_the_folder_stops_loading(empty_scripture_library):
    (empty_scripture_library / "tirmidhi.en.jsonl").write_text(
        "\n".join([head("tirmidhi"), line("1", "TEST TEXT")]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_library("en", empty_scripture_library)


def test_library_loads_per_language(empty_scripture_library):
    (empty_scripture_library / "quran.en.jsonl").write_text("\n".join(TEST_FILE), encoding="utf-8")
    assert len(load_library("en", empty_scripture_library)) == 3
    assert len(load_library("fr", empty_scripture_library)) == 0


# ---- search -------------------------------------------------------------------------------------

def test_search_finds_the_matching_passages_first():
    found = library().search("What is said about fasting and patience?", lang=EN)
    assert [p.ref for p in found[:2]] == ["7001", "90:1"] or [p.ref for p in found[:2]] == ["90:1", "7001"]
    assert all(p.ref != "90:3" for p in found)


def test_search_finds_nothing_for_unrelated_words():
    assert library().search("quantum computers", lang=EN) == []


def test_reference_names_collection_translation_and_source():
    p = Passage("muslim", "1151", "TEST TEXT", "Test Translation", "Test.org 1.0")
    assert p.reference() == "Sahih Muslim (1151), Test Translation (Test.org 1.0)"
    q = Passage("quran", "90:1", "TEST TEXT", "Test Translation", "Test.org 1.0")
    assert q.reference() == "Quran 90:1, Test Translation (Test.org 1.0)"


# ---- the model only picks numbers ----------------------------------------------------------------

@pytest.mark.parametrize("reply, picked", [
    ("2", [1]), ("2, 1", [1, 0]), ("0", []), ("9", []), ("1, 1, 2, 3", [0, 1]),
    ("Passage 2 explains that fasting...", [1]), ("", []), ("none", [])])
def test_parse_pick(reply, picked):
    assert parse_pick(reply, 3) == picked


def test_the_spoken_answer_is_the_passage_never_the_models_words():
    client = Scripted("1 -- and here is my own opinion about fasting")
    spoken, note = quote("Tell me about fasting in the Quran", EN, library(), model_picker(client))
    assert "my own opinion" not in spoken
    assert "TEST TEXT" in spoken and "Source:" in spoken
    assert "quoted word for word" in note


def test_the_passage_is_read_unchanged():
    spoken, _ = quote("fasting patience month", EN, library(), fixed_picker([0]))
    first = library().search("fasting patience month")[0]
    assert spoken.startswith(first.text)


def test_the_model_sees_no_tools_and_a_numbers_only_task():
    client = Scripted("0")
    quote("fasting in the Quran", EN, library(), model_picker(client))
    (messages,) = client.seen
    assert "only the numbers" in messages[0]["content"]


def test_nothing_picked_means_no_quote():
    assert quote("fasting in the Quran", EN, library(), fixed_picker([])) is None


def test_a_broken_model_means_no_quote():
    def broken(question, candidates):
        raise RuntimeError("offline")
    assert quote("fasting in the Quran", EN, library(), broken) is None


def test_at_most_two_passages():
    assert parse_pick("1, 2, 3", 3) == [0, 1]


def test_ruling_questions_get_the_scholar_sentence():
    spoken, _ = quote("Is fasting on a journey halal?", EN, library(), fixed_picker([0]))
    assert spoken.endswith(EN.reply("ruling_note"))
    spoken, _ = quote("What does the Quran say about fasting?", EN, library(), fixed_picker([0]))
    assert EN.reply("ruling_note") not in spoken


@pytest.mark.parametrize("code, said", [("fr", "Le jeûne en voyage est-il permis ?"),
                                        ("tr", "Yolculukta oruç tutmak caiz mi?")])
def test_ruling_words_in_french_and_turkish(code, said):
    from core.scripture import is_ruling_question
    assert is_ruling_question(said, load_language(code))


# ---- the whole rule: entries, then quotes, then "I do not know" -------------------------------------

def test_owner_entries_come_before_quotes():
    from core.religion import Entry
    entry = Entry(("fasting",), "The owner's verified answer.", "Owner's book")
    reply = religious_reply("Tell me about fasting in the Quran", EN, entries=[entry],
                            library=library(), picker=fixed_picker([0]))
    assert reply.spoken.startswith("The owner's verified answer.")


def test_nothing_found_still_means_i_do_not_know():
    reply = religious_reply("Is music haram?", EN, entries=[], library=library(),
                            picker=fixed_picker([0]))
    assert reply.spoken == EN.reply("religious")


def test_without_a_picker_no_quotes_are_used():
    reply = religious_reply("Tell me about fasting in the Quran", EN, entries=[], library=library())
    assert reply.spoken == EN.reply("religious")


def test_brain_quotes_from_the_library(empty_scripture_library):
    (empty_scripture_library / "quran.en.jsonl").write_text("\n".join(TEST_FILE), encoding="utf-8")
    client = Scripted("1")
    reply = Brain(client, ["notepad"], {}).respond("What does the Quran say about fasting?")
    assert reply.text.startswith("TEST TEXT one")
    assert reply.requests == []
    assert "Quran 90:1" in reply.note


def test_brain_with_an_empty_library_never_asks_the_model():
    client = Scripted("1")
    reply = Brain(client, ["notepad"], {}).respond("What does the Quran say about fasting?")
    assert client.seen == []
    assert reply.text == EN.reply("religious")


def test_question_words_alone_find_nothing():
    """'What does the Quran say about ...' must not match verses full of 'say' and 'about'."""
    assert library().search("What does the Quran say about it?", lang=EN) == []


def test_common_words_are_not_topics():
    passages = [Passage("quran", f"1:{i}", f"TEST TEXT say verse {i}" + (" fasting" if i == 7 else ""),
                        "T", "S") for i in range(1, 60)]
    lib = Library(passages)
    assert lib.topic_stems("say fasting", EN) == {"fasti"}


def test_spoken_text_drops_footnote_marks_and_leading_numbers():
    p = Passage("quran", "1:1", "185. In the name of Allah,[2] the Merciful", "T", "S")
    assert p.spoken() == "In the name of Allah, the Merciful"
    assert p.text.startswith("185.")             # stored unchanged


def test_import_keeps_only_sahih_bukhari_and_muslim():
    from core.scripture_import import classify
    assert classify({"grade_ar": "صحيح", "attribution_ar": "رواه مسلم"}) == "muslim"
    assert classify({"grade_ar": "صحيح", "attribution_ar": "رواه البخاري"}) == "bukhari"
    assert classify({"grade_ar": "صحيح", "attribution_ar": "متفق عليه"}) == "agreed"
    assert classify({"grade_ar": "صحيح", "attribution_ar": "رواه أبو داود"}) is None
    assert classify({"grade_ar": "حسن", "attribution_ar": "رواه الترمذي"}) is None
    assert classify({"grade_ar": "صحيح", "attribution_ar": "رواه مسلم وأبو داود"}) is None
    assert classify({"grade_ar": "ضعيف", "attribution_ar": "رواه مسلم"}) is None
