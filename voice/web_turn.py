"""Websites and web searches by voice (2026-12-22), in the default browser.

    "open gmail", "go to youtube"                 -> open_website (sites in [tools.web.sites] only)
    "search YouTube for Quran recitation"         -> web_search youtube
    "google the weather in Paris", "look up Ibn Battuta on Wikipedia"

Sites come only from evi.toml; the search words are the owner's own, made safe for a link by
the hub. Each step goes through the hub (checked and logged). Matching uses the same templates
as notes and lists (voice/write_turn.py).
"""
from __future__ import annotations

import re

from core.language import CALL_WORDS, LanguagePack, words
from voice.write_turn import _folded, _original, _patterns, _send

ENGINES = ("google", "youtube", "wikipedia", "maps")


def _name(spoken: str, lang: LanguagePack, allowed: set[str]) -> str | None:
    said = " ".join(words(spoken))
    for key, names in lang.web.get("names", {}).items():
        if key in allowed and said in {" ".join(words(n)) for n in names} | {key}:
            return key
    return said if said in allowed else None


def parse(text: str, lang: LanguagePack, sites: set[str]) -> dict | None:
    table = lang.web
    if not table:
        return None
    templates = tuple((a, t) for a in ("search", "open") for t in table.get(a, ()))
    if lang.verb_last:                       # Turkish "YouTube'u aç": drop the case ending
        text = re.sub(r"(\w)['’]\w+", r"\1", text)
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
    for action, pattern in _patterns(lang.code + ":web", templates):
        m = pattern.match(sentence)
        if not m:
            continue
        slots = {k: _original(text, folded, spans, offset + m.start(k), offset + m.end(k))
                 for k in m.groupdict()}
        if action == "open":
            site = _name(slots["site"], lang, sites)
            if site:
                return {"action": "open_website", "params": {"site": site}}
            continue
        engine = "google"
        if "engine" in slots:
            engine = _name(slots["engine"], lang, set(ENGINES))
            if engine is None:
                continue
        template = pattern.pattern
        if "youtube" in template:
            engine = "youtube"
        elif "map" in template or "carte" in template or "harita" in template:
            engine = "maps"
        query = slots.get("query", "").strip()
        if query:
            return {"action": "web_search", "params": {"engine": engine, "query": query}}
    return None


def web_turn(text: str, send, lang: LanguagePack, sites: set[str]):
    """(spoken, printed lines) for a website or web search sentence, or None."""
    request = parse(text, lang, sites)
    if request is None:
        return None
    printed = [f"(web: {request['action']} {request['params']})"]
    result, problem, line = _send(send, request, lang, "web_refused")
    printed.append(line)
    if result is None:
        return problem, printed
    if request["action"] == "open_website":
        return lang.reply("web_opened", site=result["website"].capitalize()), printed
    return lang.reply("web_searched", engine=result["engine"].capitalize(),
                      query=result["searched"]), printed
