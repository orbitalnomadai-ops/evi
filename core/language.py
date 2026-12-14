"""Language packs: every word EVI needs in one language, read from config/languages/<code>.toml.

Adding a language means adding one file, not changing code. A pack is checked when it is
loaded: a missing key stops EVI with a clear message instead of failing mid-conversation.
"""
import re
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from core.config import ROOT

LANGUAGE_DIR = ROOT / "config" / "languages"

REPLY_KEYS = ("ready", "not_understood", "welcome", "goodbye", "cannot", "blocked",
              "needs_confirmation", "opened", "item_one", "item_many", "in_named_folder",
              "in_that_folder", "folder_count", "stats", "done", "nothing_done",
              "hub_down", "llm_down")

REQUIRED = {
    "language": ("code", "name", "whisper", "tools_allowed"),
    "router": ("open_words", "list_words", "stats_words", "system_word", "clause_words",
               "stt_hint"),
    "conversation": ("goodbye_phrases", "thanks_words"),
    "safety": ("blocked_words",),
    "replies": REPLY_KEYS,
}


def _any_of(phrases) -> str:
    return "|".join(re.escape(p) for p in phrases)


@dataclass(frozen=True)
class LanguagePack:
    code: str
    name: str
    whisper: str
    tools_allowed: bool
    open_words: tuple
    list_words: tuple
    stats_words: tuple
    system_word: str
    clause_words: tuple
    stt_hint_template: str
    goodbye_phrases: tuple
    thanks_words: tuple
    blocked_words: frozenset
    replies: dict

    @property
    def clause_split(self) -> re.Pattern:
        """Splits a sentence into commands at punctuation or linking words."""
        return re.compile(r"[,.;?!]|\b(?:" + _any_of(self.clause_words) + r")\b", re.IGNORECASE)

    @property
    def goodbye(self) -> re.Pattern:
        return re.compile(r"\b(?:" + _any_of(self.goodbye_phrases) + r")\b")

    def reply(self, key: str, **values) -> str:
        """A fixed sentence, with {placeholders} filled in."""
        return self.replies[key].format(**values)

    def stt_hint(self, apps) -> str:
        """Vocabulary hint for Whisper: 'Computer commands: open notepad, open calculator, ...'"""
        open_list = ", ".join(f"{self.open_words[0]} {app}" for app in apps)
        return self.stt_hint_template.format(open_list=open_list)


def parse_pack(data: dict, source: str = "pack") -> LanguagePack:
    """Check a pack's contents and build a LanguagePack. Raises ValueError if anything is missing."""
    missing = [f"[{table}] {key}" for table, keys in REQUIRED.items()
               for key in keys if key not in data.get(table, {})]
    if missing:
        raise ValueError(f"{source} is missing: {', '.join(missing)}")
    lang, router, conv = data["language"], data["router"], data["conversation"]
    if not isinstance(lang["tools_allowed"], bool):
        raise ValueError(f"{source}: tools_allowed must be true or false")
    return LanguagePack(
        code=lang["code"], name=lang["name"], whisper=lang["whisper"],
        tools_allowed=lang["tools_allowed"],
        open_words=tuple(router["open_words"]), list_words=tuple(router["list_words"]),
        stats_words=tuple(router["stats_words"]), system_word=router["system_word"],
        clause_words=tuple(router["clause_words"]), stt_hint_template=router["stt_hint"],
        goodbye_phrases=tuple(conv["goodbye_phrases"]), thanks_words=tuple(conv["thanks_words"]),
        blocked_words=frozenset(w.lower() for w in data["safety"]["blocked_words"]),
        replies={k: data["replies"][k] for k in REPLY_KEYS},
    )


@lru_cache(maxsize=None)
def load_language(code: str = "en") -> LanguagePack:
    path = LANGUAGE_DIR / f"{code}.toml"
    if not path.exists():
        found = sorted(p.stem for p in LANGUAGE_DIR.glob("*.toml"))
        raise FileNotFoundError(f"No language pack {path}. Packs found: {found}")
    with open(path, "rb") as f:
        pack = parse_pack(tomllib.load(f), path.name)
    if pack.code != code:
        raise ValueError(f"{path.name} says code = '{pack.code}', expected '{code}'")
    return pack


def available_languages() -> list[str]:
    return sorted(p.stem for p in LANGUAGE_DIR.glob("*.toml"))


def default_language() -> LanguagePack:
    """English: used wherever no language is passed in."""
    return load_language("en")
