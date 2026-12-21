"""Quoting the Quran and Sahih hadith word for word (owner approved 2026-12-21).

Rules, in the owner's words: quotes only, never EVI's own reasoning; Sahih al-Bukhari and Sahih
Muslim only, so weaker hadith (and the divergence over grading them) stay out.

- Texts live on this laptop in data/religion/<collection>.<lang>.jsonl (git-ignored), from
  sources the owner chose, unchanged (their licences forbid changes). Only the collections in
  ALLOWED load; any other file is refused, whatever it contains.
- A religious question is searched locally. The language model may only PICK which of the found
  passages answer it (it returns numbers, which are checked); it never writes the answer.
- EVI reads the picked passage word for word and names the reference and the translation.
  Rulings ("is it halal?") get the pack's ruling_note: ask a qualified scholar.

File format (one JSON object per line):
  first line: {"collection": "quran", "language": "en", "translation": "Saheeh International",
               "source": "QuranEnc.com", "version": "1.1"}
  then:       {"ref": "2:183", "text": "..."}           (hadith refs are numbers: "1151")
"""
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from core.config import DATA_DIR
from core.language import LanguagePack, words

LIBRARY_DIR = DATA_DIR / "religion"
ALLOWED = {"quran": "Quran", "bukhari": "Sahih al-Bukhari", "muslim": "Sahih Muslim",
           "agreed": "Sahih al-Bukhari and Sahih Muslim"}     # "agreed upon": narrated by both
CANDIDATES = 5          # passages shown to the model to pick from
MAX_QUOTES = 2          # passages read out at most
STEM = 5                # words compared by their first 5 letters (Turkish and French endings)
COMMON_SHARE = 0.03     # a word in more than 3% of the passages says little about the topic


@dataclass(frozen=True)
class Passage:
    collection: str
    ref: str
    text: str
    translation: str
    source: str

    def reference(self) -> str:
        """'Quran 2:183, Saheeh International (QuranEnc.com 1.1.2)' or
        'Sahih Muslim (HadeethEnc 4563), HadeethEnc translation (HadeethEnc.com ...)'."""
        name = ALLOWED[self.collection]
        where = f"{name} {self.ref}" if self.collection == "quran" else f"{name} ({self.ref})"
        return f"{where}, {self.translation} ({self.source})"

    def spoken(self) -> str:
        """The text as said aloud: footnote markers like "[2]" and a leading verse number ("185.")
        are not read. The stored text is unchanged."""
        text = re.sub(r"\s*\[\d+\]", "", self.text).strip()
        return re.sub(r"^\d+\s*[.)-]\s*", "", text)


def stems(text: str) -> list[str]:
    return [w[:STEM] for w in words(text) if len(w) >= 3]


def parse_file(lines, name: str = "file") -> list[Passage]:
    rows = [json.loads(line) for line in lines if line.strip()]
    if not rows:
        return []
    head = rows[0]
    collection = head.get("collection")
    if collection not in ALLOWED:
        raise ValueError(f"{name}: collection {collection!r} is not allowed "
                         f"(only {', '.join(ALLOWED)})")
    for key in ("language", "translation", "source", "version"):
        if not head.get(key):
            raise ValueError(f"{name}: first line has no {key}")
    passages = []
    for i, row in enumerate(rows[1:], 2):
        if not row.get("ref") or not row.get("text"):
            raise ValueError(f"{name}: line {i} needs ref and text")
        passages.append(Passage(collection, str(row["ref"]), row["text"].strip(),
                                head["translation"], f"{head['source']} {head['version']}"))
    return passages


class Library:
    """Every allowed text in one language, searchable by words (BM25-style scoring)."""

    def __init__(self, passages: list[Passage]):
        self.passages = passages
        self._stems = [Counter(stems(p.text)) for p in passages]
        self._lengths = [sum(c.values()) for c in self._stems]
        self._avg = (sum(self._lengths) / len(self._lengths)) if passages else 1.0
        df = Counter(s for c in self._stems for s in c)
        self._df = df
        n = len(passages)
        self._idf = {s: math.log(1 + (n - d + 0.5) / (d + 0.5)) for s, d in df.items()}

    def __len__(self) -> int:
        return len(self.passages)

    def topic_stems(self, question: str, lang: LanguagePack | None = None) -> set[str]:
        """The question's topic words: not question words, not common in the texts."""
        skip = {w[:STEM] for w in lang.question_words} if lang else set()
        limit = max(3, COMMON_SHARE * len(self.passages))
        return {s for s in stems(question)
                if s not in skip and s in self._idf and self._df[s] <= limit}

    def search(self, question: str, n: int = CANDIDATES, lang: LanguagePack | None = None) -> list[Passage]:
        wanted = self.topic_stems(question, lang)
        scored = []
        for i, counts in enumerate(self._stems):
            score = 0.0
            for s in wanted & counts.keys():
                tf = counts[s]
                score += self._idf[s] * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * self._lengths[i] / self._avg))
            if score > 0:                # shares at least one topic word with the question
                scored.append((score, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [self.passages[i] for _, i in scored[:n]]


def load_library(code: str, folder: Path | None = None) -> Library:
    """Every allowed text for one language in data/religion/ (read once, then kept)."""
    return _load(code, folder or LIBRARY_DIR)


@lru_cache(maxsize=None)
def _load(code: str, folder: Path) -> Library:
    passages = []
    for path in sorted(folder.glob(f"*.{code}.jsonl")):
        with open(path, encoding="utf-8") as f:
            passages += parse_file(f, path.name)
    return Library(passages)


PICK_PROMPT = (
    "You help find passages. Below is a question and numbered passages from the Quran and "
    "Sahih hadith. A passage counts only if its main subject is exactly the subject of the "
    "question; sharing a word is not enough. Reply with only the numbers of such passages, at "
    "most {max}, separated by commas, best first. If none is about the question's subject, "
    "reply 0. Do not explain, do not answer the question, write nothing else.")


def parse_pick(text: str, count: int) -> list[int]:
    """'2, 4' -> [1, 3] (0-based); anything out of range or repeated is dropped."""
    picked = []
    for number in re.findall(r"\d+", text or ""):
        i = int(number) - 1
        if 0 <= i < count and i not in picked:
            picked.append(i)
    return picked[:MAX_QUOTES]


def model_picker(client):
    """The model only returns numbers; EVI reads the passages, never the model's words."""
    def pick(question: str, candidates: list[Passage]) -> list[int]:
        listing = "\n".join(f"{i}. {p.spoken()}" for i, p in enumerate(candidates, 1))
        messages = [{"role": "system", "content": PICK_PROMPT.format(max=MAX_QUOTES)},
                    {"role": "user", "content": f"Question: {question}\n\nPassages:\n{listing}"}]
        reply = (client.chat(messages) or {}).get("message") or {}
        return parse_pick(reply.get("content", ""), len(candidates))
    return pick


def is_ruling_question(text: str, lang: LanguagePack) -> bool:
    said = words(text)
    return any(w.startswith(r) for w in said for r in lang.ruling_words)


def quote(question: str, lang: LanguagePack, library: Library, picker) -> tuple[str, str] | None:
    """(spoken answer, note) from the library, or None if nothing fits."""
    candidates = library.search(question, lang=lang)
    if not candidates:
        return None
    try:
        chosen = [candidates[i] for i in picker(question, candidates)]
    except Exception:            # model unavailable: fail closed, say "I do not know"
        return None
    if not chosen:
        return None
    parts = [lang.reply("sourced", answer=p.spoken(), source=p.reference()) for p in chosen]
    if is_ruling_question(question, lang):
        parts.append(lang.reply("ruling_note"))
    refs = "; ".join(f"{ALLOWED[p.collection]} {p.ref}" for p in chosen)
    return " ".join(parts), f"quoted word for word: {refs}"
