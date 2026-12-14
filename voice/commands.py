"""Turns recognized text into action requests for the hub.

The words it listens for come from a language pack (config/languages/<code>.toml);
English is used when no pack is given.

Deliberately strict: it can only produce actions that already exist, and the
hub's permission gate still decides whether they run. Matching is fuzzy so a
small mishearing ("starts" for "stats") does not break a command.
"""
import difflib
import re
from pathlib import Path

from core.language import LanguagePack, default_language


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


def parse(text: str, apps: list[str], folders: dict[str, str],
          lang: LanguagePack | None = None) -> dict | None:
    """Return {"action": ..., "params": {...}} for ONE command, or None."""
    lang = lang or default_language()
    words = _words(text)
    if not words:
        return None

    # System stats: needs the word "system" plus something stats-like.
    if _close(lang.system_word, words):
        others = [w for w in words if not _close(lang.system_word, [w])]
        if any(_close(w, lang.stats_words) for w in others):
            return {"action": "system_stats", "params": {}}

    vi = _verb_index(words, lang.open_words)
    if vi is not None:
        for cand in _candidates(words[vi + 1:]):
            app = _close(cand, apps)
            if app:
                return {"action": "open_app", "params": {"name": app}}

    vi = _verb_index(words, lang.list_words)
    if vi is not None:
        for cand in _candidates(words[vi + 1:]):
            name = _close(cand, folders.keys())
            if name:
                return {"action": "list_folder", "params": {"path": folders[name]}}

    return None


def parse_many(text: str, apps: list[str], folders: dict[str, str],
               limit: int = 3, lang: LanguagePack | None = None) -> list[dict]:
    """Split a long sentence into clauses and route each one, in order.

    "open notepad and calculator" works: a clause with no verb of its own
    reuses the previous clause's verb. At most `limit` commands are returned.
    """
    lang = lang or default_language()
    # When a clause has no verb of its own ("... and calculator"), reuse the last one.
    verb_for_action = {"open_app": lang.open_words[0], "list_folder": lang.list_words[0]}
    requests: list[dict] = []
    last_verb: str | None = None
    for clause in lang.clause_split.split(text):
        if not _words(clause):
            continue
        request = parse(clause, apps, folders, lang)
        if request is None and last_verb:
            request = parse(f"{last_verb} {clause}", apps, folders, lang)
        if request:
            requests.append(request)
            last_verb = verb_for_action.get(request["action"], last_verb)
    return requests[:limit]


def describe(response: dict) -> str:
    """Turn the hub's JSON answer into one plain sentence (printed on screen, English)."""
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


def describe_spoken(response: dict, folders: dict[str, str] | None = None,
                    lang: LanguagePack | None = None) -> str:
    """Like describe(), but worded for the ear, in the pack's language: no paths, no symbols."""
    lang = lang or default_language()
    if response.get("status") == "blocked":
        return lang.reply("blocked")
    if response.get("status") == "needs_confirmation":
        return lang.reply("needs_confirmation")
    if response.get("executed"):
        r = response.get("result", {})
        if "opened" in r:
            return lang.reply("opened", app=r["opened"])
        if "entries" in r:
            n = len(r["entries"])
            name = _folder_name(r.get("path", ""), folders or {})
            where = (lang.reply("in_named_folder", name=name) if name
                     else lang.reply("in_that_folder"))
            items = lang.reply("item_one" if n == 1 else "item_many")
            return lang.reply("folder_count", count=n, items=items, where=where)
        if "cpu_percent" in r:
            return lang.reply("stats", cpu=round(r["cpu_percent"]), ram=round(r["ram_percent"]),
                              disk=round(r["disk_percent"]))
        return lang.reply("done")
    return response.get("error") or lang.reply("nothing_done")
