"""Switching language by voice: "Evi, speak French" / "parle anglais" / "Türkçe konuş"."""
import pytest

from core.language import available_languages, find_switch, load_language
from voice.turn import handle_text

PACKS = {code: load_language(code) for code in available_languages()}
EN, FR, TR = PACKS["en"], PACKS["fr"], PACKS["tr"]
APPS, FOLDERS = ["notepad", "calculator"], {"documents": "~/Documents"}


@pytest.mark.parametrize("said, target", [
    ("Speak French.", "fr"), ("Evi, switch to Turkish", "tr"), ("speak english please", "en"),
    ("Parle anglais.", "en"), ("Evi, passe en turc", "tr"), ("Passe à l'anglais", "en"),
    ("Parlez français", "fr"), ("parle francais", "fr"),          # accents optional
    ("İngilizce konuş", "en"), ("Evi, Fransızca konuş", "fr"), ("Türkçeye geç", "tr"),
    ("turkce konus", "tr"),
    # what Whisper really heard in the owner's first microphone test (2026-12-14)
    ("AV, speak French.", "fr"), ("Par le turc.", "tr"), ("Et vie par le turc.", "tr"),
    ("Et vous parlez du turc.", "tr"), ("English recognition.", "en"),
    ("Et vous parlez français.", "fr"),
    # a name alone in a very short sentence
    ("English!", "en"), ("Français, Evi.", "fr"), ("İngilizceye geçelim", "en"),
    # French phrases said while Whisper listened in English (owner's second test, 2026-12-14)
    ("Evie, me parle France.", "fr"), ("Parle France.", "fr"), ("Parle Turk", "tr"),
    ("English to Konush.", "en"),
    # French phrases said while Whisper listened in Turkish (owner's third test, 2026-12-21)
    ("Parle França", "fr"), ("Parla Angle", "en"),
])
def test_switch_phrases_in_every_language(said, target):
    assert find_switch(said, PACKS.values()) == target


@pytest.mark.parametrize("said", [
    "Speak Fange.",                 # the name itself was misheard: cannot be recovered
    "Parle à Mangle.",
    "For LeFrance.", "Barley Chirk.", "Parliu-Chirka", "Parlechirik",
])
def test_misheard_language_names_are_not_guessed(said):
    assert find_switch(said, PACKS.values()) is None


@pytest.mark.parametrize("said", [
    "What is the capital of France?",
    "How do you say bread when you speak French to a baker?",   # long: a question
    "Ouvre la calculatrice",
    "Türkiye'nin başkenti neresi?",
    "What is French for cat?",                      # a name, but no verb and 5 words
    "Parle-moi de la Turquie",                      # Turquie is not "turc"
    "Speak slowly please",                          # a verb, but no language
    "Speak about Turkey",                           # "Turk" counts only as a whole word
    "What is the capital of Turkey?",
    "Is France big?",                               # a name, but no verb and 3 words
    "What is the angle?",                           # "angle" counts only with a verb
    "Parlamento nerede?",                           # "parla" inside a word, but no language
    "",
])
def test_not_a_switch(said):
    assert find_switch(said, PACKS.values()) is None


def test_every_pack_can_switch_to_every_language():
    for pack in PACKS.values():
        assert set(pack.switch_names) == set(PACKS), pack.code
        assert pack.switch_verbs, pack.code
        assert pack.reply("switched")


def test_turn_reports_the_switch_and_answers_in_the_new_language():
    sent = []
    r = handle_text("Evi, speak French", APPS, FOLDERS, 3, sent.append, None, EN, PACKS)
    assert r.switch_to == "fr" and r.source == "switch" and not r.ends_conversation
    assert r.spoken == FR.reply("switched") and sent == []
    r = handle_text("Türkçe konuş", APPS, FOLDERS, 3, sent.append, None, FR, PACKS)
    assert r.switch_to == "tr" and r.spoken == TR.reply("switched")


def test_no_switching_without_the_pack_list():
    r = handle_text("speak french", APPS, FOLDERS, 3, lambda req: {}, None, EN)
    assert r.switch_to is None


def test_voices_per_pack():
    assert EN.tts_voice is None                        # English: tts_voice in evi.toml
    assert FR.tts_voice == "fr_FR-tom-medium" and TR.tts_voice == "tr_TR-dfki-medium"


def test_prompt_explains_switching_only_when_there_are_several_languages():
    from core.brain import PROMPT_TEMPLATE, system_prompt
    assert system_prompt(EN) == PROMPT_TEMPLATE.format(language="English")        # unchanged
    assert system_prompt(EN, [EN]) == system_prompt(EN)
    fr_prompt = system_prompt(FR, list(PACKS.values()))
    assert "You can speak English, French and Turkish." in fr_prompt
    assert '"parle turc"' in fr_prompt and "plain spoken French." in fr_prompt
    assert '"İngilizce konuş"' in system_prompt(TR, list(PACKS.values()))


def test_brain_sends_the_switching_rule():
    from core.brain import Brain

    class Client:
        def chat(self, messages, tools=None):
            self.prompt = messages[0]["content"]
            return {"message": {"content": "Dites « parle turc »."}}

    client = Client()
    Brain(client, APPS, FOLDERS, lang=FR, languages=list(PACKS.values())).respond("Parle turc ?")
    assert "Never say you cannot speak one of them." in client.prompt
