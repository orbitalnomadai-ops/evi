import dataclasses
import re

import pytest

from core.brain import Brain, blocked_word, proposals_to_requests, system_prompt
from core.language import (REPLY_KEYS, available_languages, default_language, load_language,
                           parse_pack)
from voice.turn import handle_text

# The blocked-word pattern brain.py used before language packs. The English pack's list must
# block exactly these words: no more, no fewer (the pattern matches 88 different words).
OLD_BLOCKED = re.compile(
    r"delet(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|eras(?:e|es|ed|ing)|wip(?:e|es|ed|ing)|"
    r"format(?:s|ted|ting)?|renam(?:e|es|ed|ing)|(?:un)?install(?:s|ed|ing)?|"
    r"kill(?:s|ed|ing)?|shut(?:s|ting)?|shutdown|reboot(?:s|ed|ing)?|restart(?:s|ed|ing)?|"
    r"overwrit(?:e|es|ing)|overwrote|overwritten|send(?:s|ing)?|sent|e?mail(?:s|ed|ing)?|"
    r"(?:down|up)load(?:s|ed|ing)?|mov(?:e|es|ed|ing)|cop(?:y|ies|ied|ying)|"
    r"writ(?:e|es|ing)|wrote|written|passwords?")

EN = default_language()


def test_english_blocked_words_are_exactly_the_old_ones():
    assert all(OLD_BLOCKED.fullmatch(w) for w in EN.blocked_words)
    assert len(EN.blocked_words) == 88


def test_every_pack_loads_and_has_every_reply():
    assert "en" in available_languages()
    for code in available_languages():
        pack = load_language(code)
        assert pack.code == code
        assert set(pack.replies) == set(REPLY_KEYS)
        assert pack.open_words and pack.list_words and pack.blocked_words


def test_english_texts_are_unchanged():
    assert EN.stt_hint(["notepad", "calculator"]) == (
        "Computer commands: open notepad, open calculator, system stats, "
        "list project folder, list documents folder.")
    assert "plain spoken English." in system_prompt(EN)
    assert EN.reply("cannot") == "I cannot do that yet."


def test_missing_key_is_reported_clearly():
    with pytest.raises(ValueError, match=r"\[replies\] ready"):
        parse_pack({"language": {}, "router": {}, "conversation": {}, "safety": {},
                    "replies": {}}, "xx.toml")


# A pack whose blocked words are not reviewed yet: EVI may chat, but runs no tools.
UNREVIEWED = dataclasses.replace(EN, code="xx", name="Testish", tools_allowed=False)
APPS, FOLDERS = ["notepad"], {"documents": "~/Documents"}
OPEN_NOTEPAD = [{"function": {"name": "open_app", "arguments": {"name": "notepad"}}}]


def test_unreviewed_language_rejects_model_tool_calls():
    reqs, rejected = proposals_to_requests(OPEN_NOTEPAD, APPS, FOLDERS, 3, "open notepad",
                                           UNREVIEWED)
    assert reqs == [] and "tools are off" in rejected[0]
    assert proposals_to_requests([], APPS, FOLDERS, 3, "hello", UNREVIEWED) == ([], [])


def test_unreviewed_language_skips_the_router():
    sent = []
    r = handle_text("open notepad", APPS, FOLDERS, 3, sent.append, None, UNREVIEWED)
    assert sent == [] and r.source == "none"


class FakeClient:
    def chat(self, messages, tools=None):
        self.prompt = messages[0]["content"]
        return {"message": {"content": "Sure, opening it.", "tool_calls": OPEN_NOTEPAD}}


def test_brain_in_unreviewed_language_never_claims_the_action():
    client = FakeClient()
    reply = Brain(client, APPS, FOLDERS, lang=UNREVIEWED).respond("open notepad")
    assert reply.requests == [] and reply.text == EN.reply("cannot")
    assert "plain spoken Testish." in client.prompt


def test_blocked_word_uses_the_pack():
    assert blocked_word("please delete it") == "delete"
    custom = dataclasses.replace(EN, blocked_words=frozenset({"sil"}))
    assert blocked_word("notepad sil", custom) == "sil"
    assert blocked_word("please delete it", custom) is None
