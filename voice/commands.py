"""Turns recognized text into action requests for the hub (English only).

Deliberately strict: it can only produce actions that already exist, and the
hub's permission gate still decides whether they run. Matching is fuzzy so a
small mishearing ("starts" for "stats") does not break a command.
"""
import difflib
import re
from pathlib import Path

OPEN_WORDS = ("open", "launch", "start")
LIST_WORDS = ("list", "show")
STATS_WORDS = ("stats", "statistics", "status")

# Splits a long sentence into separate commands at punctuation or linking words.
CLAUSE_SPLIT = re.compile(r"[,.;?!]|\b(?:and then|then|and|also|after that)\b",
                          re.IGNORECASE)

# When a clause has no verb of its own ("... and calculator"), reuse the last one.
VERB_FOR_ACTION = {"open_app": "open", "list_folder": "list"}


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _close(word: str, choices, cutoff: float = 0.8) -> str | None:
    match = difflib.get_close_matches(word, list(choices), n=1, cutoff=cutoff)
    return match[0] if match else None


def _verb_index(words: list[str], verbs) -> int | None:
    """Position of a command verb among the first six words, if any."""
    for i, w in enumerate(words[:6]):
        if _close(w, verbs):
            return i
    return None


def _candidates(words: list[str]) -> list[str]:
    """Single words plus joined neighbours, so 'note pad' can match 'notepad'."""
    return words + [a + b for a, b in zip(words, words[1:])]


def parse(text: str, apps: list[str], folders: dict[str, str]) -> dict | None:
    """Return {"action": ..., "params": {...}} for ONE command, or None."""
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


def parse_many(text: str, apps: list[str], folders: dict[str, str],
               limit: int = 3) -> list[dict]:
    """Split a long sentence into clauses and route each one, in order.

    "open notepad and calculator" works: a clause with no verb of its own
    reuses the previous clause's verb. At most `limit` commands are returned.
    """
    requests: list[dict] = []
    last_verb: str | None = None
    for clause in CLAUSE_SPLIT.split(text):
        if not _words(clause):
            continue
        request = parse(clause, apps, folders)
        if request is None and last_verb:
            request = parse(f"{last_verb} {clause}", apps, folders)
        if request:
            requests.append(request)
            last_verb = VERB_FOR_ACTION.get(request["action"], last_verb)
    return requests[:limit]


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


def _norm(path) -> str:
    return str(path).replace("\\", "/").rstrip("/").lower()


def _folder_name(path: str, folders: dict[str, str]) -> str | None:
    """The name you say for a folder ('documents'), found from its real path."""
    target = _norm(path)
    for name, folder in folders.items():
        full = _norm(Path(folder).expanduser())
        tail = _norm(folder).lstrip("~/")
        if target == full or target == tail or target.endswith("/" + tail):
            return name
    return None


def describe_spoken(response: dict, folders: dict[str, str] | None = None) -> str:
    """Like describe(), but worded for the ear: no paths, no symbols, short."""
    if response.get("status") == "blocked":
        return "I can't do that."
    if response.get("status") == "needs_confirmation":
        return "That needs your confirmation."
    if response.get("executed"):
        r = response.get("result", {})
        if "opened" in r:
            return f"Opened {r['opened']}."
        if "entries" in r:
            n = len(r["entries"])
            name = _folder_name(r.get("path", ""), folders or {})
            where = f"in the {name} folder" if name else "in that folder"
            return f"{n} {'item' if n == 1 else 'items'} {where}."
        if "cpu_percent" in r:
            return (f"CPU {round(r['cpu_percent'])} percent, memory "
                    f"{round(r['ram_percent'])} percent, disk {round(r['disk_percent'])} percent.")
        return "Done."
    return response.get("error") or "Nothing was done."