"""Turns recognized text into action requests for the hub.

The words it listens for come from a language pack (config/languages/<code>.toml);
English is used when no pack is given. Apps and folders can be named in the pack's
language ("calculatrice", "hesap makinesi"); the request always uses the config name.

Deliberately strict: it can only produce actions that already exist, and the
hub's permission gate still decides whether they run. Matching is fuzzy so a
small mishearing ("starts" for "stats") does not break a command.
"""
import difflib
from pathlib import Path

from core.language import CALL_WORDS, LanguagePack, default_language, fold, words as _words

# App control (core/desktop.py): which pack verb list gives which request
WINDOW_VERBS = (("switch_words", "switch_to_app", None), ("minimize_words", "window_size", "minimize"),
                ("maximize_words", "window_size", "maximize"), ("restore_words", "window_size", "restore"),
                ("close_words", "close_app", None))


def _close(word: str, choices, cutoff: float = 0.8) -> str | None:
    match = difflib.get_close_matches(word, list(choices), n=1, cutoff=cutoff)
    return match[0] if match else None


def _verb_index(words: list[str], verbs, from_end: bool = False) -> int | None:
    """Position of a command verb among the first six words (or the last six), if any."""
    positions = range(len(words) - 1, max(-1, len(words) - 7), -1) if from_end \
        else range(min(6, len(words)))
    for i in positions:
        if _close(words[i], verbs):
            return i
    return None


def _candidates(words: list[str]) -> list[str]:
    """Single words plus joined neighbours, so 'note pad' can match 'notepad'."""
    return words + [a + b for a, b in zip(words, words[1:])]


def _lookup(names_for, keys) -> dict[str, str]:
    """{spoken name without spaces: config name}, e.g. {'hesapmakinesi': 'calculator'}."""
    table = {}
    for key in keys:
        for name in names_for(key):
            table.setdefault("".join(_words(name)), key)
    return table


def parse_typing(text: str, lang: LanguagePack | None = None) -> dict | None:
    """"type hello world" -> type_text with the rest of the sentence, as it was said
    (capitals and punctuation kept). The verb must come first (after "Evi" or "please")."""
    lang = lang or default_language()
    verbs = lang.desktop.get("type_words", ())
    tokens = text.split()
    for i, token in enumerate(tokens[:3]):
        word = "".join(_words(token))
        if word in verbs:
            rest = " ".join(tokens[i + 1:]).lstrip(":,;- ").strip()
            return {"action": "type_text", "params": {"text": rest}} if rest else None
        if word not in CALL_WORDS:
            return None
    return None


def parse_press(text: str, apps: list[str], lang: LanguagePack | None = None) -> dict | None:
    """"press seven in calculator", "click File", "press 7 plus 3 equals": press_button with the
    button words and the app if one was named (else the hub uses the window in front). The verb
    comes first (last in Turkish); the hub finds the real buttons and refuses unsafe ones."""
    lang = lang or default_language()
    verbs = lang.desktop.get("press_words", ())
    said = [w for w in _words(text) if w not in CALL_WORDS]
    if not verbs or not said:
        return None
    position = len(said) - 1 if lang.verb_last else 0
    if said[position] not in verbs:
        return None
    rest = said[:position] if lang.verb_last else said[position + 1:]
    app = None
    app_names = _lookup(lang.names_for_app, apps)
    for size in (2, 1):                       # "hesap makinesinde", "notepad"
        for i in range(len(rest) - size + 1):
            spoken = _close("".join(rest[i:i + size]), app_names)
            if spoken:
                app, rest = app_names[spoken], rest[:i] + rest[i + size:]
                break
        if app:
            break
    skip = set(lang.desktop.get("press_skip", ()))
    button = " ".join(w for w in rest if w not in skip)
    if not button:
        return None
    return {"action": "press_button", "params": {"name": app or "", "button": button}}


def parse_short(text: str, lang: LanguagePack | None = None) -> dict | None:
    """Media and volume: the whole sentence must be one of the pack's phrases ("next song")."""
    lang = lang or default_language()
    said = " ".join(w for w in _words(text) if w not in CALL_WORDS)
    for group, action, param in (("media", "media", "key"), ("volume", "volume", "change")):
        for value, phrases in lang.desktop.get(group, {}).items():
            if said in phrases:
                return {"action": action, "params": {param: value}}
    return None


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

    def rest(vi: int) -> list[str]:
        """The words that can hold the app or folder name: after the verb (before it if verb_last)."""
        return words[:vi] if lang.verb_last else words[vi + 1:]

    vi = _verb_index(words, lang.open_words, lang.verb_last)
    if vi is not None:
        app_names = _lookup(lang.names_for_app, apps)
        for cand in _candidates(rest(vi)):
            spoken = _close(cand, app_names)
            if spoken:
                return {"action": "open_app", "params": {"name": app_names[spoken]}}

    for key, action, how in WINDOW_VERBS:            # switch to / minimise / maximise / close
        verbs = lang.desktop.get(key, ())
        vi = _verb_index(words, verbs, lang.verb_last) if verbs else None
        if vi is not None:
            app_names = _lookup(lang.names_for_app, apps)
            for cand in _candidates(rest(vi)):
                spoken = _close(cand, app_names)
                if spoken:
                    params = {"name": app_names[spoken]}
                    if how:
                        params["how"] = how
                    return {"action": action, "params": params}

    vi = _verb_index(words, lang.list_words, lang.verb_last)
    if vi is not None:
        folder_names = _lookup(lang.names_for_folder, folders)
        for cand in _candidates(rest(vi)):
            spoken = _close(cand, folder_names)
            if spoken:
                return {"action": "list_folder", "params": {"path": folders[folder_names[spoken]]}}

    return None


def parse_many(text: str, apps: list[str], folders: dict[str, str],
               limit: int = 3, lang: LanguagePack | None = None) -> list[dict]:
    """Split a long sentence into clauses and route each one, in order.

    "open notepad and calculator" works: a clause with no verb of its own
    reuses its neighbour's verb (the next clause's verb when the verb comes last,
    as in Turkish "not defterini ve hesap makinesini aç"). At most `limit` commands.
    """
    lang = lang or default_language()
    whole = parse_typing(text, lang) or parse_short(text, lang) or parse_press(text, apps, lang)
    if whole:                                # "type milk and eggs" is one command, not two
        return [whole]
    # When a clause has no verb of its own ("... and calculator"), reuse the neighbour's.
    verb_for_action = {"open_app": lang.open_words[0], "list_folder": lang.list_words[0]}
    for key, action, how in WINDOW_VERBS:
        if lang.desktop.get(key):
            verb_for_action[(action, how)] = lang.desktop[key][0]
    clauses = [c for c in lang.clause_split.split(fold(text)) if c and _words(c)]
    if lang.verb_last:
        clauses.reverse()                    # walk from the end, where the verbs are
    requests: list[dict] = []
    last_verb: str | None = None
    for clause in clauses:
        request = parse(clause, apps, folders, lang)
        if request is None and last_verb:
            with_verb = f"{clause} {last_verb}" if lang.verb_last else f"{last_verb} {clause}"
            request = parse(with_verb, apps, folders, lang)
        if request:
            requests.append(request)
            key = (request["action"], request["params"].get("how"))
            last_verb = verb_for_action.get(key, verb_for_action.get(request["action"], last_verb))
    if lang.verb_last:
        requests.reverse()                   # back to the order they were said in
    return requests[:limit]


def describe(response: dict) -> str:
    """Turn the hub's JSON answer into one plain sentence (printed on screen, English)."""
    if response.get("status") == "blocked":
        return f"I can't do that: {response.get('reason', 'blocked')}"
    if response.get("status") == "needs_confirmation":
        return "Waiting for your yes or no (60 s)."
    if response.get("status") == "needs_pin":
        return "Waiting for your PIN, typed in the bar (60 s)."
    if response.get("status") == "stopped":
        return "Refused: EVI is stopped (emergency stop). Say 'Evi, resume'."
    if response.get("executed"):
        r = response.get("result", {})
        if "opened" in r:
            return f"Opened {r['opened']}."
        if "entries" in r:
            return f"{len(r['entries'])} items in {r['path']}."
        if "found" in r:
            return f"Searched for {r.get('query', '')!r}: {len(r['found'])} files."
        if "opened_file" in r:
            return f"Opened the file {r['opened_file']}."
        if "read_file" in r:
            return f"Read {r['read_file']} ({r.get('words', 0)} words)."
        if "cpu_percent" in r:
            return (f"CPU {r['cpu_percent']}%, memory {r['ram_percent']}%, "
                    f"disk {r['disk_percent']}%.")
        if "switched" in r:
            return f"Switched to {r['switched']}."
        if "sized" in r:
            return f"{r['how'].capitalize()}d {r['sized']}."
        if "closed" in r:
            return f"Asked {r['closed']} to close ({r['windows']} window(s))."
        if "typed" in r:
            return f"Typed {r['typed']} characters into {r['into']}."
        if "pressed" in r:
            return f"Pressed {', '.join(r['pressed'])} in {r['in']}."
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
            return lang.reply("opened", app=lang.say_app(r["opened"]))
        if "entries" in r:
            n = len(r["entries"])
            name = _folder_name(r.get("path", ""), folders or {})
            where = (lang.reply("in_named_folder", name=lang.say_folder(name)) if name
                     else lang.reply("in_that_folder"))
            items = lang.reply("item_one" if n == 1 else "item_many")
            return lang.reply("folder_count", count=n, items=items, where=where)
        if "cpu_percent" in r:
            return lang.reply("stats", cpu=round(r["cpu_percent"]), ram=round(r["ram_percent"]),
                              disk=round(r["disk_percent"]))
        if "switched" in r:
            return lang.reply("switched_to", app=lang.say_app(r["switched"]))
        if "sized" in r:
            key = {"minimize": "minimized", "maximize": "maximized"}.get(r["how"], "restored")
            return lang.reply(key, app=lang.say_app(r["sized"]))
        if "closed" in r:
            return lang.reply("closed_app", app=lang.say_app(r["closed"]))
        if "typed" in r:
            return lang.reply("typed_into", app=lang.say_app(r["into"]))
        if "pressed" in r:
            names = r["pressed"]
            shown = ", ".join(names[:4]) + (" ..." if len(names) > 4 else "")
            return lang.reply("pressed", buttons=shown)
        if "media" in r or "volume" in r:
            return ""                       # the music or the sound itself is the answer
        return lang.reply("done")
    return response.get("error") or lang.reply("nothing_done")
