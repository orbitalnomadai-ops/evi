"""Prayer-time reminders and questions (roadmap 10; owner approved 2026-12-21).

Holds where the owner is (core/location.py) and the day's times (core/prayer.py). Answers the
pack's [prayer] commands ("when is Asr?", "next prayer", "prayer times", "where am I",
"I am in Medina", "find my location online", "check prayer times online") and says when a
prayer is due. These answers are calculated, not the model's words, so they are given before the
religious-content rule (which still covers every other religious question).
Online only when the owner says so in words; everything else is offline.
"""
import threading
import time
from datetime import date, datetime, timedelta, timezone

from core import location as loc
from core.language import CALL_WORDS, LanguagePack, words
from core.places import distance_km, find, load_cities, place_name
from core.prayer import METHODS, ORDER, PRAYERS, local_times, method_for, next_prayer, times_utc

REMIND_WINDOW = timedelta(minutes=15)   # a prayer is announced up to 15 min late (EVI was busy)
NAMED_HOLD_SECONDS = 12 * 3600          # "I am in ..." holds this long against Windows' guess
ALADHAN = "https://api.aladhan.com/v1/timings/{day}"


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


class PrayerClock:
    def __init__(self, cfg: dict | None = None, *, locate=loc.windows_position, cities=None,
                 now=_now, path=loc.LOCATION_FILE, client_factory=None):
        cfg = cfg or {}
        self.mode = cfg.get("location", "auto")              # "auto" or "named"
        self.fixed_method = cfg.get("method", "")
        self.before = int(cfg.get("remind_before_minutes", 0))
        self.moved_km = float(cfg.get("moved_km", 20))
        self.online_allowed = cfg.get("online_lookup", True)
        self.check_hours = float(cfg.get("check_every_hours", 3))
        self._locate, self._now, self._path = locate, now, path
        self._cities = cities
        self._client_factory = client_factory
        self._client = None
        self._said: set = set()
        self.place: loc.Place | None = loc.load(path)
        self._lock = threading.Lock()

    # ---- where -----------------------------------------------------------------------------
    @property
    def cities(self):
        return self._cities if self._cities is not None else load_cities()

    @property
    def method(self) -> str:
        return method_for(self.place.country if self.place else "", self.fixed_method)

    def _named(self, lat: float, lng: float, source: str) -> loc.Place:
        city, km = place_name(lat, lng, self.cities)
        return loc.Place(lat, lng, city.name if city else "", city.country if city else "",
                         source, time.time(), km if city else 0.0).rounded()

    def refresh(self) -> loc.Place | None:
        """Ask Windows where we are. Returns the new place if the owner moved (or EVI had no
        place yet), else None. A place the owner named holds for 12 hours."""
        if self.mode != "auto":
            return None
        with self._lock:
            if self.place and self.place.source == "named" \
                    and time.time() - self.place.at < NAMED_HOLD_SECONDS:
                return None
        pos = self._locate()
        if pos is None:
            return None
        new = self._named(pos[0], pos[1], "windows")
        with self._lock:
            old = self.place
            if old and distance_km(old.lat, old.lng, new.lat, new.lng) < self.moved_km:
                return None
            self.place = new
            loc.save(new, self._path)
            self._said.clear()
        return new

    def set_place(self, city_name: str) -> loc.Place | None:
        city = find(city_name, self.cities)
        if city is None:
            return None
        new = loc.Place(city.lat, city.lng, city.name, city.country, "named", time.time()).rounded()
        with self._lock:
            self.place = new
            loc.save(new, self._path)
            self._said.clear()
        return new

    def _http(self):
        if self._client is None:
            import httpx
            self._client = (self._client_factory or (lambda: httpx.Client(timeout=15)))()
        return self._client

    def find_online(self) -> loc.Place | None:
        found = loc.online_place(self._http())
        if found is None:
            return None
        named = self._named(found.lat, found.lng, "online")
        if not named.city:
            named.city, named.country = found.city, found.country
        with self._lock:
            self.place = named
            loc.save(named, self._path)
            self._said.clear()
        return named

    def check_online(self) -> list[tuple[str, int, datetime]]:
        """Compare today's times with Aladhan's (same method). [(prayer, minutes off, theirs)]
        for every time more than 2 minutes apart; [] if all match. Raises on no answer."""
        p, day = self.place, self._now().date()
        r = self._http().get(ALADHAN.format(day=day.strftime("%d-%m-%Y")), params={
            "latitude": p.lat, "longitude": p.lng, "method": METHODS[self.method].aladhan,
            "school": 0, "latitudeAdjustmentMethod": 3, "timezonestring": "UTC"})
        theirs = r.json()["data"]["timings"]
        mine = times_utc(day, p.lat, p.lng, self.method)
        off = []
        for name in ORDER:
            hh, mm = map(int, theirs[name.capitalize()][:5].split(":"))
            t = datetime(day.year, day.month, day.day, hh, mm, tzinfo=timezone.utc)
            minutes = round((mine[name] - t).total_seconds() / 60)
            minutes = (minutes + 720) % 1440 - 720
            if abs(minutes) > 2:
                off.append((name, minutes, t.astimezone()))
        return off

    # ---- when ------------------------------------------------------------------------------
    def today(self, day: date | None = None) -> dict[str, datetime]:
        if self.place is None:
            return {}
        return local_times(day or self._now().date(), self.place.lat, self.place.lng, self.method)

    def due(self) -> list[tuple[str, str, int]]:
        """Reminders to say now: ("now", prayer, 0) or ("soon", prayer, minutes). Each once."""
        if self.place is None:
            return []
        now, out = self._now(), []
        for name, when in self.today(now.date()).items():
            if name not in PRAYERS:
                continue
            key = (when.date(), name)
            if when <= now < when + REMIND_WINDOW and ("now", key) not in self._said:
                self._said.add(("now", key))
                out.append(("now", name, 0))
            elif self.before and when - timedelta(minutes=self.before) <= now < when \
                    and ("soon", key) not in self._said:
                self._said.add(("soon", key))
                out.append(("soon", name, max(1, round((when - now).total_seconds() / 60))))
        return out

    def reminder_text(self, kind: str, prayer: str, minutes: int, lang: LanguagePack) -> str:
        name = say_prayer(prayer, lang)
        return (lang.reply("prayer_now", prayer=name) if kind == "now"
                else lang.reply("prayer_soon", prayer=name, wait=say_wait(minutes, lang)))

    # ---- questions -------------------------------------------------------------------------
    def answer(self, text: str, lang: LanguagePack) -> str | None:
        """The spoken answer to a prayer command, or None if the sentence is not one."""
        p = lang.prayer
        if not p:
            return None
        said = [w for w in words(text) if w not in CALL_WORDS]
        if not said or len(said) > 10:
            return None
        padded = f" {' '.join(said)} "

        def has(key: str) -> bool:
            return any(f" {phrase} " in padded for phrase in p.get(key, ()))

        if has("find_online"):
            if not self.online_allowed:
                return lang.reply("prayer_online_off")
            found = self.find_online()
            return (lang.reply("prayer_online_found", place=found.spoken()) if found
                    else lang.reply("prayer_online_failed"))
        for prefix in p.get("set_place", ()):
            if padded.startswith(f" {prefix} "):
                rest = padded[len(prefix) + 2:].split()
                # "Paris now", "Ankara dayim" (Ankara'dayım): try shorter until a city matches.
                for n in range(min(len(rest), 4), 0, -1):
                    placed = self.set_place(" ".join(rest[:n]))
                    if placed:
                        return lang.reply("prayer_place_set", place=placed.spoken(),
                                          method=METHODS[self.method].name)
                return None                  # "I am in a hurry": not a city, answered as usual
        if has("where"):
            return (lang.reply("prayer_where", place=self.spoken_place(lang),
                               method=METHODS[self.method].name) if self.place
                    else lang.reply("prayer_where_unknown"))
        if has("check_online"):
            if self.place is None:
                return lang.reply("prayer_where_unknown")
            try:
                off = self.check_online()
            except Exception:
                return lang.reply("prayer_online_failed")
            if not off:
                return lang.reply("prayer_check_same")
            name, minutes, theirs = off[0]
            return lang.reply("prayer_check_differ", prayer=say_prayer(name, lang),
                              minutes=abs(minutes), time=say_time(theirs, lang))
        asked = next((name for name in ORDER if has_name(padded, name, p)), None)
        # "Is it time for prayer?", "is it Asr time?", "namaz vakti mi?": which time we are in now.
        if has("now") or (has("now_lead") and asked is not None):
            if self.place is None:
                return lang.reply("prayer_where_unknown")
            return self.now_text(lang)
        wants_time = has("when") and asked is not None
        if not (has("next") or has("today") or wants_time):
            return None
        if self.place is None:
            return lang.reply("prayer_where_unknown")
        if has("next"):
            name, when = next_prayer(self._now(), self.place.lat, self.place.lng, self.method)
            wait = round((when - self._now()).total_seconds() / 60)
            return lang.reply("prayer_next", prayer=say_prayer(name, lang),
                              time=say_time(when, lang), wait=say_wait(wait, lang))
        if wants_time:
            when = self.today()[asked]
            return lang.reply("prayer_at", prayer=say_prayer(asked, lang), time=say_time(when, lang))
        listed = ", ".join(f"{say_prayer(n, lang)} {say_time(t, lang)}"
                           for n, t in self.today().items())
        return lang.reply("prayer_today", place=self.spoken_place(lang), times=listed)

    def current(self) -> tuple[str, datetime]:
        """The prayer time we are in now and when it began (before Fajr: yesterday's Isha;
        between sunrise and Dhuhr: "sunrise", Fajr's time has ended)."""
        now = self._now()
        events = [("isha", self.today(now.date() - timedelta(days=1))["isha"])]
        events += list(self.today(now.date()).items())
        return [(n, t) for n, t in events if t <= now][-1]

    def now_text(self, lang: LanguagePack) -> str:
        name, since = self.current()
        nxt, when = next_prayer(self._now(), self.place.lat, self.place.lng, self.method)
        wait = round((when - self._now()).total_seconds() / 60)
        key = "prayer_after_sunrise" if name == "sunrise" else "prayer_current"
        return lang.reply(key, prayer=say_prayer(name, lang), since=say_time(since, lang),
                          next=say_prayer(nxt, lang), time=say_time(when, lang),
                          wait=say_wait(wait, lang))

    def spoken_place(self, lang: LanguagePack) -> str:
        if self.place is None:
            return ""
        if self.place.city and self.place.km_to_city > 15:
            return lang.reply("prayer_near", place=self.place.city)
        return self.place.spoken()

    # ---- running in the background --------------------------------------------------------
    def start(self, announce, get_lang, log=print) -> threading.Thread:
        """A daemon thread: reminders every 20 s, Windows' location every few hours.
        announce(text) speaks a sentence when EVI is free."""
        def run() -> None:
            next_check = 0.0
            while True:
                try:
                    if time.monotonic() >= next_check:
                        next_check = time.monotonic() + self.check_hours * 3600
                        moved = self.refresh()
                        if moved is not None:
                            lang = get_lang()
                            log(f"  (prayer times: now in {moved.spoken()}, "
                                f"{METHODS[self.method].name})")
                            announce(lang.reply("prayer_moved", place=self.spoken_place(lang),
                                                method=METHODS[self.method].name))
                    for kind, prayer, minutes in self.due():
                        announce(self.reminder_text(kind, prayer, minutes, get_lang()))
                except Exception as e:          # never let a reminder problem stop EVI
                    log(f"  (prayer times: {e})")
                time.sleep(20)

        thread = threading.Thread(target=run, daemon=True, name="evi-prayer")
        thread.start()
        return thread


def has_name(padded: str, name: str, p: dict) -> bool:
    return any(f" {n} " in padded for n in p.get("names", {}).get(name, ()))


def say_prayer(name: str, lang: LanguagePack) -> str:
    return lang.prayer.get("say", {}).get(name, name.capitalize())


def say_time(when: datetime, lang: LanguagePack) -> str:
    if lang.prayer.get("clock") == "12h":
        hour = when.hour % 12 or 12
        return f"{hour}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"
    return f"{when.hour}:{when.minute:02d}"


def say_wait(minutes: int, lang: LanguagePack) -> str:
    u = lang.prayer.get("units", {})
    h, m = divmod(max(0, minutes), 60)

    def unit(n: int, one: str, many: str) -> str:
        return f"{n} {u.get(one if n == 1 else many, one)}"
    parts = ([unit(h, "hour", "hours")] if h else []) + ([unit(m, "minute", "minutes")] if m or not h else [])
    joiner = u.get("and", "and")
    return (f" {joiner} " if joiner else " ").join(parts)
