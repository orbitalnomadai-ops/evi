"""Prayer times (roadmap 10): calculation, cities, location, questions and reminders.
No real location, internet or clock is used: fakes stand in for all three."""
import subprocess
from datetime import date, datetime, timedelta, timezone

import pytest

from core import location as loc
from core.language import load_language
from core.places import City, find, nearest, parse_line, place_name
from core.prayer import METHODS, local_times, method_for, next_prayer, times_utc
from core.prayer_clock import PrayerClock, say_time, say_wait
from ui.status import Status
from voice.turn import handle_text

TRT = timezone(timedelta(hours=3))


def hm(dt, tz=TRT):
    return dt.astimezone(tz).strftime("%H:%M")


# ---- the calculation -------------------------------------------------------------------------

def test_istanbul_matches_diyanet_official_table():
    # namazvakitleri.diyanet.gov.tr, Istanbul, 21 December 2026 (fetched 2026-12-21)
    official = ["06:46", "08:18", "13:07", "15:25", "17:46", "19:12"]
    ours = [hm(t) for t in times_utc(date(2026, 12, 21), 41.0082, 28.9784, "diyanet").values()]
    assert all(abs(int(a[:2]) * 60 + int(a[3:]) - int(b[:2]) * 60 - int(b[3:])) <= 1
               for a, b in zip(ours, official))


@pytest.mark.parametrize("city, lat, lng, method, day, aladhan_utc", [
    # Aladhan, same method, school 0, timezonestring UTC (fetched 2026-12-21)
    ("Mecca", 21.4225, 39.8262, "umm_al_qura", date(2026, 6, 21),
     {"fajr": "01:11", "dhuhr": "09:22", "asr": "12:42", "maghrib": "16:06", "isha": "17:36"}),
    # far north in summer: Fajr and Isha come from the night-share rule
    ("Oslo", 59.9139, 10.7522, "mwl", date(2026, 6, 21),
     {"fajr": "00:21", "dhuhr": "11:19", "asr": "16:00", "maghrib": "20:44", "isha": "22:12"}),
])
def test_matches_aladhan(city, lat, lng, method, day, aladhan_utc):
    t = times_utc(day, lat, lng, method)
    for name, theirs in aladhan_utc.items():
        h, m = map(int, theirs.split(":"))
        mine = t[name].hour * 60 + t[name].minute
        assert abs(mine - (h * 60 + m)) <= 1, (city, name, hm(t[name], timezone.utc))


def test_times_are_in_order_everywhere_even_far_north_in_summer():
    for lat, lng in ((41.0, 29.0), (21.4, 39.8), (59.9, 10.7), (64.1, -21.9), (-33.9, 18.4)):
        for day in (date(2026, 6, 21), date(2026, 12, 21)):
            t = list(times_utc(day, lat, lng, "mwl").values())
            assert t == sorted(t), (lat, day)


def test_umm_al_qura_isha_is_90_minutes_after_maghrib():
    t = times_utc(date(2026, 12, 21), 21.4225, 39.8262, "umm_al_qura")
    assert t["isha"] - t["maghrib"] == timedelta(minutes=90)


def test_standard_asr_is_earlier_than_hanafi_would_be():
    t = times_utc(date(2026, 12, 21), 41.0, 29.0, "mwl")
    assert t["dhuhr"] < t["asr"] < t["maghrib"]


@pytest.mark.parametrize("country, fixed, method", [
    ("TR", "", "diyanet"), ("SA", "", "umm_al_qura"), ("FR", "", "uoif"), ("GB", "", "mwl"),
    ("", "", "mwl"), ("TR", "mwl", "mwl")])
def test_method_by_country_or_fixed(country, fixed, method):
    assert method_for(country, fixed) == method


def test_unknown_fixed_method_is_an_error():
    with pytest.raises(ValueError):
        method_for("TR", "my_own")


def test_local_times_belong_to_the_local_day():
    t = local_times(date(2026, 12, 21), 41.0, 29.0, "diyanet")
    assert list(t) == ["fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha"]
    assert all(v.date() == date(2026, 12, 21) for v in t.values())


def test_next_prayer_after_isha_is_tomorrows_fajr():
    late = datetime(2026, 12, 21, 23, 30).astimezone()
    name, when = next_prayer(late, 41.0, 29.0, "diyanet")
    assert name == "fajr" and when.date() == date(2026, 12, 22)


# ---- cities ----------------------------------------------------------------------------------

CITIES = (
    City("Istanbul", 41.01, 28.95, "TR", 15701602, ("istanbul", "stambul")),
    City("Uskudar", 41.02, 29.02, "TR", 582666, ("uskudar",)),
    City("Ankara", 39.93, 32.86, "TR", 3517182, ("ankara",)),
    City("Madinah", 24.47, 39.61, "SA", 1300000, ("madinah", "medina", "al madinah", "medine")),
    City("Medina", 41.14, -81.86, "US", 26000, ("medina",)),
    City("Paris", 48.85, 2.35, "FR", 2138551, ("paris",)),
)


def test_find_by_any_name_most_populous_first():
    assert find("Medina", CITIES).country == "SA"
    assert find("Médine", CITIES).name == "Madinah"
    assert find("nowhere", CITIES) is None


def test_a_district_is_named_by_its_big_city():
    city, km = place_name(41.02, 29.02, CITIES)
    assert city.name == "Istanbul" and km < 15
    assert nearest(41.02, 29.02, CITIES)[0].name == "Uskudar"


def test_parse_geonames_and_our_own_rows():
    geo = "\t".join(["1", "Malmo", "Malmo", "Malmoe,Malmö", "55.6", "13.0", "P", "PPLA", "SE",
                     "", "", "", "", "", "300000", "", "", "", ""])
    c = parse_line(geo)
    assert c.name == "Malmo" and c.country == "SE" and "malmoe" in c.names
    ours = parse_line("Malmo\tMalmo,Malmoe\t55.6\t13.0\tSE\t300000")
    assert ours.population == 300000


# ---- location --------------------------------------------------------------------------------

def fake_run(stdout):
    def run(*a, **k):
        return subprocess.CompletedProcess(a, 0, stdout=stdout, stderr="")
    return run


def test_windows_position_is_read():
    assert loc.windows_position(fake_run("41.01 28.95 120\n")) == (41.01, 28.95, 120.0)


@pytest.mark.parametrize("out", ["none\n", "", "garbage", "200 10 5"])
def test_no_windows_position(out):
    assert loc.windows_position(fake_run(out)) is None


def test_powershell_missing_is_no_position():
    def broken(*a, **k):
        raise FileNotFoundError("powershell")
    assert loc.windows_position(broken) is None


def test_saved_place_is_rounded(tmp_path):
    loc.save(loc.Place(41.012345, 28.987654, "Istanbul", "TR", "windows", 1.0), tmp_path / "l.json")
    back = loc.load(tmp_path / "l.json")
    assert (back.lat, back.lng, back.city) == (41.01, 28.99, "Istanbul")


# ---- the clock -------------------------------------------------------------------------------

class FakeHttp:
    def __init__(self, json_data=None, status=200, fail=False):
        self.json_data, self.status, self.fail, self.urls = json_data, status, fail, []

    def get(self, url, params=None):
        if self.fail:
            raise OSError("no internet")
        self.urls.append(url)
        data, status = self.json_data, self.status

        class R:
            status_code = status

            def json(self):
                return data
        return R()


def make_clock(tmp_path, now, position=None, http=None, **cfg):
    return PrayerClock({"moved_km": 20, **cfg}, locate=lambda: position, cities=CITIES,
                       now=lambda: now, path=tmp_path / "location.json",
                       client_factory=(lambda: http) if http else None)


NOON = datetime(2026, 12, 21, 12, 0, tzinfo=TRT)


def test_first_location_from_windows(tmp_path):
    clock = make_clock(tmp_path, NOON, position=(41.02, 29.02, 100))
    moved = clock.refresh()
    assert moved.city == "Istanbul" and clock.method == "diyanet"
    assert loc.load(tmp_path / "location.json").city == "Istanbul"     # kept for next start


def test_a_small_move_changes_nothing_a_big_one_is_announced(tmp_path):
    clock = make_clock(tmp_path, NOON, position=(41.02, 29.02, 100))
    clock.refresh()
    clock._locate = lambda: (41.05, 29.05, 100)                        # 4 km
    assert clock.refresh() is None
    clock._locate = lambda: (39.93, 32.86, 100)                        # Ankara, 350 km
    assert clock.refresh().city == "Ankara"


def test_no_windows_location_keeps_the_saved_place(tmp_path):
    loc.save(loc.Place(48.85, 2.35, "Paris", "FR", "windows", 1.0), tmp_path / "location.json")
    clock = make_clock(tmp_path, NOON, position=None)
    assert clock.refresh() is None and clock.place.city == "Paris" and clock.method == "uoif"


def test_a_named_place_holds_against_windows(tmp_path):
    clock = make_clock(tmp_path, NOON, position=(41.02, 29.02, 100))
    clock.set_place("Medina")
    assert clock.refresh() is None and clock.place.city == "Madinah"


def test_named_mode_never_asks_windows(tmp_path):
    asked = []
    clock = make_clock(tmp_path, NOON, location="named")
    clock._locate = lambda: asked.append(1)
    assert clock.refresh() is None and asked == []


@pytest.fixture
def en():
    return load_language("en")


def placed(tmp_path, now=NOON, **cfg):
    clock = make_clock(tmp_path, now, **cfg)
    clock.set_place("Istanbul")
    return clock


def test_when_is_asr(tmp_path, en):
    clock = placed(tmp_path)
    asr = clock.today()["asr"]
    assert clock.answer("Evi, when is Asr?", en) == f"Asr is at {say_time(asr, en)}."
    assert clock.answer("what time is asar", en).startswith("Asr is at")      # Whisper's spelling


def test_next_prayer_and_wait(tmp_path, en):
    clock = placed(tmp_path)
    said = clock.answer("what is the next prayer", en)
    assert said.startswith("The next prayer is Dhuhr at 1:07 PM, in 1 hour and 7 minutes")


def test_todays_times(tmp_path, en):
    said = placed(tmp_path).answer("prayer times", en)
    assert said.startswith("Prayer times in Istanbul: Fajr 6:4") and said.count(" PM") == 4


def test_where_and_set_place(tmp_path, en):
    clock = make_clock(tmp_path, NOON)
    assert "do not know where you are" in clock.answer("where am I", en)
    assert clock.answer("when is asr", en).startswith("I do not know where you are")
    assert clock.answer("I am in Medina", en) == \
        "Got it, you are in Madinah. I use the Umm al-Qura, Makkah method."
    assert clock.answer("where am I", en).startswith("You are in Madinah")


def test_a_sentence_that_is_not_a_city_is_left_alone(tmp_path, en):
    clock = placed(tmp_path)
    assert clock.answer("I am in a hurry", en) is None
    assert clock.place.city == "Istanbul"


@pytest.mark.parametrize("said", ["is it allowed to delay asr", "tell me about isha",
                                  "what time is it", "open notepad", "when does the shop open"])
def test_not_prayer_commands(tmp_path, en, said):
    assert placed(tmp_path).answer(said, en) is None


def test_french_and_turkish(tmp_path):
    clock = placed(tmp_path)
    fr, tr = load_language("fr"), load_language("tr")
    assert clock.answer("à quelle heure est le dhohr", fr) == "Dhohr est à 13:07."
    assert clock.answer("ikindi ne zaman", tr) == "İkindi vakti 15:25."
    assert clock.answer("ben şu an Ankara'dayım", tr).startswith("Tamam, Ankara")
    assert clock.answer("je suis à Paris maintenant", fr).startswith("Compris, vous êtes à Paris")


def test_reminders_are_said_once(tmp_path, en):
    clock = placed(tmp_path)
    asr = clock.today()["asr"]
    clock._now = lambda: asr + timedelta(minutes=1)
    assert clock.due() == [("now", "asr", 0)]
    assert clock.due() == []
    assert clock.reminder_text("now", "asr", 0, en) == "It is time for Asr."


def test_a_reminder_is_dropped_when_15_minutes_late(tmp_path):
    clock = placed(tmp_path)
    asr = clock.today()["asr"]
    clock._now = lambda: asr + timedelta(minutes=16)
    assert clock.due() == []


def test_reminder_before(tmp_path, en):
    clock = placed(tmp_path, remind_before_minutes=10)
    asr = clock.today()["asr"]
    clock._now = lambda: asr - timedelta(minutes=10)
    kind, prayer, minutes = clock.due()[0]
    assert (kind, prayer, minutes) == ("soon", "asr", 10)
    assert clock.reminder_text(kind, prayer, minutes, en) == "Asr is in 10 minutes."


def test_sunrise_is_never_reminded(tmp_path):
    clock = placed(tmp_path)
    sunrise = clock.today()["sunrise"]
    clock._now = lambda: sunrise + timedelta(minutes=1)
    assert clock.due() == []


@pytest.mark.parametrize("minutes, text", [(0, "0 minutes"), (1, "1 minute"), (60, "1 hour"),
                                           (125, "2 hours and 5 minutes")])
def test_spoken_wait(minutes, text, en):
    assert say_wait(minutes, en) == text


# ---- online, only when asked -----------------------------------------------------------------

def test_find_location_online(tmp_path, en):
    http = FakeHttp({"latitude": 48.857, "longitude": 2.352, "city": "Paris", "country_code": "FR"})
    clock = make_clock(tmp_path, NOON, http=http)
    assert clock.answer("find my location online", en) == \
        "I looked up your location online. You are in Paris."
    assert http.urls == [loc.ONLINE_SERVICE] and clock.method == "uoif"


def test_online_failure_and_switched_off(tmp_path, en):
    clock = make_clock(tmp_path, NOON, http=FakeHttp(fail=True))
    assert clock.answer("find my location online", en) == "I could not reach the online service."
    off = make_clock(tmp_path, NOON, http=FakeHttp(), online_lookup=False)
    assert "switched off" in off.answer("find my location online", en)


def test_nothing_goes_online_unless_asked(tmp_path, en):
    http = FakeHttp()
    clock = make_clock(tmp_path, NOON, http=http)
    for said in ("where am I", "when is asr", "prayer times", "I am in Paris", "next prayer"):
        clock.answer(said, en)
    assert http.urls == []


def test_check_times_online(tmp_path, en):
    clock = placed(tmp_path)
    t = times_utc(NOON.date(), clock.place.lat, clock.place.lng, "diyanet")
    theirs = {k.capitalize(): v.strftime("%H:%M") for k, v in t.items()}
    clock._client = FakeHttp({"data": {"timings": theirs}})
    assert clock.answer("check prayer times online", en) == \
        "I checked online with Aladhan. The times match."
    theirs["Asr"] = (t["asr"] + timedelta(minutes=5)).strftime("%H:%M")
    assert "Asr differs by 5 minutes" in clock.answer("check prayer times online", en)


# ---- in a turn -------------------------------------------------------------------------------

def test_prayer_questions_come_before_the_religion_rule(tmp_path, en):
    clock = placed(tmp_path)
    turn = handle_text("when is asr", [], {}, 3, send=None, lang=en, prayer=clock)
    assert turn.source == "prayer" and turn.spoken.startswith("Asr is at")
    other = handle_text("is it allowed to delay the prayer", [], {}, 3, send=None, lang=en,
                        prayer=clock)
    assert other.source == "religion" and "do not know" in other.spoken.lower()


def test_a_blocked_word_skips_prayer_commands(tmp_path, en):
    clock = placed(tmp_path)
    turn = handle_text("delete the prayer times", [], {}, 3, send=None, lang=en, prayer=clock)
    assert turn.source != "prayer"


def test_status_announcements_reach_the_assistant():
    status = Status()
    status.announce("It is time for Asr.")
    assert status.take_command() == ("announce", "It is time for Asr.", False)


@pytest.mark.parametrize("code", ["en", "fr", "tr"])
def test_no_prayer_word_is_blocked(code):
    lang = load_language(code)
    p = lang.prayer
    every = {w for k in ("next", "today", "when", "where", "set_place", "find_online",
                         "check_online") for phrase in p[k] for w in phrase.split()}
    every |= {w for v in p["names"].values() for phrase in v for w in phrase.split()}
    assert every and [w for w in every if lang.is_blocked(w) or lang.near_blocked(w)] == []


# ---- "is it time for prayer?" (heard 2026-12-21: it went to the scripture search) -------------

def at(clock, name, minutes):
    when = clock.today()[name] + timedelta(minutes=minutes)
    clock._now = lambda: when
    return clock


def test_is_it_time_for_prayer(tmp_path, en):
    clock = at(placed(tmp_path), "asr", 5)
    assert clock.answer("Is it time for prayer?", en).startswith(
        "It is Asr time, since 3:25 PM. Next is Maghrib at 5:4")
    assert clock.answer("is it time for asr", en).startswith("It is Asr time")


def test_after_sunrise_fajr_has_ended(tmp_path, en):
    clock = at(placed(tmp_path), "sunrise", 30)
    assert clock.answer("is it prayer time", en).startswith(
        "Fajr time ended at sunrise, 8:1")


def test_before_fajr_is_still_yesterdays_isha(tmp_path, en):
    clock = at(placed(tmp_path), "fajr", -60)
    assert clock.answer("is it time to pray", en).startswith("It is Isha time, since 7:1")


def test_is_it_time_in_french_and_turkish(tmp_path):
    clock = at(placed(tmp_path), "asr", 5)
    assert clock.answer("est-ce l'heure de la prière ?", load_language("fr")).startswith(
        "C'est l'heure de Asr, depuis 15:25")
    assert clock.answer("namaz vakti mi", load_language("tr")).startswith(
        "Şu an İkindi vakti, saat 15:25")
    assert clock.answer("ikindi vakti mi", load_language("tr")).startswith("Şu an İkindi")


@pytest.mark.parametrize("said", ["is it time for bed", "is it allowed to delay asr",
                                  "is it already late"])
def test_is_it_without_a_prayer_is_not_a_prayer_command(tmp_path, en, said):
    assert placed(tmp_path).answer(said, en) is None


def test_is_it_time_for_prayer_in_a_turn_is_not_scripture(tmp_path, en):
    clock = at(placed(tmp_path), "asr", 5)
    turn = handle_text("Is it time for prayer?", [], {}, 3, send=None, lang=en, prayer=clock)
    assert turn.source == "prayer" and "Quran" not in turn.spoken


def test_turkish_wait_has_no_double_space():
    assert say_wait(415, load_language("tr")) == "6 saat 55 dakika"
