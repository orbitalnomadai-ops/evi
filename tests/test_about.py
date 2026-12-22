"""EVI describes itself (2026-12-22): fixed answers with the real settings, no model, no tool."""
import pytest

from core.about import answer, topic
from core.language import load_language
from voice.turn import handle_text

PACKS = {c: load_language(c) for c in ("en", "fr", "tr")}
EN, FR, TR = PACKS["en"], PACKS["fr"], PACKS["tr"]
CFG = {"voice": {"folders": {"documents": "~/Documents"}, "speaker_check": True,
                 "stop_hotkey": "ctrl+alt+s", "hotkey": "ctrl+alt+e"},
       "llm": {"mode": "local", "model": "qwen3.5:4b", "online_model": "claude-haiku-5-5",
               "monthly_cap_usd": 5.0},
       "tools": {"open_app": {"allowed": {"notepad": "notepad.exe", "calculator": "calc.exe"}},
                 "writing": {"folder": "~/Documents/EVI"}}}


@pytest.mark.parametrize("said, lang, expected", [
    ("Evi, what can you do?", EN, "abilities"), ("How do you work?", EN, "how"),
    ("How do you keep me safe?", EN, "safety"), ("Where are my notes?", EN, "notes"),
    ("Which apps can you open?", EN, "apps"), ("Are you online?", EN, "online"),
    ("How do I change my PIN?", EN, "pin"), ("What languages do you speak?", EN, "languages"),
    ("Que sais-tu faire ?", FR, "abilities"), ("Où sont mes notes ?", FR, "notes"),
    ("Neler yapabilirsin?", TR, "abilities"), ("Hangi uygulamaları açabilirsin?", TR, "apps"),
])
def test_topics(said, lang, expected):
    assert topic(said, lang) == expected


def test_other_sentences_are_not_about_evi():
    for said in ("what is the capital of France", "open notepad", "find my CV", "what time is it"):
        assert topic(said, EN) is None, said


def test_answers_use_the_real_settings():
    _, said = answer("which apps can you open", EN, CFG, PACKS)
    assert said.startswith("I can open and control notepad and calculator.")
    _, said = answer("where are my notes", EN, CFG, PACKS)
    assert "the EVI folder in Documents" in said
    _, said = answer("how do I change my PIN", EN, CFG, PACKS, pin_set=False)
    assert said.startswith("No PIN is set yet")
    _, said = answer("do you know my voice", EN, CFG, PACKS, voiceprint=False)
    assert said.startswith("The voice check is off.")     # on in the settings, but no voiceprint
    _, said = answer("are you online", EN, CFG, PACKS)
    assert "qwen3.5:4b" in said and "5 dollars" in said
    _, said = answer("neler yapabilirsin", TR, CFG, PACKS)
    assert said[0].isupper()


def test_every_answer_fills_in(tmp_path):
    for lang in PACKS.values():
        for name in lang.about["say"]:
            question = next(p for p in lang.about[name])
            found = answer(question, lang, CFG, PACKS, pin_set=True, voiceprint=True)
            assert found and found[0] == name and "{" not in found[1], (lang.code, name)


def test_in_a_turn_no_model_and_no_tool():
    sent = []

    class NoBrain:
        def reply(self, *a, **k):
            raise AssertionError("the model must not be asked")

    r = handle_text("Evi, what can you do?", ["notepad"], {}, 3, sent.append, NoBrain(), EN, PACKS)
    assert r.source == "about" and sent == []
