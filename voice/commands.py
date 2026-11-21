"""Turns recognized text into action requests for the hub (English and French).

Deliberately strict: it can only produce actions that already exist, and the
hub's permission gate still decides whether they run. Matching is fuzzy and
ignores accents, so a small mishearing ("starts" for "stats") does not break a command.
"""
import difflib
import re
import unicodedata

OPEN_WORDS = ("open", "launch", "start", "ouvre", "ouvrir", "lance", "lancer", "demarre")
LIST_WORDS = ("list", "show", "liste", "lister", "affiche", "afficher", "montre", "montrer")
STATS_WORDS = ("stats", "statistics", "status", "statistiques", "statistique")
SYSTEM_WORDS = ("system", "systeme")

# French names (accents removed, hyphens joined) -> the names used in evi.toml
APP_ALIASES = {"blocnotes": "notepad", "calculatrice": "calculator",
               "explorateur": "explorer"}
FOLDER_ALIASES = {"projet": "project"}


def _words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))  # drop accents
    return re.findall(r"[a-z0-9]+", text)


def _close(word: str, choices, cutoff: float = 0.8) -> str | None:
    match = difflib.get_close_matches(word, list(choices), n=1, cutoff=cutoff)
    return match[0] if match else None


def _verb_index(words: list[str], verbs) -> int | None:
    """Position of a command verb among the first three words, if any."""
    for i, w in enumerate(words[:3]):
        if _close(w, verbs):
            return i
    return None


def _candidates(words: list[str]) -> list[str]:
    """Single words plus joined neighbours, so 'note pad' can match 'notepad'."""
    return words + [a + b for a, b in zip(words, words[1:])]


def _match(cand: str, choices, aliases: dict) -> str | None:
    target = aliases.get(cand)
    if target is not None and target in choices:
        return target
    return _close(cand, choices)


def parse(text: str, apps: list[str], folders: dict[str, str]) -> dict | None:
    """Return {"action": ..., "params": {...}} or None if nothing matches."""
    words = _words(text)
    if not words:
        return None

    # System stats: a "system" word plus something stats-like.
    is_system = [bool(_close(w, SYSTEM_WORDS)) for w in words]
    if any(is_system):
        others = [w for w, s in zip(words, is_system) if not s]
        if any(_close(w, STATS_WORDS) for w in others):
            return {"action": "system_stats", "params": {}}

    vi = _verb_index(words, OPEN_WORDS)
    if vi is not None:
        for cand in _candidates(words[vi + 1:]):
            app = _match(cand, apps, APP_ALIASES)
            if app:
                return {"action": "open_app", "params": {"name": app}}

    vi = _verb_index(words, LIST_WORDS)
    if vi is not None:
        for cand in _candidates(words[vi + 1:]):
            name = _match(cand, folders.keys(), FOLDER_ALIASES)
            if name:
                return {"action": "list_folder", "params": {"path": folders[name]}}

    return None


CLAUSE_SPLIT = re.compile(
    r"[,.;!?]|\b(?:and then|et puis|then|puis|ensuite|and|et)\b", re.IGNORECASE)


def parse_many(text: str, apps: list[str], folders: dict[str, str],
               limit: int = 3) -> list[dict]:
    """Split a sentence into clauses and route each one. Max `limit` commands.
    Each part needs its own verb: 'open notepad and open calculator'."""
    requests = []
    for clause in CLAUSE_SPLIT.split(text):
        request = parse(clause, apps, folders)
        if request:
            requests.append(request)
    return requests[:limit]


def describe(response: dict) -> str:
    """Turn the hub's JSON answer into one plain sentence (English for now)."""
    if response.get("status") == "blocked":
        return f"I can't do that: {response.get('reason', 'blocked')}"
    if response.get("status") == "needs_confirmation":
        return "That needs your confirmation, which voice cannot give yet."
    if response.get("executed"):
        r = response.get("result", {})
        if "opened" in r:
            return f"Opened {r['opened']}."
        if "entries" in r:
            return f"{len(r['entries'])} items in {r['path']}."
        if "cpu_percent" in r:
            return (f"CPU {r['cpu_percent']}%, memory {r['ram_percent']}%, "
                    f"disk {r['disk_percent']}%.")
        return "Done."
    return response.get("error") or response.get("note") or "Nothing was done."