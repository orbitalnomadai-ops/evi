"""Prayer times, calculated on the laptop (roadmap 10, Phase 8; owner approved 2026-12-21).

The sun's position from the standard low-precision formulas (the same as PrayTimes and Aladhan),
then each prayer from its sun angle. Asr: standard (shadow = object length, owner's choice).
Methods differ only in the Fajr and Isha angles (or Isha minutes after Maghrib) and, for Diyanet,
small fixed safety minutes. Times are worked out in world time (UTC) and shown in the laptop's
clock time. Checked against Aladhan with python -m core.prayer_check.
"""
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

ORDER = ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")
PRAYERS = ("fajr", "dhuhr", "asr", "maghrib", "isha")     # sunrise is shown, not reminded


@dataclass(frozen=True)
class Method:
    name: str
    fajr: float                  # sun angle below the horizon, degrees
    isha: float = 0.0            # sun angle, or ...
    isha_minutes: int = 0        # ... minutes after Maghrib (Umm al-Qura, Qatar, Gulf)
    adjust: dict = field(default_factory=dict)      # fixed minutes per time (Diyanet's temkin)
    aladhan: int = 3             # the same method's number at Aladhan, for the check


METHODS = {
    "mwl": Method("Muslim World League", 18, 17, aladhan=3),
    "isna": Method("Islamic Society of North America", 15, 15, aladhan=2),
    "egypt": Method("Egyptian General Authority of Survey", 19.5, 17.5, aladhan=5),
    "umm_al_qura": Method("Umm al-Qura, Makkah", 18.5, isha_minutes=90, aladhan=4),
    "karachi": Method("University of Islamic Sciences, Karachi", 18, 18, aladhan=1),
    "uoif": Method("Union des Organisations Islamiques de France", 12, 12, aladhan=12),
    "diyanet": Method("Diyanet, Turkey", 18, 17, aladhan=13,
                      adjust={"sunrise": -7, "dhuhr": 5, "asr": 4, "maghrib": 7}),
    "kuwait": Method("Kuwait", 18, 17.5, aladhan=9),
    "qatar": Method("Qatar", 18, isha_minutes=90, aladhan=10),
    "gulf": Method("Gulf region", 19.5, isha_minutes=90, aladhan=8),
    "singapore": Method("Singapore, Malaysia, Indonesia", 20, 18, aladhan=11),
}

# Which method a country uses (ISO country code); anywhere else: Muslim World League.
COUNTRY_METHOD = {
    "TR": "diyanet", "SA": "umm_al_qura", "FR": "uoif", "EG": "egypt", "PK": "karachi",
    "IN": "karachi", "BD": "karachi", "AF": "karachi", "US": "isna", "CA": "isna",
    "KW": "kuwait", "QA": "qatar", "AE": "gulf", "OM": "gulf", "BH": "gulf",
    "SG": "singapore", "MY": "singapore", "ID": "singapore", "BN": "singapore",
}


def method_for(country: str, fixed: str = "") -> str:
    """The owner's fixed method if set, else the country's, else Muslim World League."""
    if fixed:
        if fixed not in METHODS:
            raise ValueError(f"unknown prayer method '{fixed}'; one of {', '.join(METHODS)}")
        return fixed
    return COUNTRY_METHOD.get((country or "").upper(), "mwl")


# ---- the sun --------------------------------------------------------------------------------
def _sin(d): return math.sin(math.radians(d))
def _cos(d): return math.cos(math.radians(d))
def _tan(d): return math.tan(math.radians(d))
def _arcsin(x): return math.degrees(math.asin(x))
def _arccos(x): return math.degrees(math.acos(x))
def _arctan2(y, x): return math.degrees(math.atan2(y, x))
def _fix(a, b): return a - b * math.floor(a / b)


def julian(d: date) -> float:
    y, m = d.year, d.month
    if m <= 2:
        y, m = y - 1, m + 12
    a = y // 100
    return math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1)) + d.day + 2 - a + a // 4 - 1524.5


def sun(jd: float) -> tuple[float, float]:
    """(declination in degrees, equation of time in hours) for a Julian day."""
    n = jd - 2451545.0
    g = _fix(357.529 + 0.98560028 * n, 360)
    q = _fix(280.459 + 0.98564736 * n, 360)
    lon = _fix(q + 1.915 * _sin(g) + 0.020 * _sin(2 * g), 360)
    e = 23.439 - 0.00000036 * n
    ra = _fix(_arctan2(_cos(e) * _sin(lon), _cos(lon)) / 15, 24)
    return _arcsin(_sin(e) * _sin(lon)), q / 15 - ra


class _Day:
    """One day at one place. Times are hours of the day in UTC (may be < 0 or > 24)."""

    def __init__(self, d: date, lat: float, lng: float):
        self.lat, self.lng = lat, lng
        self.jd = julian(d) - lng / (15 * 24)

    def noon(self, t: float) -> float:
        return _fix(12 - sun(self.jd + t / 24)[1], 24)

    def angle_time(self, angle: float, t: float, before_noon: bool) -> float | None:
        decl = sun(self.jd + t / 24)[0]
        x = (-_sin(angle) - _sin(decl) * _sin(self.lat)) / (_cos(decl) * _cos(self.lat))
        if abs(x) > 1:
            return None                       # the sun never gets that low (far north, summer)
        h = _arccos(x) / 15
        return self.noon(t) + (-h if before_noon else h)

    def asr(self, t: float, factor: float = 1.0) -> float | None:
        decl = sun(self.jd + t / 24)[0]
        angle = -math.degrees(math.atan(1 / (factor + _tan(abs(self.lat - decl)))))
        return self.angle_time(angle, t, False)


def times_utc(d: date, lat: float, lng: float, method: str) -> dict[str, datetime]:
    """The day's times as UTC datetimes, rounded to the minute."""
    m = METHODS[method]
    day = _Day(d, lat, lng)
    guess = {"fajr": 5, "sunrise": 6, "dhuhr": 12, "asr": 13, "sunset": 18, "isha": 18}
    for _ in range(2):                        # refine: the sun moves during the day
        guess = {
            "fajr": day.angle_time(m.fajr, guess["fajr"] or 5, True),
            "sunrise": day.angle_time(0.833, guess["sunrise"] or 6, True),
            "dhuhr": day.noon(guess["dhuhr"] or 12),
            "asr": day.asr(guess["asr"] or 13),
            "sunset": day.angle_time(0.833, guess["sunset"] or 18, False),
            "isha": day.angle_time(m.isha, guess["isha"] or 18, False) if m.isha else None,
        }
    t = {k: (v - lng / 15 if v is not None else None) for k, v in guess.items()}
    t["maghrib"] = t["sunset"]
    if m.isha_minutes and t["maghrib"] is not None:
        t["isha"] = t["maghrib"] + m.isha_minutes / 60
    # Far north in summer the sun may not reach Fajr or Isha's angle: use a share of the night
    # (the "angle-based" rule of PrayTimes and Aladhan).
    if t["sunrise"] is not None and t["sunset"] is not None:
        night = 24 - (t["sunset"] - t["sunrise"])
        limit = m.fajr / 60 * night
        if t["fajr"] is None or t["sunrise"] - t["fajr"] > limit:
            t["fajr"] = t["sunrise"] - limit
        if not m.isha_minutes:
            limit = m.isha / 60 * night
            if t["isha"] is None or t["isha"] - t["sunset"] > limit:
                t["isha"] = t["sunset"] + limit
    midnight = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    out = {}
    for name in ORDER:
        hours = t[name] + m.adjust.get(name, 0) / 60
        exact = midnight + timedelta(hours=hours)
        out[name] = (exact + timedelta(seconds=30)).replace(second=0, microsecond=0)
    return out


def local_times(d: date, lat: float, lng: float, method: str) -> dict[str, datetime]:
    """The day's times in the laptop's clock time (the local date d)."""
    def on(day: date) -> dict[str, datetime]:
        return {k: v.astimezone() for k, v in times_utc(day, lat, lng, method).items()}
    # A time in UTC may fall on the next or previous local day; take each prayer from the
    # UTC day whose local date is d.
    out = {}
    for day in (d - timedelta(days=1), d, d + timedelta(days=1)):
        for k, v in on(day).items():
            if v.date() == d:
                out[k] = v
    return {k: out[k] for k in ORDER if k in out}


def next_prayer(now: datetime, lat: float, lng: float, method: str) -> tuple[str, datetime]:
    """The next of the five prayers after now (tomorrow's Fajr after Isha)."""
    today = now.astimezone().date()
    for day in (today, today + timedelta(days=1)):
        for name, when in local_times(day, lat, lng, method).items():
            if name in PRAYERS and when > now:
                return name, when
    raise RuntimeError("no prayer found in two days")
