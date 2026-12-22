"""Workflows (2026-12-22, owner approved the design): several known commands in one sentence.

    "save this as PDF, then draft an email to Ahmet with it"
    "find the March invoice and then summarise it"
    "kaydet ... sonra ...", "... puis ..."

The sentence is cut at the pack's joining words ([workflow] joiners: "then", "and then",
"after that"; a plain "and" is not one, it belongs to commands like "open notepad and
calculator"). Each part must be a command EVI already knows exactly (router, notes and lists,
Office and mail, system controls, websites, files); the language model never plans steps.
At most 5 steps, run one after another, each through the hub with the usual risk tiers.
The file a step finds or makes is "it" for the next. The first step that does not work stops
the rest. A step that needs the owner's yes (MEDIUM) asks, and the rest waits for that yes.
"""
from __future__ import annotations

MAX_STEPS = 5
FAILED = {"blocked", "denied", "error", "refused", "stopped", "unknown"}


def split_steps(text: str, lang) -> list[str]:
    """The sentence's parts between joining words, in the original spelling. One part if none."""
    from voice.write_turn import _folded
    joiners = sorted((tuple(j.split()) for j in lang.workflow.get("joiners", ()) if j.split()),
                     key=len, reverse=True)
    if not joiners:
        return [text]
    folded, spans = _folded(text)
    said = folded.split()
    parts, begin, i = [], 0, 0
    while i < len(said):
        hit = next((j for j in joiners if tuple(said[i:i + len(j)]) == j), None)
        if hit is None:
            i += 1
            continue
        if i > begin:
            parts.append(text[spans[begin][0]:spans[i - 1][1]].strip(" ,;"))
        i += len(hit)
        begin = i
    if begin < len(said):
        parts.append(text[spans[begin][0]:spans[-1][1]].strip(" ,;"))
    return [p for p in parts if p] or [text]


def recognise(part: str, apps, folders, max_commands, lang) -> str | None:
    """Which kind of exact command a part is, checked without running anything; None if none."""
    from core.config import load_config
    from voice.commands import parse_many
    from voice import file_turn, office_turn, system_turn, web_turn, write_turn
    if parse_many(part, apps, folders, max_commands, lang):
        return "router"
    if write_turn.parse(part, lang):
        return "writing"
    if office_turn.parse(part, lang):
        return "office"
    if system_turn.parse(part, lang):
        return "system"
    sites = set(load_config().get("tools", {}).get("web", {}).get("sites", {}))
    if web_turn.parse(part, lang, sites):
        return "web"
    if file_turn.parse_search(part, lang) or file_turn.parse(part, lang, folders):
        return "files"
    return None


class _Recorder:
    """Passes each request to the hub and keeps what came back, to see if a step worked."""

    def __init__(self, send):
        self.send, self.calls = send, []

    def __call__(self, request):
        try:
            response = self.send(request)
        except Exception:
            self.calls.append((request, {"status": "error"}))
            raise
        self.calls.append((request, response))
        return response


def _outcome(calls) -> str:
    """'ok', 'failed' or 'waiting' (the hub asks for a yes or a PIN) for one step's calls."""
    if not calls:
        return "failed"                       # nothing ran: no file for "it", nothing found ...
    for request, response in calls:
        status = response.get("status") if isinstance(response, dict) else "error"
        if status in ("needs_confirmation", "needs_pin"):
            return "waiting"
        if status in FAILED or not response.get("executed", status == "allowed"):
            return "failed"
        result = response.get("result") or {}
        if request.get("action") in ("find_files", "search_files") and not result.get("found"):
            return "failed"
    return "ok"


def workflow_turn(text, apps, folders, max_commands, send, brain, lang, session=None):
    """A TurnResult for a sentence of joined commands, or None if it is not a workflow (fewer
    than two parts are known commands: a mail body with "then" in it stays one command)."""
    from voice.turn import TurnResult
    parts = split_steps(text, lang)
    if len(parts) < 2:
        return None
    kinds = [recognise(p, apps, folders, max_commands, lang) for p in parts]
    if sum(1 for k in kinds if k) < 2:
        return None
    if len(parts) > MAX_STEPS:
        said = lang.reply("workflow_too_long", count=MAX_STEPS)
        return TurnResult(said, [f"(workflow: {len(parts)} steps, refused)", said], "workflow")
    for n, (part, kind) in enumerate(zip(parts, kinds), 1):
        if kind is None:
            said = lang.reply("workflow_unknown", step=n, part=part)
            return TurnResult(said, [f"(workflow: step {n} is not a known command)", said],
                              "workflow")
    from voice import file_turn
    file_turn._last.update(file=None, at=0.0)        # "it" means a file from this workflow
    spoken, lines = run_steps(list(enumerate(parts, 1)), apps, folders, max_commands, send,
                              brain, lang, session)
    lines.insert(0, f"(workflow: {len(parts)} steps: {', '.join(kinds)})")
    return TurnResult(" ".join(spoken), lines, "workflow")


def run_steps(steps, apps, folders, max_commands, send, brain, lang, session):
    """Runs (number, part) steps in order. Returns (spoken parts, printed lines). A step that
    waits for the owner's yes leaves the rest in session.after, run once the yes is given."""
    from voice.turn import exact_turn
    spoken, lines = [], []
    for i, (n, part) in enumerate(steps):
        recorder = _Recorder(send)
        result = exact_turn(part, apps, folders, max_commands, recorder, brain, lang, session)
        outcome = "failed" if result is None else _outcome(recorder.calls)
        lines.append(f"(step {n}: {part!r}: {outcome})")
        if result is not None:
            lines += [l for l in result.lines if l]
            if result.spoken:
                spoken.append(result.spoken)
        rest = steps[i + 1:]
        if outcome == "failed":
            if rest:
                spoken.append(lang.reply("workflow_failed", step=n))
            return spoken, lines
        if outcome == "waiting":
            if rest and session is not None:
                session.after = lambda: _resume(rest, apps, folders, max_commands, send, brain,
                                                lang, session)
            elif rest:
                spoken.append(lang.reply("workflow_failed", step=n))
            return spoken, lines
    return spoken, lines


def _resume(rest, apps, folders, max_commands, send, brain, lang, session):
    """After the owner's yes: the steps that waited, as (spoken, printed) for TurnResult.then."""
    spoken, lines = run_steps(rest, apps, folders, max_commands, send, brain, lang, session)
    return " ".join(spoken), lines
