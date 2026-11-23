"""One spoken turn, without any audio: text in, what to say and print out.

Order of attempts:
  1. The keyword router (voice/commands.py): instant and predictable.
  2. If it understood nothing, the language model (core/brain.py).
Every action from either path goes through `send`, i.e. the hub's permission gate.
"""
import re
from dataclasses import dataclass, field

import httpx

from core.llm import LLMError
from voice.commands import describe, describe_spoken, parse_many

NOT_UNDERSTOOD = "Sorry, I did not understand that."

# Short phrases that end a conversation. Only checked when the router found no command,
# and only for short utterances, so "thanks to my sister I learned ..." is not a goodbye.
GOODBYE = re.compile(r"\b(?:thanks|thank you|that is all|thats all|goodbye|good bye|bye|"
                     r"never mind|nevermind|i am done|im done)\b")
GOODBYE_MAX_WORDS = 6


def is_goodbye(text: str) -> bool:
    clean = re.sub(r"[^a-z ]+", " ", (text or "").lower().replace("'", ""))
    words = clean.split()
    return 0 < len(words) <= GOODBYE_MAX_WORDS and bool(GOODBYE.search(" ".join(words)))


@dataclass
class TurnResult:
    spoken: str
    lines: list[str] = field(default_factory=list)   # what to print; "(...)" = side note
    source: str = "none"                              # "router", "brain", "goodbye" or "none"
    ends_conversation: bool = False                   # True: go back to waiting for the wake word


def run_requests(requests: list[dict], folders: dict[str, str], send) -> tuple[list[str], list[str]]:
    """Send each request to the hub in order. Returns (spoken parts, printed lines)."""
    spoken: list[str] = []
    printed: list[str] = []
    for request in requests:
        try:
            response = send(request)
        except httpx.HTTPError as e:
            printed.append(f"The hub is not reachable ({e}). Start it with: python -m core.run")
            spoken.append("The hub is not running.")
            break
        printed.append(describe(response))
        spoken.append(describe_spoken(response, folders))
    return spoken, printed


def handle_text(text: str, apps: list[str], folders: dict[str, str], max_commands: int,
                send, brain=None) -> TurnResult:
    if not (text or "").strip():                     # silence or noise: nothing to answer
        return TurnResult("", ["(I could not make out any words)"], "none", True)

    requests = parse_many(text, apps, folders, max_commands)
    if requests:                                     # fast path: no model involved
        spoken, printed = run_requests(requests, folders, send)
        answer = " ".join(spoken)
        if brain is not None:
            brain.remember(text, answer)             # so follow-up questions make sense
        return TurnResult(answer, printed, "router")

    if is_goodbye(text):
        said = "You're welcome." if "thank" in text.lower() else "Goodbye."
        return TurnResult(said, [said], "goodbye", True)

    if brain is None:
        return TurnResult(NOT_UNDERSTOOD, ["I did not understand that command."], "none")

    try:
        reply = brain.respond(text)
    except LLMError as e:
        return TurnResult("My language model is not available.", [str(e)], "none")

    spoken, printed = run_requests(reply.requests, folders, send)
    parts = ([reply.text] if reply.text else []) + spoken
    answer = " ".join(parts) or NOT_UNDERSTOOD
    lines = ([reply.text] if reply.text else []) + printed
    if reply.rejected:
        lines.append(f"(ignored for safety: {reply.rejected})")
    lines.append(f"(language model {reply.seconds:.1f} s)")
    brain.remember(text, answer)
    return TurnResult(answer, lines, "brain")