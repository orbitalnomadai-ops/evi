"""Clipboard, lock, dark mode and brightness by voice (2026-12-22).

    "read my clipboard" / "summarise my clipboard"  -> read_clipboard, then read or summarised
    "lock the screen"                               -> lock_screen
    "dark mode" / "light mode"                      -> dark_mode
    "set the brightness to 60", "brighter"          -> brightness

The clipboard's text is data, treated like a file: short texts are read word for word, long
ones summarised with no tools offered (voice/file_turn.say_text). Each step goes through the hub.
"""
from __future__ import annotations

import re

from core.language import CALL_WORDS, LanguagePack
from voice.write_turn import _folded, _original, _patterns, _send

KEYS = ("screen_summarise", "window_summarise", "screen_read", "window_read",
        "clipboard_summarise", "clipboard_read", "lock", "dark_off", "dark_on",
        "brightness_set", "brightness_up", "brightness_down")
NUMBER_WORDS = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
                "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "zero": 0,
                "half": 50, "full": 100, "max": 100, "maximum": 100}


def parse(text: str, lang: LanguagePack) -> dict | None:
    table = lang.system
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
    for key, pattern in _patterns(lang.code + ":system", templates):
        m = pattern.match(sentence)
        if not m:
            continue
        if key == "brightness_set":
            spoken = _original(text, folded, spans, offset + m.start("level"), offset + m.end("level"))
            digits = re.findall(r"\d+", spoken)
            level = int(digits[0]) if digits else NUMBER_WORDS.get(spoken.lower().split()[0], None) \
                if spoken.split() else None
            if level is None or not 0 <= level <= 100:
                continue
            return {"key": key, "action": "brightness", "params": {"change": "set", "level": level}}
        if key.startswith(("screen_", "window_")):
            which = key.split("_")[0]
            return {"key": key, "action": "read_screen",
                    "params": {"which": which, "language": table.get("ocr_language", "en-US")}}
        request = {
            "clipboard_read": ("read_clipboard", {}), "clipboard_summarise": ("read_clipboard", {}),
            "lock": ("lock_screen", {}), "dark_on": ("dark_mode", {"on": True}),
            "dark_off": ("dark_mode", {"on": False}),
            "brightness_up": ("brightness", {"change": "up"}),
            "brightness_down": ("brightness", {"change": "down"}),
        }[key]
        return {"key": key, "action": request[0], "params": request[1]}
    return None


def system_turn(text: str, send, brain, lang: LanguagePack):
    """(spoken, printed lines), or None if the sentence is not one of these."""
    cmd = parse(text, lang)
    if cmd is None:
        return None
    printed = [f"(system: {cmd['key']})"]
    result, problem, line = _send(send, {"action": cmd["action"], "params": cmd["params"]}, lang,
                                  "system_refused")
    printed.append(line)
    if result is None:
        return problem, printed
    if cmd["action"] == "read_clipboard":
        from voice.file_turn import say_text
        content = result.get("clipboard", "")
        if not content.strip():
            return lang.reply("clipboard_empty"), printed
        verb = "summarise" if cmd["key"] == "clipboard_summarise" else "read"
        name = lang.system.get("clipboard_name", "The clipboard")
        return say_text(verb, content, name, brain, lang, printed)
    if cmd["action"] == "read_screen":
        from voice.file_turn import say_text
        content = result.get("text", "")
        printed.append(f"(read the {result.get('where', 'screen')}: {len(content.split())} words)")
        if not content.strip():
            return lang.reply("screen_empty"), printed
        verb = "summarise" if cmd["key"].endswith("summarise") else "read"
        name = lang.system.get("window_name" if result.get("where") == "window" else "screen_name",
                               "The screen")
        return say_text(verb, content, name, brain, lang, printed)
    if cmd["action"] == "lock_screen":
        return lang.reply("locking"), printed
    if cmd["action"] == "dark_mode":
        return lang.reply("dark_on" if result.get("dark_mode") else "dark_off"), printed
    return lang.reply("brightness_set", level=result.get("brightness")), printed
