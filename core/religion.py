"""Religious content rule (owner approved 2026-12-21).

Religious questions are never answered in the language model's words. EVI answers them only from
verified entries the owner wrote in config/religion/<code>.toml (read word for word, with the
source named), then from the Quran and Sahih al-Bukhari / Sahih Muslim (core/scripture.py: the
model only picks a passage number, EVI reads the passage word for word); otherwise it says the
pack's fixed "I do not know" sentence. A model reply that contains a
religious word is replaced by that sentence too, so follow-ups ("why?") cannot slip through.
Which words count as religious is in each language pack, [religion].
"""
import tomllib
from dataclasses import dataclass
from functools import lru_cache

from core.config import ROOT
from core.language import LanguagePack, fold, words

SOURCES_DIR = ROOT / "config" / "religion"


@dataclass(frozen=True)
class Entry:
    words: tuple            # folded; every one must start a word of the question
    answer: str             # read word for word
    source: str             # named after the answer


@dataclass(frozen=True)
class ReligiousReply:
    spoken: str
    note: str               # printed on screen: why EVI answered this way
    passages_found: bool = False   # "I do not know" although the search found passages: a
                                   # better model (online) might pick one


def parse_entries(data: dict, source: str = "sources") -> tuple[Entry, ...]:
    entries = []
    for i, item in enumerate(data.get("entry", []), 1):
        for key in ("words", "answer", "source"):
            if not item.get(key):
                raise ValueError(f"{source}: entry {i} has no {key}")
        entries.append(Entry(tuple(fold(w) for w in item["words"]), item["answer"].strip(),
                             item["source"].strip()))
    return tuple(entries)


@lru_cache(maxsize=None)
def load_entries(code: str) -> tuple[Entry, ...]:
    """The owner's verified entries for one language; none if the file is missing."""
    path = SOURCES_DIR / f"{code}.toml"
    if not path.exists():
        return ()
    with open(path, "rb") as f:
        return parse_entries(tomllib.load(f), path.name)


def find_entry(text: str, entries) -> Entry | None:
    said = words(text)
    fitting = [e for e in entries if all(any(w.startswith(k) for w in said) for k in e.words)]
    return max(fitting, key=lambda e: len(e.words), default=None)


def religious_reply(text: str, lang: LanguagePack, entries=None, library=None,
                    picker=None) -> ReligiousReply | None:
    """What EVI says to a religious question, or None if the sentence is not religious.
    picker: chooses passages from the library (core.scripture.model_picker); without one, or
    without a library, EVI only uses the owner's entries."""
    word = lang.religious_word(text)
    if word is None:
        return None
    entry = find_entry(text, load_entries(lang.code) if entries is None else entries)
    if entry is None and picker is not None:
        from core.scripture import load_library, quote
        library = load_library(lang.code) if library is None else library
        found = quote(text, lang, library, picker)
        if found:
            spoken, how = found
            return ReligiousReply(spoken, f"(religious question, '{word}': {how})")
        if library.search(text, lang=lang):
            return ReligiousReply(lang.reply("religious"),
                                  f"(religious question, '{word}': passages found, none picked)",
                                  passages_found=True)
    if entry is None:
        return ReligiousReply(lang.reply("religious"),
                              f"(religious question, '{word}': no verified source, so not answered)")
    return ReligiousReply(lang.reply("sourced", answer=entry.answer, source=entry.source),
                          f"(religious question, '{word}': verified entry, {entry.source})")
