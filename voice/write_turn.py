"""Spoken notes, lists and new documents (2026-12-22).

    "note that the plumber comes on Friday"          -> add_note
    "read my notes"                                   -> read_notes
    "add milk to my shopping list"                    -> list_add
    "what's on my shopping list?"                     -> list_read
    "tick milk off my shopping list"                  -> list_check
    "create a Word document called letter to landlord" -> create_document
    "add to my letter the heating is broken"          -> add_to_document

Sentences are matched against the pack's [writing] templates ("add {item} to my {list} list").
The words written are the owner's own, cut from what was said with their capitals and accents;
the model is never asked. Every step goes through the hub, which checks and logs it.
"""
from __future__ import annotations

import re
from functools import lru_cache

import httpx

from core.language import CALL_WORDS, LanguagePack, fold, words

ACTIONS = ("read_notes", "list_check", "list_read", "list_add", "create", "add_to", "note")
SLOT = re.compile(r"\{(\w+)\}")
SHOW_ITEMS = 10


def _folded(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Folded words joined by single spaces, and each word's place in the original text."""
    spans, out = [], []
    for m in re.finditer(r"[^\W_]+", text):
        for w in re.findall(r"[^\W_]+", fold(m.group())):
            out.append(w)
            spans.append(m.span())
    return " ".join(out), spans


@lru_cache(maxsize=None)
def _patterns(code: str, templates: tuple) -> list[tuple[str, re.Pattern]]:
    out = []
    for action, template in templates:
        parts, regex = SLOT.split(template), []
        for i, part in enumerate(parts):
            if i % 2:
                regex.append(rf"(?P<{part}>.+?)")
            elif part.strip():
                regex.append(re.escape(" ".join(words(part))))
        out.append((action, re.compile("^" + r"\s".join(regex) + "$"),
                    len(words(SLOT.sub("", template)))))
    out.sort(key=lambda x: -x[2])                 # the most specific template first
    return [(a, p) for a, p, _ in out]


def _original(text: str, folded: str, spans, start: int, end: int) -> str:
    """The original words between folded positions start and end ("Ahmet's CV", "Çarşı")."""
    first = folded[:start].count(" ") if start else 0
    last = folded[:end].count(" ")
    a, b = spans[first][0], spans[last][1]
    return text[a:b].strip(" ,.;:!?")


def parse(text: str, lang: LanguagePack) -> dict | None:
    table = lang.writing
    if not table:
        return None
    templates = tuple((a, t) for a in ACTIONS for t in table.get(a, ()))
    folded, spans = _folded(text)
    said = folded.split()
    while said and said[0] in CALL_WORDS:            # "Evi, note that ..."
        said = said[1:]
    while said and said[-1] in CALL_WORDS:
        said = said[:-1]
    if not said:
        return None
    sentence = " ".join(said)
    offset = folded.find(sentence)
    for action, pattern in _patterns(lang.code, templates):
        m = pattern.match(sentence)
        if not m:
            continue
        slots = {k: _original(text, folded, spans, offset + m.start(k), offset + m.end(k))
                 for k in m.groupdict()}
        cmd = {"action": action, **slots}
        if cmd.get("item"):                           # "du lait" -> "lait", "some milk" -> "milk"
            cmd["item"] = _drop_articles(cmd["item"], lang)
        if "list" in cmd:
            cmd["list_file"] = list_file(cmd["list"], lang)
        if "kind" in cmd:
            kind = kind_of(cmd["kind"], lang)
            if kind is None:
                continue
            cmd["kind"] = kind
        return cmd
    return None


def _drop_articles(item: str, lang: LanguagePack) -> str:
    articles = sorted((tuple(words(a)) for a in lang.writing.get("articles", ())), key=len,
                      reverse=True)
    for art in articles:
        n = len(art)
        ms = list(re.finditer(r"[^\W_]+", item))
        if n and len(ms) > n and tuple(fold(m.group()) for m in ms[:n]) == art:
            return item[ms[n].start():]
    return item


def list_file(spoken: str, lang: LanguagePack) -> str:
    """'courses' (fr) and 'shopping' (en) are the same list: the file name from [writing.lists]."""
    said = " ".join(words(spoken))
    for key, names in lang.writing.get("lists", {}).items():
        if said in {" ".join(words(n)) for n in names} | {key}:
            return key
    return spoken


def kind_of(spoken: str, lang: LanguagePack) -> str | None:
    said = words(spoken)
    for kind, names in lang.writing.get("kinds", {}).items():
        for name in names:
            if " ".join(words(name)) in " ".join(said) and words(name):
                return kind
    return None


def _send(send, request: dict, lang: LanguagePack, refused: str = "write_refused"):
    from voice.commands import describe
    try:
        response = send(request)
    except httpx.HTTPError as e:
        return None, lang.reply("hub_down"), f"(the hub is not reachable: {e})"
    if response.get("status") == "stopped":
        return None, lang.reply("is_stopped"), "(emergency stop)"
    if response.get("status") not in (None, "allowed") or not response.get("executed"):
        reason = response.get("error") or response.get("reason") or response.get("status")
        return None, lang.reply(refused, reason=reason), f"(hub: {describe(response)})"
    return response.get("result") or {}, "", f"(hub: {request['action']} done)"


def write_turn(text: str, send, lang: LanguagePack):
    """(spoken, printed lines) for a notes / list / new-document sentence, or None."""
    cmd = parse(text, lang)
    if cmd is None:
        return None
    action = cmd["action"]
    printed = [f"(writing: {action} {({k: v for k, v in cmd.items() if k != 'action'})})"]
    spoken_list = lang.reply("list_name", name=cmd.get("list", ""))
    requests = {
        "note": ("add_note", {"text": cmd.get("text", "")}),
        "read_notes": ("read_notes", {"count": 5}),
        "list_add": ("list_add", {"list": cmd.get("list_file"), "item": cmd.get("item")}),
        "list_read": ("list_read", {"list": cmd.get("list_file")}),
        "list_check": ("list_check", {"list": cmd.get("list_file"), "item": cmd.get("item")}),
        "create": ("create_document", {"name": cmd.get("name"), "kind": cmd.get("kind")}),
        "add_to": ("add_to_document", {"name": cmd.get("name", ""), "text": cmd.get("text", ""),
                                       "spoken": cmd.get("spoken", "")}),
    }
    tool, params = requests[action]
    result, problem, line = _send(send, {"action": tool, "params": params}, lang)
    printed.append(line)
    if result is None:
        return problem, printed
    r = result
    if action == "note":
        said = lang.reply("note_added", text=r["noted"])
    elif action == "read_notes":
        said = lang.reply("notes_read", items="; ".join(r["notes"])) if r["notes"] \
            else lang.reply("notes_none")
    elif action == "list_add":
        key = "list_already" if "already" in r else "list_added"
        said = lang.reply(key, item=r.get("added") or r.get("already"), list=spoken_list)
    elif action == "list_read":
        items = r["items"]
        said = lang.reply("list_items" if len(items) > 1 else "list_items_one", list=spoken_list,
                          count=len(items),
                          items=", ".join(items[:SHOW_ITEMS])) if items \
            else lang.reply("list_empty", list=spoken_list)
    elif action == "list_check":
        said = lang.reply("list_checked", item=r["checked"], list=spoken_list) if "checked" in r \
            else lang.reply("list_not_found", item=r["not_found"], list=spoken_list)
    elif action == "create":
        said = lang.reply("doc_created", name=r["created"])
    else:
        said = lang.reply("doc_added", name=r["added_to"])
    return said, printed
