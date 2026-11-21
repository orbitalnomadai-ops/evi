"""Turns recognized text into an action request for the hub.

Deliberately strict: it can only produce actions that already exist, and the
hub's permission gate still decides whether they run. Matching is fuzzy so a
small mishearing ("starts" for "stats") does not break a command.
"""
import difflib
import re

OPEN_WORDS = ("open", "launch", "start")
LIST_WORDS = ("list", "show")
STATS_WORDS = ("stats", "statistics", "status")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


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


def parse(text: str, apps: list[str], folders: dict[str, str]) -> dict | None:
    """Return {"action": ..., "params": {...}} or None if nothing matches."""
    words = _words(text)
    if not words:
        return None

    # System stats: needs the word "system" plus something stats-like.
    if _close("system", words):
        others = [w for w in words if not _close("system", [w])]
        if any(_close(w, STATS_WORDS) for w in others):
            return {"action": "system_stats", "params": {}}

    vi = _verb_index(words, OPEN_WORDS)
    if vi is not None:
        for cand in _candidates(words[vi + 1:]):
            app = _close(cand, apps)
            if app:
                return {"action": "open_app", "params": {"name": app}}

    vi = _verb_index(words, LIST_WORDS)
    if vi is not None:
        for cand in _candidates(words[vi + 1:]):
            name = _close(cand, folders.keys())
            if name:
                return {"action": "list_folder", "params": {"path": folders[name]}}

    return None


def describe(response: dict) -> str:
    """Turn the hub's JSON answer into one plain sentence."""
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