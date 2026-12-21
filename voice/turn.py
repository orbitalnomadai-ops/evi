"""One spoken turn, without any audio: text in, what to say and print out.

Order of attempts:
  1. The keyword router (voice/commands.py): instant and predictable.
  2. If it understood nothing, the language model (core/brain.py).
Every action from either path goes through `send`, i.e. the hub's permission gate.
Fixed sentences come from the language pack (English when none is given).
"""
import re
from dataclasses import dataclass, field

import httpx

from core.brain import blocked_word, near_blocked_word
from core.religion import religious_reply
from core.language import LanguagePack, default_language, find_switch, fold, words
from core.llm import LLMError
from voice.commands import describe, describe_spoken, parse_many

NOT_UNDERSTOOD = default_language().reply("not_understood")

# Goodbye phrases are only checked when the router found no command, and only for short
# utterances, so "thanks to my sister I learned ..." is not a goodbye.
GOODBYE_MAX_WORDS = 6


def is_goodbye(text: str, lang: LanguagePack | None = None) -> bool:
    lang = lang or default_language()
    said = words(re.sub(r"['’]", "", text or ""))     # "that's all" -> "thats all"
    return 0 < len(said) <= GOODBYE_MAX_WORDS and bool(lang.goodbye.search(" ".join(said)))


@dataclass
class TurnResult:
    spoken: str
    lines: list[str] = field(default_factory=list)   # what to print; "(...)" = side note
    source: str = "none"   # router, brain, religion, connection, goodbye, switch, ignored, none
    ends_conversation: bool = False         # True: go back to waiting for the wake word
    switch_to: str | None = None            # a language code: the caller switches language


SWITCH_NOTICES = {"online": "went_online", "offline": "went_offline", "cap": "cap_reached"}


def connection_reply(command: str, brain, lang: LanguagePack) -> str:
    """What EVI says to "go online", "go offline" or "how much did I spend?"."""
    hybrid = getattr(brain, "hybrid", None)
    if hybrid is None or hybrid.online is None:
        return lang.reply("no_online")
    if command == "spend":
        total = hybrid.spend.this_month() if hybrid.spend else None
        return lang.reply("spend_report", cost=lang.money(total.dollars if total else 0.0),
                          calls=total.answers if total else 0, cap=lang.money(hybrid.cap))
    hybrid.set_mode("local" if command == "offline" else "auto")
    return lang.reply(f"use_{command}")


def run_requests(requests: list[dict], folders: dict[str, str], send,
                 lang: LanguagePack | None = None) -> tuple[list[str], list[str]]:
    """Send each request to the hub in order. Returns (spoken parts, printed lines)."""
    lang = lang or default_language()
    spoken: list[str] = []
    printed: list[str] = []
    for request in requests:
        try:
            response = send(request)
        except httpx.HTTPError as e:
            printed.append(f"The hub is not reachable ({e}). Start it with: python -m core.run")
            spoken.append(lang.reply("hub_down"))
            break
        printed.append(describe(response))
        spoken.append(describe_spoken(response, folders, lang))
    return spoken, printed


def handle_text(text: str, apps: list[str], folders: dict[str, str], max_commands: int,
                send, brain=None, lang: LanguagePack | None = None,
                languages: dict[str, LanguagePack] | None = None) -> TurnResult:
    """languages: every pack EVI can switch to ({"en": ..., "fr": ...}); None = no switching."""
    lang = lang or default_language()
    if not (text or "").strip():                     # silence or noise: nothing to answer
        return TurnResult("", ["(I could not make out any words)"], "none", True)
    made_up = lang.made_up(text, apps)               # noise turned into words: never act on it
    if made_up:
        return TurnResult("", [f"(ignored: {made_up})"], "ignored", True)

    if languages:                                    # "Evi, parle français": checked first
        target = find_switch(text, languages.values())
        if target in languages:
            said = languages[target].reply("switched")
            return TurnResult(said, [said, f"(language: {languages[target].name})"], "switch",
                              switch_to=target)

    # "Yes" / "no" to "Shall I try online?": straight to the brain, which asked.
    if brain is not None and getattr(brain, "offering", False) and lang.yes_or_no(text) \
            and not blocked_word(text, lang):
        return brain_turn(text, folders, send, brain, lang)

    # "Evi, go offline", "how much did I spend?". Never with a blocked word in the sentence.
    command = lang.connection_command(text)
    if command and not blocked_word(text, lang):
        said = connection_reply(command, brain, lang)
        return TurnResult(said, [said], "connection")

    # A language whose blocked words are not reviewed yet runs no tools (fail closed).
    # A sentence with a blocked word ("delete ... and open notepad") skips the router too:
    # no tool at all runs for it, the same rule the model's proposals follow.
    # Near-misses ("suprime" for "supprime", as Whisper wrote it on 2026-12-21) skip it as well.
    blocked = None
    if lang.tools_allowed:
        exact = blocked_word(text, lang)
        blocked = f"'{exact}'" if exact else near_blocked_word(text, lang)
    requests = (parse_many(text, apps, folders, max_commands, lang)
                if lang.tools_allowed and not blocked else [])
    if requests:                                     # fast path: no model involved
        spoken, printed = run_requests(requests, folders, send, lang)
        answer = " ".join(spoken)
        if brain is not None:
            brain.remember(text, answer)             # so follow-up questions make sense
        return TurnResult(answer, printed, "router")

    if is_goodbye(text, lang):
        thanked = any(w in fold(text) for w in lang.thanks_words)
        said = lang.reply("welcome" if thanked else "goodbye")
        return TurnResult(said, [said], "goodbye", True)

    not_understood = lang.reply("not_understood")
    if brain is None:
        religious = religious_reply(text, lang)      # with a brain, Brain.respond does this
        if religious:
            return TurnResult(religious.spoken, [religious.spoken, religious.note], "religion")
        if blocked:
            return TurnResult(lang.reply("cannot"),
                              [f"(ignored for safety: request contains {blocked})"], "none")
        return TurnResult(not_understood, ["I did not understand that command."], "none")
    return brain_turn(text, folders, send, brain, lang)


def brain_turn(text: str, folders: dict[str, str], send, brain, lang: LanguagePack) -> TurnResult:
    """The language model's part of a turn: its answer, its checked actions, and notes."""
    not_understood = lang.reply("not_understood")
    try:
        reply = brain.respond(text)
    except LLMError as e:
        return TurnResult(lang.reply("llm_down"), [str(e)], "none")

    spoken, printed = run_requests(reply.requests, folders, send, lang)
    change = brain.connection_change() if hasattr(brain, "connection_change") else None
    notice = [lang.reply(SWITCH_NOTICES[change])] if change else []
    parts = notice + ([reply.text] if reply.text else []) + spoken
    answer = " ".join(parts) or not_understood
    lines = notice + ([reply.text] if reply.text else []) + printed
    if reply.rejected:
        lines.append(f"(ignored for safety: {reply.rejected})")
    if reply.note:
        lines.append(reply.note)
    hybrid = getattr(brain, "hybrid", None)
    if hybrid is not None and not reply.note:
        lines.append(f"(language model {hybrid.state}: {hybrid.model_name}, {reply.seconds:.1f} s"
                     + (f"; {hybrid.last_problem}" if change in ("offline",) and hybrid.last_problem else "")
                     + ")")
    else:
        lines.append(f"(language model {reply.seconds:.1f} s)")
    brain.remember(text, answer)                     # religious turns are not kept
    return TurnResult(answer, lines, "religion" if reply.note else "brain")
