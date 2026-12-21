"""Owner's rule (2026-12-21): local by default; EVI asks before going online, and online lasts one
conversation. The passages are made-up TEST TEXT, never scripture."""
import json
from types import SimpleNamespace

from core.brain import Brain
from core.hybrid import HybridClient
from core.language import load_language
from voice.turn import handle_text

EN = load_language("en")
FR = load_language("fr")


class Model:
    """Answers every question with the same text, and counts calls."""

    def __init__(self, content, model="fake"):
        self.content, self.model, self.calls = content, model, 0

    def chat(self, messages, tools=None):
        self.calls += 1
        return {"message": {"content": self.content}}


def write_library(folder, code="en"):
    head = {"collection": "quran", "language": code, "translation": "Test Translation",
            "source": "Test.org", "version": "1.0"}
    rows = [{"ref": "90:1", "text": "TEST TEXT about fasting and patience."},
            {"ref": "90:2", "text": "TEST TEXT about charity."}]
    (folder / f"quran.{code}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in [head] + rows), encoding="utf-8")


def setup(folder, online="1", local="0", spend=None, cap=0.0, code="en"):
    write_library(folder, code)
    online_model, local_model = (Model(online, "claude") if online is not None else None,
                                 Model(local, "qwen"))
    hybrid = HybridClient(online_model, local_model, "local", spend, cap)
    lang = load_language(code)
    return Brain(hybrid, ["notepad"], {}, lang=lang), hybrid, online_model, local_model


QUESTION = "What does the Quran say about fasting?"


def turn(said, brain, lang=EN):
    return handle_text(said, ["notepad"], {}, 3, lambda r: {"status": "ok"}, brain, lang)


def test_local_model_finds_nothing_so_evi_asks(empty_scripture_library):
    brain, hybrid, online, _ = setup(empty_scripture_library)
    reply = brain.respond(QUESTION)
    assert reply.text == EN.reply("offer_online")
    assert online.calls == 0 and hybrid.mode == "local"      # nothing sent online yet
    assert brain.offering


def test_yes_goes_online_for_that_question(empty_scripture_library):
    brain, hybrid, online, _ = setup(empty_scripture_library)
    brain.respond(QUESTION)
    result = turn("Yes please", brain)
    assert result.spoken.startswith("TEST TEXT about fasting")
    assert online.calls == 1 and hybrid.mode == "auto"


def test_online_ends_with_the_conversation(empty_scripture_library):
    brain, hybrid, _, _ = setup(empty_scripture_library)
    brain.respond(QUESTION)
    turn("yes", brain)
    brain.forget()                                           # the conversation is over
    assert hybrid.mode == "local" and not brain.offering


def test_no_stays_offline(empty_scripture_library):
    brain, hybrid, online, _ = setup(empty_scripture_library)
    brain.respond(QUESTION)
    result = turn("No thanks", brain)
    assert result.spoken == f"{EN.reply('stay_local')} {EN.reply('religious')}"
    assert online.calls == 0 and hybrid.mode == "local"
    assert not result.ends_conversation


def test_another_question_drops_the_offer(empty_scripture_library):
    brain, hybrid, online, _ = setup(empty_scripture_library)
    brain.respond(QUESTION)
    turn("What is the capital of France?", brain)
    assert not brain.offering and online.calls == 0 and hybrid.mode == "local"


def test_yes_without_an_offer_is_just_a_sentence(empty_scripture_library):
    brain, hybrid, online, _ = setup(empty_scripture_library)
    turn("yes", brain)
    assert online.calls == 0 and hybrid.mode == "local"


def test_french_offer_and_answer(empty_scripture_library):
    brain, hybrid, online, _ = setup(empty_scripture_library, code="fr")
    write_library(empty_scripture_library, "fr")
    reply = brain.respond("Que dit le Coran sur le fasting ?")
    assert reply.text == FR.reply("offer_online")
    result = turn("Oui, vas-y", brain, FR)
    assert result.spoken.startswith("TEST TEXT") and online.calls == 1


def test_no_offer_without_claude(empty_scripture_library):
    brain, _, _, _ = setup(empty_scripture_library, online=None)
    assert brain.respond(QUESTION).text == EN.reply("religious")
    assert not brain.offering


def test_no_offer_when_nothing_was_found(empty_scripture_library):
    brain, _, online, _ = setup(empty_scripture_library)
    assert brain.respond("Is music haram?").text == EN.reply("religious")
    assert not brain.offering and online.calls == 0


def test_no_offer_over_the_monthly_limit(empty_scripture_library):
    spend = SimpleNamespace(this_month=lambda: SimpleNamespace(dollars=5.0))
    brain, _, _, _ = setup(empty_scripture_library, spend=spend, cap=5.0)
    assert brain.respond(QUESTION).text == EN.reply("religious")


def test_local_answer_needs_no_offer(empty_scripture_library):
    brain, _, online, _ = setup(empty_scripture_library, local="1")
    assert brain.respond(QUESTION).text.startswith("TEST TEXT about fasting")
    assert online.calls == 0 and not brain.offering


def test_go_online_by_voice_lasts_one_conversation(empty_scripture_library):
    brain, hybrid, _, _ = setup(empty_scripture_library)
    assert turn("Evi, go online", brain).spoken == EN.reply("use_online")
    assert hybrid.mode == "auto"
    brain.forget()
    assert hybrid.mode == "local"


def test_yes_with_a_blocked_word_is_not_an_answer(empty_scripture_library):
    brain, _, online, _ = setup(empty_scripture_library)
    brain.respond(QUESTION)
    turn("yes delete it", brain)
    assert online.calls == 0


def test_short_answers():
    assert EN.yes_or_no("Yes please") == "yes"
    assert EN.yes_or_no("Don't.") == "no"
    assert EN.yes_or_no("yes what does the quran say about prayer") is None
    assert FR.yes_or_no("D'accord") == "yes"
    assert load_language("tr").yes_or_no("Hayır") == "no"
