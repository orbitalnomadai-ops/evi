"""Spoken file commands (2026-12-22): find, open, read, summarise, and "what's on my desktop?".

    "find my CV"                 -> find_files, then the names said
    "open the budget spreadsheet" -> find_files, then open_file when one file is meant
    "read notes.txt"             -> find_files, then read_file: short texts word for word
    "summarise report.docx"      -> read_file, then a summary by the model WITHOUT tools
    "what's on my desktop?"      -> list_folder

Every step goes through the hub (`send`), so it is checked and audit-logged. Paths come only from
the hub's own search, never from the model or the sentence. What a file says is data: the model
only summarises it, with no tools offered, so a document cannot make EVI do anything.
"""
from __future__ import annotations

import re
import time

import httpx

from core.language import CALL_WORDS, LanguagePack, words
from core.llm import LLMError

EXTENSION_WORDS = frozenset({"pdf", "docx", "doc", "xlsx", "xls", "csv", "pptx", "ppt", "txt",
                             "md", "jpg", "png", "mp3", "mp4"})
EVI_AS_HEARD = frozenset({"heavy", "every", "ivy", "avi", "evy", "eevee"})   # Whisper's "Evi"
IT_WORDS = frozenset({"it", "that", "this", "le", "la", "ca", "onu", "bunu", "sunu"})
LAST_SECONDS = 120           # "summarise it" uses the file found or used in the last 2 minutes
_last: dict = {"file": None, "at": 0.0}
READ_ALOUD_WORDS = 80        # longer texts are summarised (or their start is read)
START_WORDS = 50             # how much of a long text is read when there is no model
TYPE_SUFFIXES = {
    "pdf": {".pdf"}, "word": {".docx", ".doc", ".rtf", ".odt"},
    "excel": {".xlsx", ".xls", ".csv", ".ods"}, "powerpoint": {".pptx", ".ppt", ".odp"},
    "text": {".txt", ".md"},
    "image": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff"},
    "audio": {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".wma"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm"},
}


def _at(said: list[str], phrases, end: bool) -> int:
    """Length of a phrase found at the start (or the end) of the words, else 0."""
    for p in phrases:
        n = len(p)
        if n and len(said) >= n and tuple(said[-n:] if end else said[:n]) == p:
            return n
    return 0


def parse(text: str, lang: LanguagePack, folders: dict[str, str]) -> dict | None:
    """{"verb": find/open/read/summarise/list, "query": [...], "type": group or "",
    "folder": config folder or ""}, or None if the sentence is not a file command."""
    f = lang.files
    if not f:
        return None
    if lang.verb_last:                           # Turkish "CV'mi", "Ahmet'in": drop the ending
        text = re.sub(r"(\w)['’]\w+", r"\1", text)
    said = [w for w in words(text) if w not in CALL_WORDS]
    if not lang.verb_last:            # "A V what's on my desktop", "Heavy summarise": Whisper's "Evi"
        while len(said) > 1 and (len(said[0]) <= 2 and said[0] not in ("ou",)
                                 or said[0] in EVI_AS_HEARD):
            said = said[1:]
    if not said or len(said) > 14:
        return None
    verb = ""
    for key in ("summarise", "list", "find", "read", "open"):     # verb first, or last (Turkish)
        for at_end in (lang.verb_last, not lang.verb_last):
            n = _at(said, f.get(key, ()), at_end)
            if n:
                verb, said = key, (said[:-n] if at_end else said[n:])
                break
        if verb:
            break
    n = _at(said, f.get("say_after", ()), True)
    if n:                                        # "what does report say", "rapor ne diyor"
        said = said[:-n]
        verb = verb or "summarise"
        if verb == "read":
            verb = "summarise"
    if not verb:
        return None
    folder, rest = "", []
    spoken_folders = {}
    for key in folders:
        for name in lang.names_for_folder(key):
            spoken_folders["".join(words(name))] = key
    skip_next_in = False
    for i, w in enumerate(said):
        match = next((k for name, k in spoken_folders.items()
                      if w == name or (w.startswith(name) and len(name) >= 4)), None)
        before = said[i - 1] if i else ""
        after = said[i + 1] if i + 1 < len(said) else ""
        in_words = {p[0] for p in f.get("in_words", ()) if len(p) == 1}
        if match and (verb == "list" or before in in_words or after in in_words or w != match
                      and lang.verb_last):
            folder = match
            if rest and rest[-1] in in_words:
                rest.pop()
            skip_next_in = after in in_words
            continue
        if skip_next_in and w in in_words:
            skip_next_in = False
            continue
        rest.append(w)
    fillers = {p for p in f.get("fillers", ())}
    rest = [w for w in rest if (w,) not in fillers and w not in IT_WORDS]
    # "notes.txt": "txt" is the type and "notes" the name; "the budget spreadsheet": "budget" the
    # name, "spreadsheet" the type; "my notes": "notes" is the name (nothing else is left)
    types = f.get("types", {})
    typed = [w for w in rest if w in types]
    named = [w for w in rest if w not in types]
    kind = next((types[w] for w in typed if w in EXTENSION_WORDS), "") \
        or (types[typed[0]] if typed and named else "")
    if not named:                    # "the letter word document": the last type word is the kind
        plain = [w for w in typed if w not in EXTENSION_WORDS]
        named = plain[:-1] if len(plain) > 1 else plain
        kind = types[plain[-1]] if len(plain) > 1 else kind
    if verb == "list":
        return {"verb": "list", "query": [], "type": "", "folder": folder} if folder else None
    return {"verb": verb, "query": named, "type": kind, "folder": folder}


def _send(send, request: dict, lang: LanguagePack):
    """(result or None, spoken problem, printed line)."""
    from voice.commands import describe
    try:
        response = send(request)
    except httpx.HTTPError as e:
        return None, lang.reply("hub_down"), f"(the hub is not reachable: {e})"
    status = response.get("status")
    if status == "stopped":
        return None, lang.reply("is_stopped"), "(emergency stop)"
    if status not in (None, "allowed") or not response.get("executed"):
        reason = response.get("error") or response.get("reason") or status
        return None, lang.reply("file_refused", reason=reason), describe(response)
    return response.get("result") or {}, "", describe(response)


def say_file(f: dict, lang: LanguagePack) -> str:
    """"CV.pdf in Downloads" (the folder as Windows names it)."""
    return lang.reply("file_in", name=f["name"], folder=f["folder"])


def parse_search(text: str, lang: LanguagePack) -> str | None:
    """The words to look for inside documents ("which document mentions the invoice"), or None."""
    if not lang.search:
        return None
    from voice.write_turn import _folded, _original, _patterns
    folded, spans = _folded(text)
    said = folded.split()
    while said and (said[0] in CALL_WORDS or said[0] in EVI_AS_HEARD):
        said = said[1:]
    sentence = " ".join(said)
    if not sentence:
        return None
    offset = folded.find(sentence)
    for _, pattern in _patterns(lang.code + ":search", tuple(("search", t) for t in lang.search)):
        m = pattern.match(sentence)
        if m:
            query = _original(text, folded, spans, offset + m.start("query"), offset + m.end("query"))
            fillers = set(lang.files.get("fillers", ())) | set(lang.writing.get("articles", ()))
            kept = [w for w in query.split() if " ".join(words(w)) not in fillers]
            return " ".join(kept).strip(" ?.!,") or None
    return None


def search_turn(text: str, send, lang: LanguagePack):
    """(spoken, printed lines) for a search inside documents, or None if it is not one."""
    query = parse_search(text, lang)
    if query is None:
        return None
    printed = [f"(search inside documents: {query!r})"]
    result, problem, line = _send(send, {"action": "search_files", "params": {"query": query}}, lang)
    printed.append(line)
    if result is None:
        return problem, printed
    found = result.get("found", [])
    printed.append(f"(found {len(found)}: {[f['name'] for f in found[:5]]})")
    if not found:
        return lang.reply("search_none", query=query), printed
    _last.update(file=found[0], at=time.monotonic())        # then "open it", "summarise it"
    if len(found) == 1:
        return lang.reply("search_found_one", query=query, item=say_file(found[0], lang)), printed
    items = ", ".join(say_file(f, lang) for f in found[:3])
    return lang.reply("search_found", count=len(found), query=query, items=items), printed


def file_turn(text: str, folders: dict[str, str], send, brain, lang: LanguagePack):
    """(spoken, printed lines) for a file command, or None if the sentence is not one."""
    from voice.commands import describe_spoken
    searched = search_turn(text, send, lang)
    if searched is not None:
        return searched
    cmd = parse(text, lang, folders)
    if cmd is None:
        return None
    printed = [f"(file command: {cmd['verb']} {' '.join(cmd['query'])!r}"
               + (f", type {cmd['type']}" if cmd["type"] else "")
               + (f", in {cmd['folder']}" if cmd["folder"] else "") + ")"]
    if cmd["verb"] == "list":
        request = {"action": "list_folder", "params": {"path": folders[cmd["folder"]]}}
        result, problem, line = _send(send, request, lang)
        printed.append(line)
        if result is None:
            return problem, printed
        return describe_spoken({"status": "allowed", "executed": True, "result": result},
                               folders, lang), printed
    if not cmd["query"]:
        last = _last["file"]
        if last is None or time.monotonic() - _last["at"] > LAST_SECONDS:
            return lang.reply("file_need_name"), printed
        if cmd["verb"] == "find":
            return lang.reply("files_found_one", item=say_file(last, lang)), printed
        printed.append(f"(the file from just now: {last['name']})")
        return _use(cmd["verb"], last, send, brain, lang, printed)
    query = " ".join(cmd["query"])
    params = {"query": query}
    if cmd["folder"]:
        params["within"] = folders[cmd["folder"]]
    result, problem, line = _send(send, {"action": "find_files", "params": params}, lang)
    printed.append(line)
    if result is None:
        if cmd["verb"] != "find" and problem not in (lang.reply("hub_down"), lang.reply("is_stopped")):
            print(f"  (file search refused: {line}; answering as a normal question."
                  " If it says 'Unknown action', restart the hub)")
            return None
        return problem, printed
    found = result.get("found", [])
    if cmd["type"]:
        found = [f for f in found if any(f["name"].lower().endswith(s)
                                         for s in TYPE_SUFFIXES[cmd["type"]])]
    printed.append(f"(found {len(found)}: {[f['name'] for f in found[:5]]})")
    if not found:
        if cmd["verb"] != "find":       # "open the thing", "summarise the impact of routine":
            return None                 # no such file, so the model answers as before
        return lang.reply("files_none", query=query), printed
    if len(found) == 1:
        _last.update(file=found[0], at=time.monotonic())
    if cmd["verb"] == "find":
        if len(found) == 1:
            return lang.reply("files_found_one", item=say_file(found[0], lang)), printed
        items = ", ".join(say_file(f, lang) for f in found[:3])
        return lang.reply("files_found", count=len(found), items=items), printed
    exact = [f for f in found if f.get("exact")]
    chosen = found[0] if len(found) == 1 else exact[0] if len(exact) == 1 else None
    if chosen is None:
        items = ", ".join(say_file(f, lang) for f in found[:3])
        return lang.reply("files_which", count=len(found), query=query, items=items), printed
    _last.update(file=chosen, at=time.monotonic())
    return _use(cmd["verb"], chosen, send, brain, lang, printed)


def _use(verb: str, chosen: dict, send, brain, lang: LanguagePack, printed: list[str]):
    """Open, read or summarise one file the hub's search found."""
    if verb == "open":
        result, problem, line = _send(send, {"action": "open_file",
                                             "params": {"path": chosen["path"]}}, lang)
        printed.append(line)
        return (problem if result is None else lang.reply("file_opened", name=chosen["name"])), printed
    result, problem, line = _send(send, {"action": "read_file",
                                         "params": {"path": chosen["path"]}}, lang)
    printed.append(line)
    if result is None:
        return problem, printed
    content, name = result.get("text", ""), chosen["name"]
    printed.append(f"(read {name}: {len(content.split())} words"
                   f"{', cut' if result.get('truncated') else ''})")
    return say_text(verb, content, name, brain, lang, printed)


def say_text(verb: str, content: str, name: str, brain, lang: LanguagePack, printed: list[str]):
    """Short texts word for word ("read"); long ones, or "summarise", as a summary made with no
    tools offered (the text is data); without a model, how it starts."""
    count = len(content.split())
    if count == 0:
        return lang.reply("file_empty", name=name), printed
    if verb == "read" and count <= READ_ALOUD_WORDS:
        return lang.reply("file_says", name=name, text=" ".join(content.split())), printed
    if brain is not None:
        try:
            reply = brain.summarise(content, name)
            printed.append(reply.note + f" ({reply.seconds:.1f} s)")
            if reply.text:
                return lang.reply("file_summary", name=name, text=reply.text), printed
        except LLMError as e:
            printed.append(f"(no summary: {e})")
    start = " ".join(content.split()[:START_WORDS])
    return lang.reply("file_too_long", name=name, text=start + " ..."), printed
