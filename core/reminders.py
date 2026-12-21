"""Reminders and timers (roadmap 11; owner asked 2026-12-21).

"Remind me in 20 minutes to drink water", "remind me tomorrow at 9 to call the bank", "set a
timer for 5 minutes", "what are my reminders?", "cancel the timer"; the same in French and
Turkish ([reminders] in each pack). Read by fixed rules on the laptop: the model never sees these
sentences and nothing goes online. EVI says the time back, so a misheard time is noticed.

Kept in data/reminders.json (git-ignored), so a restart forgets nothing. A reminder that came
due while EVI was off is said when it starts (up to 12 hours late; older ones are dropped).
A reminder repeats only the owner's own words; it runs no tool.
"""
import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from datetime import time as clock_time
from pathlib import Path

from core.language import CALL_WORDS, LanguagePack, fold, words
from core.prayer_clock import say_time, say_wait

ROOT = Path(__file__).resolve().parents[1]
REMINDER_FILE = ROOT / "data" / "reminders.json"
MAX_ITEMS = 50
MAX_AHEAD = timedelta(days=31)
MAX_TIMER = timedelta(hours=24)
LATE = timedelta(minutes=2)            # later than this (EVI was off): "While I was off, ..."
MISSED_WINDOW = timedelta(hours=12)    # later than this: dropped, only printed
MAX_WORDS = 30
UNIT_SECONDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
TOKEN = re.compile(r"\d{1,2}:\d{2}|[^\W_]+")
CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


@dataclass
class Item:
    kind: str              # "reminder" or "timer"
    due: str               # ISO time with its UTC offset
    what: str = ""         # reminders: the owner's words ("drink water")
    seconds: int = 0       # timers: the length asked for
    id: str = ""

    @property
    def when(self) -> datetime:
        return datetime.fromisoformat(self.due)


@dataclass
class Tok:
    word: str              # folded: lower case, no accents
    start: int
    end: int


# ---- reading a sentence ----------------------------------------------------------------------

def _prepare(text: str) -> str:
    """'9h30' -> '9:30', '9.30' -> '9:30', '9pm' -> '9 pm', '21h' -> '21 h'."""
    t = re.sub(r"\b(\d{1,2})\s*[hH](\d{2})\b", r"\1:\2", text or "")
    t = re.sub(r"\b(\d{1,2})[.](\d{2})\b", r"\1:\2", t)
    t = re.sub(r"\b(\d{1,2})[hH]\b", r"\1 h", t)
    return re.sub(r"(\d)(am|pm)\b", r"\1 \2", t, flags=re.I)


def _tokens(text: str) -> list[Tok]:
    return [Tok(fold(m.group()), m.start(), m.end()) for m in TOKEN.finditer(text)]


def _at(toks: list[Tok], i: int, phrase, used: set) -> int:
    """Length of phrase if it starts at token i (and none of its tokens is used), else 0.
    A phrase is (words, prefix): with prefix, its last word may have any ending."""
    ws, prefix = phrase
    if i < 0 or i + len(ws) > len(toks):
        return 0
    for k, w in enumerate(ws):
        j = i + k
        if j in used:
            return 0
        if k == len(ws) - 1 and prefix:
            if not toks[j].word.startswith(w):
                return 0
        elif toks[j].word != w:
            return 0
    return len(ws)


def _at_any(toks, i, phrases, used) -> int:
    for phrase in phrases:
        n = _at(toks, i, phrase, used)
        if n:
            return n
    return 0


def _find(toks, phrases, used, lo: int = 0) -> tuple[int, int] | None:
    """(start, length) of the first phrase found, earliest in the sentence."""
    for i in range(lo, len(toks)):
        n = _at_any(toks, i, phrases, used)
        if n:
            return i, n
    return None


def _take(used: set, start: int, length: int) -> None:
    used.update(range(start, start + length))


def _number(toks, i, r, used) -> tuple[int, int] | None:
    """(value, next index): '20', 'twenty', 'twenty five', 'vingt cinq', 'yirmi bes'."""
    if i >= len(toks) or i in used:
        return None
    w = toks[i].word
    if w.isdigit():
        return int(w), i + 1
    numbers = r["numbers"]
    if w not in numbers:
        return None
    value, j = numbers[w], i + 1
    if value >= 10 and value % 10 == 0 and j < len(toks) and j not in used \
            and 0 < numbers.get(toks[j].word, 0) < 10:
        value, j = value + numbers[toks[j].word], j + 1
    return value, j


def _unit(toks, j, r, used) -> tuple[int, int] | None:
    for name, phrases in r["units"].items():
        n = _at_any(toks, j, phrases, used)
        if n:
            return UNIT_SECONDS[name], n
    return None


def _durations(toks, r, used) -> float:
    """Seconds in every '20 minutes', 'an hour and a half', 'half an hour', '2 saat 30 dakika
    sonra' of the sentence (added up). A number after a clock word ('at 9') is not one."""
    total = 0.0
    for phrase, seconds in r["fixed"]:
        while (found := _find(toks, [phrase], used)) is not None:
            i, n = found
            _take(used, i, n)
            _take_around(toks, i, i + n, r, used)
            total += seconds
    i = 0
    while i < len(toks):
        if i in used or _at_any(toks, i - 1, r["clock_markers"], used) == 1:
            i += 1
            continue
        found = _number(toks, i, r, used)
        if found is None:
            i += 1
            continue
        value, j = found
        half = 0.0
        if (n := _at_any(toks, j, r["half"], used)):          # Turkish: "bir bucuk saat"
            half, j = 0.5, j + n
        unit = _unit(toks, j, r, used)
        if unit is None:
            i += 1
            continue
        seconds, n = unit
        k = j + n
        if not half and (n := _at_any(toks, k, r["half"], used)):   # "an hour and a half"
            half, k = 0.5, k + n
        total += (value + half) * seconds
        _take(used, i, k - i)
        _take_around(toks, i, k, r, used)
        i = k
    return total


def _take_around(toks, start, end, r, used) -> None:
    """A duration's 'in' / 'dans' before it and 'from now' / 'sonra' after it."""
    for back in (1, 2):
        if _at_any(toks, start - back, r["duration_markers"], used) == back:
            _take(used, start - back, back)
            break
    if (n := _at_any(toks, end, r["after_words"], used)):
        _take(used, end, n)


def _clock(toks, r, used) -> tuple[int, int, str] | None:
    """(hour, minute, 'am'/'pm'/'') of 'at 9', 'at 9:30 pm', 'à 21 h', 'à 9 heures 30',
    'saat 9'da', '9:30', 'at noon'. Marks its tokens used."""
    for phrase, hm in r["clock_words"]:
        found = _find(toks, [phrase], used)
        if found:
            i, n = found
            _take(used, i, n)
            if _at_any(toks, i - 1, r["clock_markers"], used) == 1:
                used.add(i - 1)
            h, m = map(int, hm.split(":"))
            return h, m, ""
    for i in range(len(toks)):
        if i in used:
            continue
        marker = _at_any(toks, i - 1, r["clock_markers"], used) == 1
        match = CLOCK.match(toks[i].word)
        if match:
            h, m, j = int(match.group(1)), int(match.group(2)), i + 1
        else:
            found = _number(toks, i, r, used)
            if found is None:
                continue
            h, j = found
            m = 0
            if not marker and not _at_any(toks, j, r["clock_suffixes"], used):
                continue
            if (n := _at_any(toks, j, r["hour_fillers"], used)):    # "9 heures", "9 o'clock"
                j += n
            minute = _number(toks, j, r, used)
            if minute and minute[0] < 60 and _unit(toks, minute[1], r, used) is None \
                    and (marker or match):
                m, j = minute[0], minute[1]
        if not (0 <= h <= 24 and 0 <= m < 60):
            continue
        ampm = ""
        for name, phrases in r["ampm_after"].items():
            if (n := _at_any(toks, j, phrases, used)):
                ampm, j = name, j + n
                break
        if (n := _at_any(toks, j, r["clock_suffixes"], used)):    # Turkish 9'da
            j += n
        _take(used, i, j - i)
        if marker:
            used.add(i - 1)
        return h, m, ampm
    return None


def _day_offset(toks, r, used) -> int:
    for key, days in (("day_after", 2), ("tomorrow", 1), ("today", 0)):
        found = _find(toks, r[key], used)
        if found:
            _take(used, *found)
            return days
    return 0


def _due(now: datetime, seconds: float, clock, offset: int) -> datetime:
    if clock is None:
        return (now + timedelta(seconds=seconds)).replace(microsecond=0)
    h, m, ampm = clock
    if ampm == "pm" and h < 12:
        h += 12
    if ampm == "am" and h == 12:
        h = 0
    extra = int(seconds // 86400)                    # "in 3 days at 9"
    if h == 24:
        h, extra = 0, extra + 1
    start = now.date() + timedelta(days=offset + extra)
    at = lambda day, hour: datetime.combine(day, clock_time(hour % 24, m), tzinfo=now.tzinfo)
    hours = [h] if ampm or h == 0 or h >= 12 else [h, h + 12]   # "at 5" at 14:00 -> 17:00
    if offset or extra:
        return at(start, hours[0])
    return min(t for t in (at(start + timedelta(days=d), hh) for d in (0, 1) for hh in hours)
               if t > now)


def _what(text: str, toks, used, r, before: bool, trigger: int) -> str:
    """The owner's words for the reminder: what is left after the time and the command words,
    on the trigger's far side (Turkish: before the verb). 'my' becomes 'your' in English."""
    side = [i for i in range(len(toks)) if i not in used and (i < trigger if before else i > trigger)]
    strip_front = r["connectors"] + tuple(((w,), False) for w in CALL_WORDS)
    strip_back = r["trailing"] + tuple(((w,), False) for w in CALL_WORDS)
    changed = True
    while side and changed:
        changed = False
        n = _at_any(toks, side[0], strip_front, set())
        if n and all(side[k] == side[0] + k for k in range(min(n, len(side)))):
            side, changed = side[n:], True
        if side:
            for phrase in strip_back:
                n = len(phrase[0])
                if len(side) >= n and _at(toks, side[-n], phrase, set()) == n:
                    side, changed = side[:-n], True
                    break
    pieces, run = [], []
    for i in side:
        if run and i != run[-1] + 1:
            pieces.append(run)
            run = []
        run.append(i)
    if run:
        pieces.append(run)
    said = " ".join(text[toks[p[0]].start:toks[p[-1]].end] for p in pieces).strip(" ,.;:!?")
    swap = r["swap"]
    if swap:
        said = re.sub(r"[^\W_]+", lambda m: swap.get(fold(m.group()), m.group()), said)
    return said


# ---- spoken forms ----------------------------------------------------------------------------

def say_length(seconds: float, lang: LanguagePack) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        say = lang.reminders["say"]
        return f"{seconds} {say.get('second' if seconds == 1 else 'seconds', 'seconds')}"
    return say_wait(round(seconds / 60), lang)


def say_when(when: datetime, now: datetime, lang: LanguagePack) -> str:
    """'at 11:45 PM', 'tomorrow at 9:00 AM', 'on 24 December at 9:00 AM'."""
    say = lang.reminders["say"]
    when = when.astimezone(now.tzinfo)
    days = (when.date() - now.date()).days
    if days == 0:
        day = ""
    elif days == 1:
        day = say.get("tomorrow", "tomorrow")
    else:
        months = lang.reminders["months"]
        day = say.get("date", "{day} {month}").format(
            day=when.day, month=months[when.month - 1] if len(months) == 12 else when.month)
    return " ".join(x for x in (day, say.get("at", ""), say_time(when, lang)) if x)


# ---- the store -------------------------------------------------------------------------------

class Reminders:
    def __init__(self, path: Path = REMINDER_FILE, now=_now):
        self._path, self._now = path, now
        self._lock = threading.Lock()
        self.items: list[Item] = self._load()

    def _load(self) -> list[Item]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return [Item(**{k: d[k] for k in Item.__dataclass_fields__ if k in d}) for d in data]
        except (OSError, ValueError, TypeError, KeyError):
            return []

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(x) for x in self.items], indent=1, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(self._path)

    def _add(self, item: Item) -> None:
        with self._lock:
            item.id = uuid.uuid4().hex[:8]
            self.items.append(item)
            self.items.sort(key=lambda x: x.when)
            self._save()

    def _remove(self, chosen: list[Item]) -> None:
        with self._lock:
            ids = {x.id for x in chosen}
            self.items = [x for x in self.items if x.id not in ids]
            self._save()

    # ---- answers ---------------------------------------------------------------------------
    def answer(self, text: str, lang: LanguagePack) -> str | None:
        """The spoken answer to a reminder or timer command, or None if it is not one."""
        r = lang.reminders
        if not r:
            return None
        prepared = _prepare(text)
        toks = _tokens(prepared)
        if not toks or len(toks) > MAX_WORDS:
            return None
        used: set = set()
        noun = _find(toks, r["reminder_nouns"], used)
        timer = _find(toks, r["timer"], used)
        if (noun or timer) and _find(toks, r["cancel"], used):
            return self._cancel(toks, lang, bool(noun), bool(timer))
        if _find(toks, r["list"], used):
            return self._list(lang)
        if _find(toks, r["left"], used) and (noun or timer or self._of("timer")):
            return self._list(lang, only="timer" if self._of("timer") and not noun else "")
        trigger = _find(toks, r["remind"], used)
        if trigger is None and timer is None:
            return None
        if len(self.items) >= MAX_ITEMS:
            return lang.reply("too_many", count=MAX_ITEMS)
        now = self._now()
        if trigger is None:                                   # a timer
            seconds = _durations(toks, r, used)
            if seconds <= 0:
                return lang.reply("need_duration")
            if seconds > MAX_TIMER.total_seconds():
                return lang.reply("timer_too_long")
            self._add(Item("timer", _due(now, seconds, None, 0).isoformat(), seconds=int(seconds)))
            return lang.reply("timer_set", length=say_length(seconds, lang))
        start, n = trigger
        _take(used, start, n)
        seconds = _durations(toks, r, used)
        clock = _clock(toks, r, used)
        offset = _day_offset(toks, r, used)
        if clock:                                             # "this evening", "du matin"
            for key, flag in (("pm_words", "pm"), ("am_words", "am")):
                found = _find(toks, r[key], used)
                if found:
                    _take(used, *found)
                    if not clock[2]:
                        clock = (clock[0], clock[1], flag)
        if clock is None and seconds <= 0:
            return lang.reply("need_time")
        due = _due(now, seconds, clock, offset)
        if due - now > MAX_AHEAD:
            return lang.reply("too_far")
        what = _what(prepared, toks, used, r, lang.verb_last, start)
        self._add(Item("reminder", due.isoformat(), what))
        when = say_when(due, now, lang)
        return (lang.reply("reminder_set", when=when, what=what) if what
                else lang.reply("reminder_set_bare", when=when))

    def _of(self, kind: str) -> list[Item]:
        with self._lock:
            return [x for x in self.items if x.kind == kind]

    def item_text(self, item: Item, lang: LanguagePack) -> str:
        now = self._now()
        if item.kind == "timer":
            left = max(0, (item.when - now).total_seconds())
            return lang.reply("timer_item", left=say_length(left, lang))
        when = say_when(item.when, now, lang)
        return lang.reply("reminder_item", when=when, what=item.what) if item.what else when

    def _list(self, lang: LanguagePack, only: str = "") -> str:
        with self._lock:
            items = [x for x in self.items if not only or x.kind == only]
        if not items:
            return lang.reply("reminders_none")
        return lang.reply("reminders_list", items="; ".join(self.item_text(x, lang) for x in items))

    def _cancel(self, toks, lang, noun: bool, timer: bool) -> str:
        r = lang.reminders
        kinds = {"timer"} if timer and not noun else {"reminder"} if noun and not timer \
            else {"reminder", "timer"}
        with self._lock:
            pool = [x for x in self.items if x.kind in kinds]
        if not pool:
            return lang.reply("reminders_none")
        every = _find(toks, r["all"], set()) is not None
        chosen = pool if (every or len(pool) == 1 or kinds == {"timer"}) else None
        if chosen is None:                    # "cancel the reminder to call the bank"
            skip = set()
            for key in ("cancel", "reminder_nouns", "timer", "connectors"):
                for phrase in r[key]:
                    skip.update(phrase[0])
            said = {t.word for t in toks if len(t.word) >= 4 and t.word not in skip}   # not "the"
            scores = [len(said & set(words(x.what))) for x in pool]
            best = max(scores)
            chosen = [x for x, s in zip(pool, scores) if s == best and s > 0]
            if len(chosen) != 1:
                return lang.reply("which_one",
                                  items="; ".join(self.item_text(x, lang) for x in pool))
        listed = "; ".join(self.item_text(x, lang) for x in chosen)
        self._remove(chosen)
        return lang.reply("cancelled", items=listed)

    # ---- when they come due ----------------------------------------------------------------
    def due(self) -> list[tuple[str, Item]]:
        """Items whose time has come, each once: ("due", item), ("missed", item) when EVI was
        off at the time, ("dropped", item) when more than 12 hours late."""
        now, out = self._now(), []
        with self._lock:
            keep = []
            for x in self.items:
                late = now - x.when
                if late < timedelta(0):
                    keep.append(x)
                else:
                    out.append(("dropped" if late > MISSED_WINDOW else
                                "missed" if late > LATE else "due", x))
            if out:
                self.items = keep
                self._save()
        return out

    def announcement(self, kind: str, item: Item, lang: LanguagePack) -> str:
        if item.kind == "timer":
            return "" if kind != "due" else lang.reply("timer_done",
                                                       length=say_length(item.seconds, lang))
        if kind == "missed":
            when = say_when(item.when, self._now(), lang)
            return (lang.reply("reminder_missed", when=when, what=item.what) if item.what
                    else lang.reply("reminder_missed_bare", when=when))
        if kind == "due":
            return (lang.reply("reminder_due", what=item.what) if item.what
                    else lang.reply("reminder_due_bare"))
        return ""

    def start(self, announce, get_lang, log=print) -> threading.Thread:
        """A daemon thread that checks every second and announces what is due."""
        def run() -> None:
            while True:
                try:
                    for kind, item in self.due():
                        text = self.announcement(kind, item, get_lang())
                        if text:
                            announce(text)
                        else:
                            log(f"  (reminder dropped, {kind}: {item.kind} due {item.due})")
                except Exception as e:          # never let a reminder problem stop EVI
                    log(f"  (reminders: {e})")
                time.sleep(1)

        thread = threading.Thread(target=run, daemon=True, name="evi-reminders")
        thread.start()
        return thread
