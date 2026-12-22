"""One spoken turn, without any audio: text in, what to say and print out.

Order of attempts:
  0. Emergency stop / resume, then an answer EVI is waiting for (yes/no, a typed PIN).
  1. The keyword router (voice/commands.py): instant and predictable.
  2. If it understood nothing, the language model (core/brain.py).
Every action from either path goes through `send`, i.e. the hub's permission gate.
Fixed sentences come from the language pack (English when none is given).
"""
import re
import time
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
    hub_stopped: bool | None = None         # True/False when this turn stopped or resumed the hub
    then: object = None                     # () -> (spoken, printed): run after speaking (routines)


ANSWER_SECONDS = 60.0     # like the hub: a question EVI asked is forgotten after this long


@dataclass
class Session:
    """What EVI is waiting for between turns (roadmap 8): a yes/no for an action, or a typed PIN.
    hub: core.hub_client.Hub (confirm, stop, resume). clock: for tests."""
    hub: object
    waiting: str | None = None        # "confirm", "pin" (for an action) or "resume_pin"
    pending_id: str | None = None
    since: float = 0.0
    clock: callable = time.monotonic
    after: object = None              # a workflow's remaining steps, run after the owner's yes

    def wait_for(self, what: str, pending_id: str | None = None) -> None:
        self.waiting, self.pending_id, self.since = what, pending_id, self.clock()

    def clear(self) -> None:
        self.waiting = self.pending_id = None
        self.after = None

    def current(self) -> str | None:
        """What EVI waits for, or None once it has expired."""
        if self.waiting and self.clock() - self.since > ANSWER_SECONDS:
            self.clear()
        return self.waiting

    @property
    def secret(self) -> bool:
        """True while the next typed text is a PIN: never printed, shown or remembered."""
        return self.current() in ("pin", "resume_pin")

    def cancel(self) -> None:
        """Say no to a waiting action (end of a conversation, or another question came)."""
        if self.waiting in ("confirm", "pin") and self.pending_id:
            try:
                self.hub.confirm(self.pending_id, False)
            except httpx.HTTPError:
                pass
        self.clear()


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
                 lang: LanguagePack | None = None,
                 session: Session | None = None) -> tuple[list[str], list[str]]:
    """Send each request to the hub in order. Returns (spoken parts, printed lines).
    With a session, an action that needs a yes or a PIN is asked about, and later ones wait."""
    lang = lang or default_language()
    spoken: list[str] = []
    printed: list[str] = []
    for i, request in enumerate(requests):
        try:
            response = send(request)
        except httpx.HTTPError as e:
            printed.append(f"The hub is not reachable ({e}). Start it with: python -m core.run")
            spoken.append(lang.reply("hub_down"))
            break
        printed.append(describe(response))
        status = response.get("status")
        if session is not None and status in ("needs_confirmation", "needs_pin"):
            if status == "needs_confirmation":
                session.wait_for("confirm", response["pending_id"])
                what = lang.describe_action(response.get("action", request.get("action", "")),
                                            response.get("params", request.get("params", {})))
                spoken.append(lang.reply("confirm_ask", what=what))
            else:
                session.wait_for("pin", response["pending_id"])
                spoken.append(lang.reply("pin_ask"))
            if requests[i + 1:]:
                printed.append(f"(not done, ask again afterwards: {requests[i + 1:]})")
            break
        spoken.append(lang.reply("is_stopped") if status == "stopped"
                      else describe_spoken(response, folders, lang))
    return spoken, printed


PIN_REPLIES = {"pin_wrong": "pin_wrong", "pin_wait": "pin_wait", "expired": "expired",
               "stopped": "is_stopped", "declined": "declined"}


def voice_refused(voice_ok, lang: LanguagePack, key: str = "voice_not_recognised") -> TurnResult | None:
    """Speaker verification (roadmap 13). voice_ok() -> (accepted, score) for this turn's sound,
    or voice_ok is None (typed, or the check is off). A TurnResult when the voice is refused."""
    if voice_ok is None:
        return None
    accepted, score = voice_ok()
    if accepted:
        return None
    said = lang.reply(key)
    return TurnResult(said, [said, f"(voice check: score {score:.2f}, not the owner's voice)"],
                      "voice", True)


def control_turn(command: str, session: Session, lang: LanguagePack,
                 voice_ok=None) -> TurnResult:
    """ "Evi, stop" or "Evi, resume". The stop always ends the conversation."""
    if command == "stop":
        session.clear()                 # the hub cancels whatever was waiting
        try:
            session.hub.stop()
        except httpx.HTTPError as e:    # no hub: nothing can run anyway
            said = lang.reply("stopped")
            return TurnResult(said, [said, f"(the hub is not reachable: {e})"], "control", True,
                              hub_stopped=True)
        said = lang.reply("stopped")
        return TurnResult(said, [said, "(emergency stop: every action refused until resumed)"],
                          "control", True, hub_stopped=True)
    refused = voice_refused(voice_ok, lang, "voice_not_recognised_stopped")   # anyone may stop
    if refused:
        return refused
    try:
        answer = session.hub.resume()
    except httpx.HTTPError as e:
        return TurnResult(lang.reply("hub_down"), [str(e)], "control")
    if answer.get("status") == "needs_pin":
        session.wait_for("resume_pin")
        said = lang.reply("pin_ask")
        return TurnResult(said, [said], "control", True)   # the bar's typing is read between turns
    return resume_answer(answer, session, lang)


def resume_answer(answer: dict, session: Session, lang: LanguagePack) -> TurnResult:
    status = answer.get("status")
    if status == "running":
        session.clear()
        said = lang.reply("resumed")
        return TurnResult(said, [said], "control", hub_stopped=False)
    if status == "pin_wrong":                  # try again: still waiting for the PIN
        session.wait_for("resume_pin")
    else:
        session.clear()
    said = lang.reply(PIN_REPLIES.get(status, "pin_wrong"))
    return TurnResult(said, [said, f"(resume: {status})"], "control", True)


def answer_turn(text: str, typed: bool, session: Session, folders: dict[str, str],
                lang: LanguagePack, voice_ok=None) -> TurnResult | None:
    """The owner answers what EVI asked. None: not an answer, so the turn goes on as usual
    (a waiting action is then cancelled: only a clear yes runs it)."""
    waiting = session.current()
    if waiting is None:
        return None
    unsafe = blocked_word(text, lang)
    answer = None if unsafe else lang.yes_or_no(text)
    if waiting == "confirm":
        if answer is None:
            session.cancel()
            return None
        if answer == "yes":         # a stranger's "yes" leaves the question waiting (60 s)
            refused = voice_refused(None if typed else voice_ok, lang)
            if refused:
                return refused
        pid, after = session.pending_id, session.after
        session.clear()
        try:
            response = session.hub.confirm(pid, answer == "yes")
        except httpx.HTTPError as e:
            return TurnResult(lang.reply("hub_down"), [str(e)], "confirm")
        status = response.get("status")
        said = (lang.reply(PIN_REPLIES[status]) if status in PIN_REPLIES
                else describe_spoken(response, folders, lang))
        ran = answer == "yes" and status in ("approved", "allowed") and response.get("executed", True)
        if after is not None and not ran:            # a workflow's other steps: not run
            said = f"{said} {lang.reply('workflow_rest_cancelled')}".strip()
        return TurnResult(said, [said, f"(confirmation: {status})"], "confirm",
                          then=after if ran else None)
    # waiting for a PIN: typed only
    if answer == "no" or (typed and fold(text) in ("cancel", "annuler", "iptal")):
        session.cancel()
        said = lang.reply("declined")
        return TurnResult(said, [said], "confirm", True)
    if not typed:
        said = lang.reply("pin_typed_only")
        return TurnResult(said, [said, "(spoken input is never used as a PIN)"], "confirm", True)
    pin = text.strip()
    try:
        if waiting == "resume_pin":
            return resume_answer(session.hub.resume(pin), session, lang)
        pid = session.pending_id
        session.clear()
        response = session.hub.confirm(pid, True, pin)
    except httpx.HTTPError as e:
        session.clear()
        return TurnResult(lang.reply("hub_down"), [str(e)], "confirm")
    status = response.get("status")
    said = (lang.reply(PIN_REPLIES[status]) if status in PIN_REPLIES
            else describe_spoken(response, folders, lang))
    return TurnResult(said, [said, f"(PIN: {status})"], "confirm", True,
                      hub_stopped=True if status == "pin_wait" else None)


DOCUMENT_APPS = ("word", "excel", "powerpoint", "acrobat")   # also file types: see below


def exact_turn(text: str, apps: list[str], folders: dict[str, str], max_commands: int,
               send, brain, lang: LanguagePack, session: Session | None = None) -> TurnResult | None:
    """One exact command (no model planning): the keyword router, then notes and lists, Office
    and mail, system controls, websites and files. None: the sentence is none of these.
    Only called when the language allows tools and the sentence has no blocked word."""
    requests = parse_many(text, apps, folders, max_commands, lang)
    # "Open the letter word document": the router hears the Word app, but a file type plus other
    # name words means a file. The file search goes first; Word opens only if no file is found.
    if len(requests) == 1 and requests[0]["action"] == "open_app" \
            and requests[0]["params"]["name"] in DOCUMENT_APPS:
        from voice.file_turn import file_turn, parse as parse_file
        wanted = parse_file(text, lang, folders)
        if wanted and wanted["verb"] == "open" and wanted["type"] and wanted["query"]:
            answer = file_turn(text, folders, send, brain, lang)
            if answer is not None:
                said, printed = answer
                lines = [l if l.startswith("(") else f"(hub: {l})" for l in printed if l] + [said]
                return TurnResult(said, lines, "files")
    if requests:                                     # fast path: no model involved
        spoken, printed = run_requests(requests, folders, send, lang, session)
        answer = " ".join(s for s in spoken if s)
        if brain is not None:
            brain.remember(text, answer)             # so follow-up questions make sense
        return TurnResult(answer, printed, "router")

    # Files: "find my CV", "open the budget spreadsheet", "read notes.txt", "summarise the report",
    # "what's on my desktop?". Each step through the hub; what a file says is only summarised,
    # with no tools offered (voice/file_turn.py). Never with a blocked word.
    if True:
        # Notes, lists and new documents first: "read my notes" is EVI's notes, not a file search
        from voice.write_turn import write_turn
        answer = write_turn(text, send, lang)
        if answer is not None:
            said, printed = answer
            return TurnResult(said, printed + [said], "writing")
        # Word, Excel, calendar and mail (voice/office_turn.py)
        from voice.office_turn import office_turn
        answer = office_turn(text, send, brain, lang)
        if answer is not None:
            said, printed = answer
            return TurnResult(said, printed + [said], "office")
        # Clipboard, lock, dark mode, brightness (voice/system_turn.py)
        from voice.system_turn import system_turn
        answer = system_turn(text, send, brain, lang)
        if answer is not None:
            said, printed = answer
            return TurnResult(said, printed + [said], "system")
        # Websites and searches: "open gmail", "search YouTube for ..." (voice/web_turn.py)
        from core.config import load_config
        from voice.web_turn import web_turn
        sites = set(load_config().get("tools", {}).get("web", {}).get("sites", {}))
        answer = web_turn(text, send, lang, sites)
        if answer is not None:
            said, printed = answer
            return TurnResult(said, printed + [said], "web")
        from voice.file_turn import file_turn
        answer = file_turn(text, folders, send, brain, lang)
        if answer is not None:
            said, printed = answer
            if brain is not None:
                brain.remember(text, said)
            # hub lines in brackets; the spoken reply is the one "EVI:" line
            lines = [l if l.startswith("(") else f"(hub: {l})" for l in printed if l] + [said]
            return TurnResult(said, lines, "files")

    return None


def handle_text(text: str, apps: list[str], folders: dict[str, str], max_commands: int,
                send, brain=None, lang: LanguagePack | None = None,
                languages: dict[str, LanguagePack] | None = None,
                session: Session | None = None, typed: bool = False, prayer=None,
                reminders=None, voice_ok=None, routines=None) -> TurnResult:
    """languages: every pack EVI can switch to ({"en": ..., "fr": ...}); None = no switching.
    session: emergency stop, yes/no and PIN (roadmap 8); None = the hub's questions are only
    reported. typed: the text came from the bar's keyboard (needed for a PIN).
    prayer: a core.prayer_clock.PrayerClock; its calculated answers come before the religion rule.
    reminders: a core.reminders.Reminders ("remind me in 20 minutes to ...", "set a timer").
    voice_ok: () -> (accepted, score) for this turn's sound (speaker verification); asked only
    for a "yes" to EVI's question and for "Evi, resume". None: typed, or the check is off.
    routines: a core.routines.Routines ("Evi, good morning": the owner's fixed steps)."""
    if typed:
        voice_ok = None
    lang = lang or default_language()
    if session is not None and session.secret and typed:
        # a typed PIN: checked before anything else, never shown, never sent to the model
        return answer_turn(text, True, session, folders, lang)
    if not (text or "").strip():                     # silence or noise: nothing to answer
        return TurnResult("", ["(I could not make out any words)"], "none", True)
    made_up = lang.made_up(text, apps)               # noise turned into words: never act on it
    if made_up:
        return TurnResult("", [f"(ignored: {made_up})"], "ignored", True)

    if session is not None:                          # "Evi, stop": before everything else
        command = lang.control_command(text)
        if command:
            return control_turn(command, session, lang, voice_ok)
        answer = answer_turn(text, typed, session, folders, lang, voice_ok)
        if answer is not None:
            return answer

    if languages:                                    # "Evi, parle français": checked first
        target = find_switch(text, languages.values())
        if target in languages:
            said = languages[target].reply("switched")
            return TurnResult(said, [said, f"(language: {languages[target].name})"], "switch",
                              switch_to=target)

    # "Yes" / "no" to "Shall I try online?": straight to the brain, which asked.
    if brain is not None and getattr(brain, "offering", False) and lang.yes_or_no(text) \
            and not blocked_word(text, lang):
        if lang.yes_or_no(text) == "yes":       # going online costs money: the owner's yes only
            refused = voice_refused(voice_ok, lang)
            if refused:
                return refused
        return brain_turn(text, folders, send, brain, lang, session)

    # "Evi, go offline", "how much did I spend?". Never with a blocked word in the sentence.
    command = lang.connection_command(text)
    if command and not blocked_word(text, lang):
        said = connection_reply(command, brain, lang)
        return TurnResult(said, [said], "connection")

    # Questions about EVI itself ("what can you do?", "where are my notes?"): fixed answers from the
    # pack with the real settings, never the model's words, and no tool (core/about.py).
    if not blocked_word(text, lang):
        from core.about import answer as about_answer
        from core.config import load_config
        found = about_answer(text, lang, load_config(), languages)
        if found is not None:
            topic_name, said = found
            return TurnResult(said, [f"(about EVI: {topic_name})", said], "about")

    # Routines: the owner's own fixed steps, never the model's. "Yes" / "no" to "Shall I run your
    # morning routine?" (asked at its set time; the yes is voice-checked), or the routine's
    # phrase said on its own ("Evi, good morning"). Never with a blocked word.
    if routines is not None and not blocked_word(text, lang):
        offered = routines.offer()
        answer = lang.yes_or_no(text) if offered is not None else None
        if answer == "no":
            routines.offered = None
            said = lang.reply("routine_declined")
            return TurnResult(said, [said], "routine")
        routine = offered if answer == "yes" else routines.find(text, lang)
        if routine is not None:
            if answer == "yes":                      # a stranger's yes leaves the question
                refused = voice_refused(voice_ok, lang)
                if refused:
                    return refused
                routines.offered = None
            said, lines, then = routines.turn(routine, send, lang, session, folders)
            return TurnResult(said, lines, "routine", then=then)

    # "Remind me in 20 minutes to ...", "set a timer for 5 minutes": read by fixed rules and
    # stored on the laptop; the reminder repeats only the owner's own words and runs no tool, so
    # it comes before the religion rule ("remind me at 9 to pray"). Never with a blocked word.
    if reminders is not None and not blocked_word(text, lang):
        said = reminders.answer(text, lang)
        if said:
            return TurnResult(said, [said], "reminder")

    # "When is Asr?", "next prayer", "I am in Medina": calculated on the laptop, not the model's
    # words, so they come before the religious-content rule. Never with a blocked word.
    if prayer is not None and not blocked_word(text, lang):
        said = prayer.answer(text, lang)
        if said:
            return TurnResult(said, [said], "prayer")

    # A language whose blocked words are not reviewed yet runs no tools (fail closed).
    # A sentence with a blocked word ("delete ... and open notepad") skips the router too:
    # no tool at all runs for it, the same rule the model's proposals follow.
    # Near-misses ("suprime" for "supprime", as Whisper wrote it on 2026-12-21) skip it as well.
    blocked = None
    if lang.tools_allowed:
        exact = blocked_word(text, lang)
        blocked = f"'{exact}'" if exact else near_blocked_word(text, lang)
    if lang.tools_allowed and not blocked:
        # Several commands joined by "then" ("save this as PDF, then draft an email to Ahmet with
        # it"): each step a known command, run in order through the hub (voice/workflow.py).
        from voice.workflow import workflow_turn
        flow = workflow_turn(text, apps, folders, max_commands, send, brain, lang, session)
        if flow is not None:
            return flow
        answer = exact_turn(text, apps, folders, max_commands, send, brain, lang, session)
        if answer is not None:
            return answer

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
    return brain_turn(text, folders, send, brain, lang, session)


def brain_turn(text: str, folders: dict[str, str], send, brain, lang: LanguagePack,
               session: Session | None = None) -> TurnResult:
    """The language model's part of a turn: its answer, its checked actions, and notes."""
    not_understood = lang.reply("not_understood")
    try:
        reply = brain.respond(text)
    except LLMError as e:
        return TurnResult(lang.reply("llm_down"), [str(e)], "none")

    spoken, printed = run_requests(reply.requests, folders, send, lang, session)
    change = brain.connection_change() if hasattr(brain, "connection_change") else None
    notice = [lang.reply(SWITCH_NOTICES[change])] if change else []
    parts = notice + ([reply.text] if reply.text else []) + [s for s in spoken if s]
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
