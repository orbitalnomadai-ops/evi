"""Routines (roadmap 11, owner approved 2026-12-22): one phrase runs a fixed list of steps.

The owner writes every routine in config/evi.toml; the model never makes or changes one:

    [routines.morning]
    say   = { en = ["good morning"], fr = ["bonjour evi"], tr = ["günaydın"] }
    at    = "07:00"        # optional: started at this time
    days  = "weekdays"     # daily, weekdays or a day name (monday ... sunday); default daily
    steps = ["time_date", "prayer_today", "reminders_today", "say Have a good day.",
             "open notepad", "wait 2", "maximize notepad"]

Steps
  spoken, change nothing: time_date, prayer_today, prayer_left, next_prayer, reminders_today,
      reminders_tomorrow, say <your own sentence>
  actions, low risk only, each sent through the hub (checked and audit-logged): open <app>,
      switch_to <app>, maximize / minimize / restore <app>, volume <0-100> / up / down / mute,
      media play_pause / next / previous, system_stats
  wait <1-10 seconds>: between actions, so an app can open before the next step

Rules
  - Checked when EVI starts: an unknown step, an app that is not allowed, a step that is not low
    risk, or more than MAX_STEPS steps: the whole routine is refused, with the reason printed.
  - Said on its own: the whole sentence must be the phrase ("Evi, good morning"), so "good
    morning, how are you?" is normal chat. Never with a blocked word.
  - EVI says the spoken part first, then runs the actions; a failed action does not stop the
    others, and EVI says at the end which ones did not work. The emergency stop ends it.
  - At a set time: a routine with only spoken steps is said; one with actions first asks
    "Shall I run your morning routine?" and only the owner's spoken yes runs it (voice check).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import httpx

from core.language import CALL_WORDS, LanguagePack, words
from core.policy import ACTION_RISK, Risk

MAX_STEPS = 12
MAX_WAIT = 10
MAX_SAY = 200
ASK_SECONDS = 60.0          # "Shall I run your morning routine?" waits this long for a yes
LATE = timedelta(minutes=2)  # a timed routine more than this late (laptop asleep) is skipped
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

SPOKEN = ("time_date", "prayer_today", "prayer_left", "next_prayer", "reminders_today",
          "reminders_tomorrow")
APP_STEPS = {"open": ("open_app", None), "switch_to": ("switch_to_app", None),
             "maximize": ("window_size", "maximize"), "minimize": ("window_size", "minimize"),
             "restore": ("window_size", "restore")}
MEDIA = ("play_pause", "next", "previous")
VOLUME = ("up", "down", "mute")


class RoutineError(ValueError):
    pass


@dataclass
class Step:
    kind: str                     # "spoken", "say", "action" or "wait"
    name: str                     # time_date ..., the sentence, the action, or seconds as text
    params: dict = field(default_factory=dict)

    @property
    def action(self) -> bool:
        return self.kind in ("action", "wait")


@dataclass
class Routine:
    name: str
    phrases: dict[str, list[str]]     # language code -> folded phrases
    steps: list[Step]
    at: tuple[int, int] | None = None
    days: str = "daily"
    titles: dict[str, str] = field(default_factory=dict)   # how EVI names it, per language

    @property
    def has_actions(self) -> bool:
        return any(s.kind == "action" for s in self.steps)

    def first_phrase(self, code: str) -> str:
        """For the bar's menu: a phrase in this language, else any."""
        for phrases in [self.phrases.get(code, [])] + list(self.phrases.values()):
            if phrases:
                return phrases[0]
        return ""


def parse_step(text: str, apps: list[str]) -> Step:
    """One step as the owner wrote it. RoutineError says what is wrong."""
    text = str(text).strip()
    head, _, rest = text.partition(" ")
    key, rest = head.lower(), rest.strip()
    if key in SPOKEN and not rest:
        return Step("spoken", key)
    if key == "say":
        if not rest or len(rest) > MAX_SAY:
            raise RoutineError(f"'say' needs a sentence of 1 to {MAX_SAY} characters")
        return Step("say", rest)
    if key == "wait":
        try:
            seconds = float(rest)
        except ValueError:
            raise RoutineError("'wait' needs a number of seconds") from None
        if not 0 < seconds <= MAX_WAIT:
            raise RoutineError(f"'wait' is 1 to {MAX_WAIT} seconds")
        return Step("wait", str(seconds))
    if key in APP_STEPS:
        app = rest.lower()
        if app not in apps:
            raise RoutineError(f"'{app}' is not an allowed app ({', '.join(apps)})")
        action, how = APP_STEPS[key]
        return Step("action", action, {"name": app, **({"how": how} if how else {})})
    if key == "volume":
        if rest in VOLUME:
            return Step("action", "volume", {"change": rest})
        if rest.isdigit() and 0 <= int(rest) <= 100:
            return Step("action", "volume", {"change": "set", "level": int(rest)})
        raise RoutineError("'volume' takes 0 to 100, up, down or mute")
    if key == "media":
        if rest not in MEDIA:
            raise RoutineError(f"'media' takes {', '.join(MEDIA)}")
        return Step("action", "media", {"key": rest})
    if key == "system_stats" and not rest:
        return Step("action", "system_stats")
    if key in ("close", "type", "press", "delete"):
        raise RoutineError(f"'{key}' is not allowed in a routine: it needs a confirmation or is "
                           "too risky to run unattended")
    raise RoutineError(f"unknown step '{text}'")


def parse_routine(name: str, table: dict, apps: list[str]) -> Routine:
    steps_in = table.get("steps", [])
    if not isinstance(steps_in, list) or not steps_in:
        raise RoutineError("no steps")
    if len(steps_in) > MAX_STEPS:
        raise RoutineError(f"{len(steps_in)} steps, at most {MAX_STEPS}")
    steps = [parse_step(s, apps) for s in steps_in]
    for s in steps:                            # the risk table decides, never the routine
        if s.kind == "action" and ACTION_RISK.get(s.name) != Risk.LOW:
            raise RoutineError(f"'{s.name}' is not a low-risk action")
    said = table.get("say", {})
    if isinstance(said, list):                 # say = ["good morning"]: any language
        said = {"*": said}
    phrases = {}                               # call words ("Evi") are not part of a phrase
    for code, ps in said.items():
        bare = [" ".join(w for w in words(p) if w not in CALL_WORDS) for p in ps]
        phrases[code] = [b for b in bare if b]
    at = None
    if table.get("at"):
        try:
            hour, minute = (int(x) for x in str(table["at"]).split(":"))
            assert 0 <= hour < 24 and 0 <= minute < 60
        except (ValueError, AssertionError):
            raise RoutineError(f"'at' must be a time like \"07:00\", not {table['at']!r}") from None
        at = (hour, minute)
    days = str(table.get("days", "daily")).lower()
    if days not in ("daily", "weekdays") + DAYS:
        raise RoutineError(f"'days' is daily, weekdays or a day name, not {days!r}")
    if not any(phrases.values()) and at is None:
        raise RoutineError("no phrase ('say') and no time ('at'): it could never start")
    titles = table.get("title", {})
    if isinstance(titles, str):
        titles = {"*": titles}
    return Routine(name, phrases, steps, at, days, {k: str(v) for k, v in titles.items()})


def load_routines(cfg: dict, apps: list[str], log=print) -> dict[str, Routine]:
    """[routines.<name>] tables from evi.toml. A broken routine is refused whole."""
    out = {}
    for name, table in (cfg or {}).items():
        if not isinstance(table, dict):
            continue
        try:
            out[name] = parse_routine(name, table, apps)
        except RoutineError as e:
            log(f"  (routine '{name}' refused: {e})")
    return out


def runs_on(days: str, d: date) -> bool:
    return days == "daily" or (days == "weekdays" and d.weekday() < 5) \
        or days == DAYS[d.weekday()]


class Routines:
    """The owner's routines, what each one says, and the timed ones' clock."""

    def __init__(self, routines: dict[str, Routine], prayer=None, reminders=None, now=None,
                 sleep=time.sleep):
        self.routines = routines
        self.prayer, self.reminders = prayer, reminders
        self._now = now or (lambda: datetime.now().astimezone())
        self._sleep = sleep
        self.offered: tuple[Routine, float] | None = None   # asked "Shall I run ...?", when
        self._fired: set = set()

    # ---- which routine ---------------------------------------------------------------------
    def find(self, text: str, lang: LanguagePack) -> Routine | None:
        """The routine whose phrase is the whole sentence (call words like "Evi" aside)."""
        said = " ".join(w for w in words(text) if w not in CALL_WORDS)
        if not said:
            return None
        for routine in self.routines.values():
            for code, phrases in routine.phrases.items():
                if said in phrases:
                    return routine
        return None

    def offer(self) -> Routine | None:
        """The routine EVI asked about, while the question is fresh."""
        if self.offered and time.monotonic() - self.offered[1] <= ASK_SECONDS:
            return self.offered[0]
        self.offered = None
        return None

    # ---- what it says ----------------------------------------------------------------------
    def spoken(self, routine: Routine, lang: LanguagePack, send=None) -> str:
        """The spoken steps, in order, as one text."""
        parts = []
        for step in routine.steps:
            if step.kind == "say":
                parts.append(step.name)
            elif step.kind == "spoken":
                text = self.info(step.name, lang)
                if text:
                    parts.append(text)
        return " ".join(parts)

    def info(self, name: str, lang: LanguagePack) -> str:
        from core.prayer import ORDER, next_prayer
        from core.prayer_clock import say_prayer, say_time, say_wait
        now = self._now()
        if name == "time_date":
            names = lang.reminders.get("day_names", []) if lang.reminders else []
            months = lang.reminders.get("months", []) if lang.reminders else []
            day = names[now.weekday()] if len(names) == 7 else ""
            month = months[now.month - 1] if len(months) == 12 else str(now.month)
            return lang.reply("routine_time_date", day=day, date=f"{now.day} {month}",
                              time=say_time(now, lang))
        if name in ("prayer_today", "prayer_left", "next_prayer"):
            prayer = self.prayer
            if prayer is None or prayer.place is None:
                return lang.reply("prayer_where_unknown")
            if name == "next_prayer":
                nxt, when = next_prayer(now, prayer.place.lat, prayer.place.lng, prayer.method)
                wait = round((when - now).total_seconds() / 60)
                return lang.reply("prayer_next", prayer=say_prayer(nxt, lang),
                                  time=say_time(when, lang), wait=say_wait(wait, lang))
            times = prayer.today(now.date())
            if name == "prayer_left":
                times = {n: t for n, t in times.items() if t > now and n != "sunrise"}
                if not times:
                    return lang.reply("routine_prayers_done")
            listed = ", ".join(f"{say_prayer(n, lang)} {say_time(t, lang)}"
                               for n, t in times.items() if n in ORDER)
            key = "routine_prayers_left" if name == "prayer_left" else "prayer_today"
            return lang.reply(key, place=prayer.spoken_place(lang), times=listed)
        if name in ("reminders_today", "reminders_tomorrow"):
            if self.reminders is None:
                return ""
            day = now.date() + timedelta(days=1 if name == "reminders_tomorrow" else 0)
            items = self.reminders.on_day(day, lang)
            which = "today" if name == "reminders_today" else "tomorrow"
            return (lang.reply(f"routine_reminders_{which}", items="; ".join(items)) if items
                    else lang.reply(f"routine_no_reminders_{which}"))
        return ""

    # ---- running it ------------------------------------------------------------------------
    def run_actions(self, routine: Routine, send, lang: LanguagePack, folders=None):
        """The action steps, in order, through the hub. Returns (spoken summary, printed lines).
        Stops when the hub says it is stopped (emergency stop) or is not reachable."""
        from voice.commands import describe, describe_spoken
        printed, failed, said = [], [], []
        for step in routine.steps:
            if step.kind == "wait":
                self._sleep(float(step.name))
                continue
            if step.kind != "action":
                continue
            request = {"action": step.name, "params": dict(step.params)}
            try:
                response = send(request)
            except httpx.HTTPError as e:
                printed.append(f"(routine stopped: the hub is not reachable: {e})")
                return lang.reply("hub_down"), printed
            printed.append(describe(response))
            status = response.get("status")
            if status == "stopped":
                printed.append("(routine stopped: emergency stop)")
                return lang.reply("routine_stopped"), printed
            if not (status == "allowed" and response.get("executed")):
                failed.append(describe_step(step, lang))
            elif step.name == "system_stats":             # the only action with an answer
                said.append(describe_spoken(response, folders or {}, lang))
        if failed:
            said.append(lang.reply("routine_failed", steps=", ".join(failed)))
        return " ".join(s for s in said if s), printed

        # ---- in a turn --------------------------------------------------------------------------
    def turn(self, routine: Routine, send, lang: LanguagePack, session=None, folders=None):
        """(spoken now, printed lines, then) for voice.turn: the spoken steps are said first,
        then `then()` runs the actions and returns (spoken, printed). None while stopped."""
        if session is not None:
            try:
                if session.hub.state().get("stopped"):
                    return lang.reply("is_stopped"), ["(routine not run: emergency stop)"], None
            except httpx.HTTPError as e:
                if routine.has_actions:
                    return lang.reply("hub_down"), [str(e)], None
        spoken = self.spoken(routine, lang)
        if not spoken:
            spoken = lang.reply("routine_starting", name=say_name(routine, lang))
        n = len(routine.steps)
        then = (lambda: self.run_actions(routine, send, lang, folders)) if routine.has_actions \
            else None
        return spoken, [spoken, f"(routine '{routine.name}': {n} step{'s' if n != 1 else ''})"], then

    # ---- the clock -------------------------------------------------------------------------
    def due(self) -> list[Routine]:
        """Timed routines whose moment came in the last 2 minutes, each once a day."""
        now, out = self._now(), []
        for r in self.routines.values():
            if r.at is None or not runs_on(r.days, now.date()):
                continue
            moment = now.replace(hour=r.at[0], minute=r.at[1], second=0, microsecond=0)
            key = (r.name, now.date())
            if moment <= now <= moment + LATE and key not in self._fired:
                self._fired.add(key)
                out.append(r)
        return out

    def timed_text(self, routine: Routine, lang: LanguagePack) -> str:
        """What EVI says at the set time: the routine itself, or the question first."""
        if routine.has_actions:
            self.offered = (routine, time.monotonic())
            return lang.reply("routine_ask", name=say_name(routine, lang))
        return self.spoken(routine, lang)

    def start(self, announce, get_lang, log=print) -> threading.Thread | None:
        """A background thread for timed routines; announce(text, follow_up) speaks."""
        if not any(r.at for r in self.routines.values()):
            return None

        def loop():
            while True:
                try:
                    for routine in self.due():
                        text = self.timed_text(routine, get_lang())
                        if text:
                            announce(text, routine.has_actions)   # a question: listen for yes
                except Exception as e:                            # never kill the thread
                    log(f"  (routine clock problem: {e})")
                self._sleep(5)

        thread = threading.Thread(target=loop, name="routines", daemon=True)
        thread.start()
        return thread


def say_name(routine: Routine, lang: LanguagePack) -> str:
    """The routine's name as EVI says it: "your morning routine" (its title in this language
    if the owner gave one: title = { fr = "du matin", tr = "sabah" })."""
    title = routine.titles.get(lang.code) or routine.titles.get("*") or routine.name
    return lang.reply("routine_named", name=title.replace("_", " "))


def describe_step(step: Step, lang: LanguagePack) -> str:
    """A failed step, for "Done. These did not work: ...". Apps by their spoken name."""
    app = step.params.get("name")
    if step.name == "open_app" and app:
        return lang.reply("routine_step_open", app=lang.say_app(app))
    if app:
        return lang.say_app(app)
    return step.name.replace("_", " ")


def main() -> None:
    """python -m core.routines check: what each routine would do, without running anything."""
    import sys
    from core.config import load_config
    if sys.argv[1:] not in ([], ["check"]):
        print("usage: python -m core.routines check")
        return
    cfg = load_config()
    apps = list(cfg["tools"]["open_app"]["allowed"])
    found = load_routines(cfg.get("routines", {}), apps)
    if not found:
        print("No routines in config/evi.toml ([routines.<name>]).")
    for r in found.values():
        print(f"\n{r.name}")
        for code, phrases in r.phrases.items():
            print(f"  say ({code}): {', '.join(phrases)}")
        if r.at:
            print(f"  at {r.at[0]:02d}:{r.at[1]:02d}, {r.days}: "
                  + ("asks 'Shall I run ...?' first" if r.has_actions else "speaks on its own"))
        for i, s in enumerate(r.steps, 1):
            what = {"spoken": "says", "say": "says", "wait": "waits", "action": "hub"}[s.kind]
            extra = f" {s.params}" if s.params else ""
            print(f"  {i:2d}. {what}: {s.name}{extra}")
    print("\nNothing was run.")


if __name__ == "__main__":
    main()
