"""One spoken turn, without any audio: text in, what to say and print out.

Order of attempts:
  1. The keyword router (voice/commands.py): instant and predictable.
  2. If it understood nothing, the language model (core/brain.py).
Every action from either path goes through `send`, i.e. the hub's permission gate.
"""
from dataclasses import dataclass, field

import httpx

from core.llm import LLMError
from voice.commands import describe, describe_spoken, parse_many

NOT_UNDERSTOOD = "Sorry, I did not understand that."


@dataclass
class TurnResult:
    spoken: str
    lines: list[str] = field(default_factory=list)   # what to print; "(...)" = side note
    source: str = "none"                              # "router", "brain" or "none"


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
    requests = parse_many(text, apps, folders, max_commands)
    if requests:                                     # fast path: no model involved
        spoken, printed = run_requests(requests, folders, send)
        answer = " ".join(spoken)
        if brain is not None:
            brain.remember(text, answer)             # so follow-up questions make sense
        return TurnResult(answer, printed, "router")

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