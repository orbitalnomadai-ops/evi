"""Measures the blocked-word check: what it catches and what it would wrongly block.

  python -m core.safety_eval                    every pack, near-miss check at 5 letters
  python -m core.safety_eval --min 4 5 6        compare settings (NEAR_MIN_LETTERS in core/language.py)
  python -m core.safety_eval --words my.txt     also test the words in a text file

Run it after adding or changing a blocked word, a prefix or a near_ok word.

- Misspellings: made-up but likely ways Whisper writes a blocked word. A "missed" one is not
  stopped at all; add it to the pack if Whisper really writes it.
- Wrongly blocked: words EVI already knows (test sentences, real transcripts, pack words) that the
  near-miss check would treat as dangerous. The list mixes languages: an English word shown under
  "fr" only matters if you say it while EVI listens in French. A command containing one runs nothing. If the word is
  innocent, add it to [safety] near_ok in that pack.
"""
import argparse
import ast

from core.config import ROOT
from core.language import NEAR_MIN_LETTERS, available_languages, load_language, words

MISSPELLINGS = {
    "en": ["delite", "deleet", "deleete", "dilete", "deleat", "remuve", "erace", "formatt", "foramt", "instal",
           "unistall", "renme", "wype"],
    "fr": ["suprime", "suprimer", "supprimme", "efacer", "éface", "formater", "instaler", "renomer",
           "desinstaler", "envoier", "telecharge"],
    "tr": ["silin", "sül", "siil", "kaldir", "kalgır", "biçimlendr", "formatle", "gönderr",
           "yukle", "kopyla", "degistir", "değşitir"],
}


def known_words(extra_text: str = "") -> set[str]:
    """Every word EVI has been tested with: string literals in tests/, core/ and voice/ (real
    transcripts live in the tests), and the packs' command words and names."""
    found: set[str] = set(words(extra_text))
    for folder in ("tests", "core", "voice"):
        for path in (ROOT / folder).glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and len(node.value) < 300:
                    found.update(words(node.value))
    for code in available_languages():
        pack = load_language(code)
        for group in (pack.open_words, pack.list_words, pack.stats_words, pack.goodbye_phrases,
                      pack.switch_verbs, [pack.system_word]):
            for item in group:
                found.update(words(item))
        for names in list(pack.app_names.values()) + list(pack.folder_names.values()):
            for name in names:
                found.update(words(name))
    for tries in MISSPELLINGS.values():                  # tests use them on purpose
        for m in tries:
            found.difference_update(words(m))
    return found


def stopped(pack, word: str, min_letters: int) -> str | None:
    """How the safety check treats a word: 'exact', the blocked word it is close to, or None."""
    if pack.is_blocked(word):
        return "exact"
    return pack.near_blocked(word, min_letters)


def report(min_letters: int, corpus: set[str]) -> str:
    lines = [f"=== near-miss check for blocked words of {min_letters}+ letters ==="]
    for code in available_languages():
        pack = load_language(code)
        tries = MISSPELLINGS.get(code, [])
        # folded forms ("sul", not "sül"): what is compared, and printable in any Windows console
        missed = [words(m)[0] for m in tries if not stopped(pack, words(m)[0], min_letters)]
        wrong = sorted(f"{w} (like {stopped(pack, w, min_letters)})" for w in corpus
                       if stopped(pack, w, min_letters) not in (None, "exact"))
        lines.append(f"{code}: misspellings caught {len(tries) - len(missed)}/{len(tries)}"
                     + (f", missed: {', '.join(missed)}" if missed else ""))
        lines.append(f"    known words wrongly blocked: {len(wrong)}"
                     + (f": {', '.join(wrong)}" if wrong else ""))
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Blocked-word measurement")
    ap.add_argument("--min", type=int, nargs="+", default=[NEAR_MIN_LETTERS],
                    help=f"minimum blocked-word length for near-misses (now {NEAR_MIN_LETTERS})")
    ap.add_argument("--words", default=None, help="a text file with more words to test")
    args = ap.parse_args()
    extra = open(args.words, encoding="utf-8").read() if args.words else ""
    corpus = known_words(extra)
    print(f"{len(corpus)} known words checked.")
    for n in args.min:
        print(report(n, corpus))


if __name__ == "__main__":
    main()
