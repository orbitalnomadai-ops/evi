"""Word, Excel, the Outlook calendar and mail by voice (2026-12-22).

    "what's on my calendar tomorrow?"           -> calendar
    "read this document" / "summarise ..."      -> word_read (data: read or summarised, no tools)
    "add to this document the meeting is at 5"  -> word_add
    "put 500 in cell B2", "what is in cell B2?" -> excel_set / excel_get
    "save this as PDF"                          -> save_pdf
    "check my email", "read my latest email"    -> mail_unread / mail_read (data)
    "draft an email to Ahmet saying ..."        -> mail_draft (shown in Outlook; never sent)

Each step goes through the hub. Template matching as in voice/write_turn.py.
"""
from __future__ import annotations

import re
from datetime import datetime

from core.language import CALL_WORDS, LanguagePack, words
from voice.write_turn import _folded, _original, _patterns, _send

KEYS = ("mail_attach", "mail_draft", "mail_read_from", "mail_summarise_latest", "mail_read_latest",
        "mail_unread", "calendar", "word_summarise", "word_read", "word_add", "excel_set",
        "excel_get", "pdf")
SPOKEN_DIGITS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
                 "seven": "7", "eight": "8", "nine": "9", "ten": "10", "bee": "b", "see": "c",
                 "sea": "c", "dee": "d"}
SHOW = 5


def _cell(spoken: str) -> str:
    parts = [SPOKEN_DIGITS.get(w.lower(), w) for w in re.findall(r"[^\W_]+", spoken)]
    return "".join(parts).upper()


def _day(spoken: str, lang: LanguagePack) -> str | None:
    said = " ".join(words(spoken))
    for key, names in lang.office.get("days", {}).items():
        if said in {" ".join(words(n)) for n in names}:
            return key
    return None


def parse(text: str, lang: LanguagePack) -> dict | None:
    table = lang.office
    if not table:
        return None
    templates = tuple((k, t) for k in KEYS for t in table.get(k, ()))
    folded, spans = _folded(text)
    said = folded.split()
    while said and said[0] in CALL_WORDS:
        said = said[1:]
    while said and said[-1] in CALL_WORDS:
        said = said[:-1]
    sentence = " ".join(said)
    if not sentence:
        return None
    offset = folded.find(sentence)
    for key, pattern in _patterns(lang.code + ":office", templates):
        m = pattern.match(sentence)
        if not m:
            continue
        slots = {k: _original(text, folded, spans, offset + m.start(k), offset + m.end(k))
                 for k in m.groupdict()}
        if key == "calendar":
            day = _day(slots["day"], lang) if "day" in slots else "today"
            if day is None:
                continue
            return {"key": key, "action": "calendar",
                    "params": {"day": 1 if day == "tomorrow" else 0,
                               "days": 7 if day == "week" else 1}, "when": day}
        if key in ("excel_set", "excel_get"):
            cell = _cell(slots["cell"])
            if not re.match(r"^[A-Z]{1,3}\d{1,7}$", cell):
                continue
            params = {"cell": cell}
            if key == "excel_set":
                params["value"] = slots["value"]
            return {"key": key, "action": key, "params": params}
        simple = {"word_read": ("word_read", {}), "word_summarise": ("word_read", {}),
                  "word_add": ("word_add", {"text": slots.get("text", "")}),
                  "pdf": ("save_pdf", {}), "mail_unread": ("mail_unread", {"count": SHOW}),
                  "mail_read_latest": ("mail_read", {}), "mail_summarise_latest": ("mail_read", {}),
                  "mail_read_from": ("mail_read", {"sender": slots.get("sender", "")})}
        if key in simple:
            action, params = simple[key]
            return {"key": key, "action": action, "params": params}
        if key in ("mail_draft", "mail_attach"):
            body = slots.get("body", "")
            subject = slots.get("subject", "") or " ".join(body.split()[:6])
            cmd = {"key": key, "action": "mail_draft",
                   "params": {"to": slots["to"], "subject": subject, "body": body}}
            if key == "mail_attach":
                cmd["attach"] = slots.get("attach", "")        # "" = it: the file from just now
            return cmd
    return None


def _attachment(cmd: dict, send, lang: LanguagePack, printed: list[str]):
    """The file to attach: "it" (the file found or made just now) or one found by its name.
    Returns (file dict, None) or (None, spoken problem)."""
    import time
    from voice import file_turn
    wanted = cmd.get("attach", "")
    fillers = set(lang.files.get("fillers", ())) | set(lang.writing.get("articles", ()))
    wanted = " ".join(w for w in wanted.split() if " ".join(words(w)) not in fillers)
    if not wanted:
        last = file_turn._last["file"]
        if last is None or time.monotonic() - file_turn._last["at"] > file_turn.LAST_SECONDS:
            return None, lang.reply("mail_need_file")
        printed.append(f"(attaching the file from just now: {last['name']})")
        return last, None
    result, problem, line = _send(send, {"action": "find_files", "params": {"query": wanted}},
                                  lang, "office_refused")
    printed.append(line)
    if result is None:
        return None, problem
    found = result.get("found", [])
    exact = [f for f in found if f.get("exact")]
    if not found:
        return None, lang.reply("files_none", query=wanted)
    chosen = found[0] if len(found) == 1 else exact[0] if len(exact) == 1 else None
    if chosen is None:
        items = ", ".join(file_turn.say_file(f, lang) for f in found[:3])
        return None, lang.reply("files_which", count=len(found), query=wanted, items=items)
    printed.append(f"(attaching {chosen['name']})")
    return chosen, None


def _clock(stamp: str, lang: LanguagePack) -> str:
    when = datetime.strptime(stamp, "%Y-%m-%d %H:%M")
    if lang.prayer.get("clock") == "12h":
        return when.strftime("%I:%M %p").lstrip("0")
    return when.strftime("%H:%M")


def office_turn(text: str, send, brain, lang: LanguagePack):
    """(spoken, printed lines), or None if the sentence is not an Office or mail command."""
    cmd = parse(text, lang)
    if cmd is None:
        return None
    printed = [f"(office: {cmd['key']})"]
    if cmd["key"] == "mail_attach":
        chosen, problem = _attachment(cmd, send, lang, printed)
        if chosen is None:
            return problem, printed
        cmd["params"]["attachment"] = chosen["path"]
        if not cmd["params"]["subject"]:
            cmd["params"]["subject"] = chosen["name"].rsplit(".", 1)[0]
    result, problem, line = _send(send, {"action": cmd["action"], "params": cmd["params"]}, lang,
                                  "office_refused")
    printed.append(line)
    if result is None:
        return problem, printed
    from voice.file_turn import say_text
    key, r = cmd["key"], result
    if key == "calendar":
        when = lang.office.get("when", {}).get(cmd["when"], cmd["when"])
        items = r.get("appointments", [])
        if not items:
            said = lang.reply("calendar_none", when=when.lower())
            return said[:1].upper() + said[1:], printed
        week = cmd["when"] == "week"
        said = [(f"{datetime.strptime(a['start'], '%Y-%m-%d %H:%M'):%A} " if week else "")
                + ("" if a["all_day"] else _clock(a["start"], lang) + " ") + a["subject"]
                for a in items[:8]]
        reply = "calendar_one" if len(items) == 1 else "calendar_items"
        return lang.reply(reply, when=when, count=len(items), items="; ".join(said)), printed
    if key in ("word_read", "word_summarise"):
        verb = "summarise" if key == "word_summarise" else "read"
        return say_text(verb, r.get("text", ""), r.get("name", ""), brain, lang, printed)
    if key == "word_add":
        return lang.reply("word_added", name=r["name"]), printed
    if key == "excel_set":
        return lang.reply("cell_set", cell=r["cell"], value=r["value"]), printed
    if key == "excel_get":
        value = str(r.get("value", "")).strip()
        return (lang.reply("cell_is", cell=r["cell"], value=value) if value
                else lang.reply("cell_empty", cell=r["cell"])), printed
    if key == "pdf":
        import time
        from voice import file_turn               # the new PDF is "it" for the next command
        file_turn._last.update(file={"name": r["pdf"], "path": r.get("path", ""), "folder": "",
                                     "modified": time.time(), "size": 0, "exact": True},
                               at=time.monotonic())
        return lang.reply("pdf_saved", name=r["pdf"]), printed
    if key == "mail_unread":
        items = r.get("messages", [])
        if not items:
            return lang.reply("mail_none"), printed
        listed = "; ".join(f"{m['sender']}: {m['subject']}" for m in items[:SHOW])
        reply = "mail_one" if r.get("unread", 0) == 1 else "mail_some"
        return lang.reply(reply, count=r.get("unread", len(items)), items=listed), printed
    if key in ("mail_read_latest", "mail_read_from", "mail_summarise_latest"):
        verb = "summarise" if key == "mail_summarise_latest" else "read"
        name = lang.reply("mail_from", sender=r.get("sender", ""), subject=r.get("subject", ""))
        return say_text(verb, r.get("body", ""), name, brain, lang, printed)
    if key in ("mail_draft", "mail_attach"):
        if r.get("attached"):
            return lang.reply("mail_drafted_with", to=r.get("to", ""), file=r["attached"]), printed
        return lang.reply("mail_drafted", to=r.get("to", "")), printed
    return None
