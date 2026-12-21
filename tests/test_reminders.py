"""Reminders and timers (roadmap 11). A fake clock and a temporary file stand in for the real ones."""
from datetime import datetime, timedelta, timezone

import pytest

from core.language import REMINDER_LISTS, load_language
from core.reminders import Item, Reminders, say_length
from ui.status import Status
from voice.turn import handle_text

TRT = timezone(timedelta(hours=3))
EVENING = datetime(2026, 12, 21, 23, 25, tzinfo=TRT)
MORNING = datetime(2026, 12, 22, 8, 0, tzinfo=TRT)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def en():
    return load_language("en")


@pytest.fixture
def fr():
    return load_language("fr")


@pytest.fixture
def tr():
    return load_language("tr")


def store(tmp_path, now=EVENING):
    clock = Clock(now)
    return Reminders(tmp_path / "reminders.json", now=clock), clock


# ---- setting them ----------------------------------------------------------------------------

@pytest.mark.parametrize("said, reply", [
    ("Remind me in 20 minutes to drink water.", "Okay, at 11:45 PM I will remind you: drink water."),
    ("remind me to call my mom in an hour and a half",
     "Okay, tomorrow at 12:55 AM I will remind you: call your mom."),
    ("Remind me tomorrow at 9 to call the bank",
     "Okay, tomorrow at 9:00 AM I will remind you: call the bank."),
    ("Evi, can you remind me at 7:30 pm tomorrow to take the medicine",
     "Okay, tomorrow at 7:30 PM I will remind you: take the medicine."),
    ("remind me in half an hour", "Okay, I will remind you at 11:55 PM."),
    ("wake me up at 6 am", "Okay, I will remind you tomorrow at 6:00 AM."),
    ("remind me in 2 days at noon to pay the rent",
     "Okay, on Wednesday at 12:00 PM I will remind you: pay the rent."),
    ("remind me at 9 tonight", "Okay, I will remind you tomorrow at 9:00 PM."),
])
def test_english_reminders(tmp_path, en, said, reply):
    rem, _ = store(tmp_path)
    assert rem.answer(said, en) == reply


def test_at_five_means_the_next_five_oclock(tmp_path, en):
    rem, clock = store(tmp_path, datetime(2026, 12, 22, 14, 0, tzinfo=TRT))
    assert rem.answer("remind me at 5 to stretch", en) == \
        "Okay, at 5:00 PM I will remind you: stretch."


@pytest.mark.parametrize("said, reply", [
    ("set a timer for 5 minutes", "Timer set for 5 minutes."),
    ("Set a timer for twenty five minutes", "Timer set for 25 minutes."),
    ("timer 30 seconds", "Timer set for 30 seconds."),
    ("set a timer for 1 hour and 15 minutes", "Timer set for 1 hour and 15 minutes."),
])
def test_english_timers(tmp_path, en, said, reply):
    rem, _ = store(tmp_path)
    assert rem.answer(said, en) == reply


def test_french(tmp_path, fr):
    rem, _ = store(tmp_path)
    assert rem.answer("Rappelle-moi dans 20 minutes d'appeler le médecin.", fr) == \
        "D'accord, je vous le rappellerai à 23:45 : appeler le médecin."
    assert rem.answer("rappelle-moi demain à 9h30 de prier", fr) == \
        "D'accord, je vous le rappellerai demain à 9:30 : prier."
    assert rem.answer("mets un minuteur de 5 minutes", fr) == "Minuteur réglé pour 5 minutes."
    assert rem.answer("rappelle-moi dans un quart d'heure de sortir", fr).startswith(
        "D'accord, je vous le rappellerai à 23:40")


def test_turkish(tmp_path, tr):
    rem, _ = store(tmp_path)
    assert rem.answer("bana 10 dakika sonra annemi aramayı hatırlat", tr) == \
        "Tamam, saat 23:35 hatırlatacağım: annemi aramayı."
    assert rem.answer("yarın saat 9'da raporu okumayı hatırlat", tr) == \
        "Tamam, yarın saat 9:00 hatırlatacağım: raporu okumayı."
    assert rem.answer("5 dakikalık zamanlayıcı kur", tr) == "Zamanlayıcı kuruldu: 5 dakika."
    assert rem.answer("akşam 9'da ilacımı hatırlat", tr) == \
        "Tamam, yarın saat 21:00 hatırlatacağım: ilacımı."


@pytest.mark.parametrize("said, key", [
    ("remind me to drink water", "need_time"), ("set a timer", "need_duration"),
    ("remind me in 40 days to renew it", "too_far"), ("set a timer for 25 hours", "timer_too_long")])
def test_what_is_missing_is_asked_for(tmp_path, en, said, key):
    rem, _ = store(tmp_path)
    assert rem.answer(said, en) == en.reply(key)
    assert rem.items == []


@pytest.mark.parametrize("said", ["what time is it", "open notepad", "how much time is left",
                                  "when is asr", "tell me about time management"])
def test_not_reminder_commands(tmp_path, en, said):
    rem, _ = store(tmp_path)
    assert rem.answer(said, en) is None


def test_at_most_50(tmp_path, en):
    rem, _ = store(tmp_path)
    for _ in range(50):
        rem.answer("set a timer for 5 minutes", en)
    assert rem.answer("set a timer for 5 minutes", en) == en.reply("too_many", count=50)


# ---- listing and cancelling ------------------------------------------------------------------

def test_list_and_time_left(tmp_path, en):
    rem, clock = store(tmp_path)
    assert rem.answer("what are my reminders", en) == "You have no reminders or timers."
    rem.answer("set a timer for 5 minutes", en)
    rem.answer("remind me tomorrow at 9 to call the bank", en)
    clock.now += timedelta(minutes=2)
    assert rem.answer("what are my reminders?", en) == \
        "You have: a timer with 3 minutes left; tomorrow at 9:00 AM, call the bank."
    assert rem.answer("how much time is left", en) == "You have: a timer with 3 minutes left."


def test_cancel_by_words_or_all(tmp_path, en):
    rem, _ = store(tmp_path)
    rem.answer("remind me tomorrow at 9 to call the bank", en)
    rem.answer("remind me in an hour to call my mom", en)
    rem.answer("set a timer for 5 minutes", en)
    assert rem.answer("cancel the reminder to call the bank", en) == \
        "Okay, cancelled: tomorrow at 9:00 AM, call the bank."
    assert rem.answer("cancel the timer", en) == "Okay, cancelled: a timer with 5 minutes left."
    assert [x.what for x in rem.items] == ["call your mom"]


def test_which_one_when_unclear(tmp_path, en):
    rem, _ = store(tmp_path)
    rem.answer("remind me tomorrow at 9 to call the bank", en)
    rem.answer("remind me in an hour to drink water", en)
    assert rem.answer("cancel the reminder", en).startswith("Which one? You have:")
    assert len(rem.items) == 2
    assert rem.answer("cancel all reminders", en).startswith("Okay, cancelled:")
    assert rem.items == []


def test_cancel_in_french_and_turkish(tmp_path, fr, tr):
    rem, _ = store(tmp_path)
    rem.answer("mets un minuteur de 5 minutes", fr)
    assert rem.answer("annule le minuteur", fr).startswith("D'accord, annulé : un minuteur")
    rem.answer("5 dakikalık zamanlayıcı kur", tr)
    assert rem.answer("zamanlayıcıyı iptal et", tr).startswith("Tamam, iptal edildi")
    assert rem.items == []


# ---- when they come due ----------------------------------------------------------------------

def test_due_once_then_gone(tmp_path, en):
    rem, clock = store(tmp_path)
    rem.answer("Remind me in 20 minutes to drink water.", en)
    rem.answer("set a timer for 5 minutes", en)
    clock.now += timedelta(minutes=5, seconds=1)
    [(kind, item)] = rem.due()
    assert rem.announcement(kind, item, en) == "Your timer for 5 minutes is done."
    clock.now += timedelta(minutes=15)
    [(kind, item)] = rem.due()
    assert rem.announcement(kind, item, en) == "Reminder: drink water."
    assert rem.due() == [] and rem.items == []


def test_kept_through_a_restart_and_said_when_missed(tmp_path, en):
    rem, clock = store(tmp_path)
    rem.answer("remind me tomorrow at 9 to call the bank", en)
    later = Reminders(tmp_path / "reminders.json", now=Clock(datetime(2026, 12, 22, 9, 30, tzinfo=TRT)))
    assert [x.what for x in later.items] == ["call the bank"]
    [(kind, item)] = later.due()
    assert kind == "missed"
    assert later.announcement(kind, item, en) == \
        "While I was off, you had a reminder at 9:00 AM: call the bank."


def test_more_than_12_hours_late_is_dropped(tmp_path, en):
    rem, clock = store(tmp_path)
    rem.answer("set a timer for 5 minutes", en)
    rem.answer("Remind me in 20 minutes to drink water.", en)
    clock.now += timedelta(hours=13)
    assert {kind for kind, _ in rem.due()} == {"dropped"}
    assert all(rem.announcement("dropped", x, en) == "" for x in rem.items)


def test_a_broken_file_is_an_empty_list(tmp_path):
    (tmp_path / "reminders.json").write_text("{not json", encoding="utf-8")
    assert Reminders(tmp_path / "reminders.json").items == []


@pytest.mark.parametrize("seconds, text", [(30, "30 seconds"), (1, "1 second"), (300, "5 minutes"),
                                           (5400, "1 hour and 30 minutes")])
def test_spoken_length(seconds, text, en):
    assert say_length(seconds, en) == text


# ---- in a turn -------------------------------------------------------------------------------

def test_reminders_come_before_the_religion_rule(tmp_path, en):
    rem, _ = store(tmp_path)
    turn = handle_text("remind me at 9 tonight to pray", [], {}, 3, send=None, lang=en,
                       reminders=rem)
    assert turn.source == "reminder" and turn.spoken.endswith("pray.")


def test_a_blocked_word_is_never_a_reminder(tmp_path, en):
    rem, _ = store(tmp_path)
    turn = handle_text("remind me in 5 minutes to delete the files", [], {}, 3, send=None,
                       lang=en, reminders=rem)
    assert turn.source != "reminder" and rem.items == []


def test_announcements_go_through_status():
    status = Status()
    status.announce("Reminder: drink water.", follow_up=True)
    assert status.take_command() == ("announce", "Reminder: drink water.", True)


@pytest.mark.parametrize("code", ["en", "fr", "tr"])
def test_no_reminder_word_is_blocked(code):
    lang = load_language(code)
    r = lang.reminders
    every = {w for key in REMINDER_LISTS for phrase, _ in r[key] for w in phrase}
    every |= {w for phrases in r["units"].values() for phrase, _ in phrases for w in phrase}
    assert every and [w for w in every if lang.is_blocked(w)] == []


# ---- repeating reminders (2026-12-22) --------------------------------------------------------

TUESDAY = datetime(2026, 12, 22, 10, 0, tzinfo=TRT)


@pytest.mark.parametrize("said, reply", [
    ("remind me every day at 7 to take my medicine",
     "Okay, every day at 7:00 AM I will remind you: take your medicine."),
    ("remind me every evening at 9 to read", "Okay, every day at 9:00 PM I will remind you: read."),
    ("remind me every weekday at 8 to check email",
     "Okay, every weekday at 8:00 AM I will remind you: check email."),
    ("remind me every Friday at 1 pm to go to the mosque",
     "Okay, every Friday at 1:00 PM I will remind you: go to the mosque."),
    ("remind me on Fridays at 9 to call my dad",
     "Okay, every Friday at 9:00 AM I will remind you: call your dad."),
    ("remind me on Friday at 9 to call the bank",
     "Okay, on Friday at 9:00 AM I will remind you: call the bank."),
])
def test_repeating_and_weekday_reminders(tmp_path, en, said, reply):
    rem, _ = store(tmp_path, TUESDAY)
    assert rem.answer(said, en) == reply


def test_repeat_needs_a_time_and_a_supported_rhythm(tmp_path, en):
    rem, _ = store(tmp_path, TUESDAY)
    assert rem.answer("remind me every day to drink water", en) == en.reply("repeat_need_time")
    assert rem.answer("remind me every 2 hours to stretch", en) == en.reply("repeat_unsupported")
    assert rem.items == []


def test_french_and_turkish_repeats(tmp_path, fr, tr):
    rem, _ = store(tmp_path, TUESDAY)
    assert rem.answer("rappelle-moi tous les lundis à 9h de faire les courses", fr) == \
        "D'accord, je vous le rappellerai chaque lundi à 9:00 : faire les courses."
    assert rem.answer("rappelle-moi chaque jour de semaine à 8h de lire", fr) == \
        "D'accord, je vous le rappellerai en semaine à 8:00 : lire."
    assert rem.answer("cumaları saat 9'da babamı aramayı hatırlat", tr) == \
        "Tamam, her Cuma saat 9:00 hatırlatacağım: babamı aramayı."
    assert rem.answer("hafta içi her gün saat 8'de e-postaları hatırlat", tr) == \
        "Tamam, hafta içi her gün saat 8:00 hatırlatacağım: e-postaları."


def test_a_daily_reminder_rings_and_moves_to_the_next_day(tmp_path, en):
    rem, clock = store(tmp_path, TUESDAY)
    rem.answer("remind me every day at 11 to stretch", en)
    clock.now = TUESDAY.replace(hour=11, second=5)
    [(kind, item)] = rem.due()
    assert kind == "due" and rem.announcement(kind, item, en) == "Reminder: stretch."
    [left] = rem.items
    assert left.when == TUESDAY.replace(hour=11) + timedelta(days=1) and left.repeat == "daily"


def test_a_weekday_reminder_skips_the_weekend(tmp_path, en):
    friday = datetime(2026, 12, 25, 7, 0, tzinfo=TRT)
    rem, clock = store(tmp_path, friday)
    rem.answer("remind me every weekday at 8 to check email", en)
    clock.now = friday.replace(hour=8, second=1)
    rem.due()
    assert rem.items[0].when == datetime(2026, 12, 28, 8, 0, tzinfo=TRT)     # Monday


def test_a_missed_repeat_is_said_and_rescheduled(tmp_path, en):
    rem, clock = store(tmp_path, TUESDAY)
    rem.answer("remind me every day at 11 to stretch", en)
    later = Reminders(tmp_path / "reminders.json", now=Clock(TUESDAY.replace(hour=13)))
    [(kind, _)] = later.due()
    assert kind == "missed" and later.items[0].when.day == 23
    much_later = Reminders(tmp_path / "reminders.json",
                           now=Clock(datetime(2026, 12, 25, 12, 0, tzinfo=TRT)))
    much_later.due()                                    # more than 12 hours late: quietly moved
    assert much_later.items[0].when == datetime(2026, 12, 26, 11, 0, tzinfo=TRT)


def test_cancel_a_repeating_reminder(tmp_path, en):
    rem, _ = store(tmp_path, TUESDAY)
    rem.answer("remind me every day at 7 to take my medicine", en)
    rem.answer("remind me tomorrow at 9 to call the bank", en)
    assert rem.answer("cancel the reminder to take my medicine", en) == \
        "Okay, cancelled: every day at 7:00 AM, take your medicine."


# ---- snooze ----------------------------------------------------------------------------------

def ring(rem, clock, en):
    """Let the next item ring as the background thread would."""
    [(kind, item)] = rem.due()
    rem.last = (item, clock.now)
    return rem.announcement(kind, item, en)


def test_snooze_after_a_reminder_rang(tmp_path, en):
    rem, clock = store(tmp_path, TUESDAY)
    rem.answer("remind me in 5 minutes to drink water", en)
    clock.now += timedelta(minutes=5, seconds=1)
    assert ring(rem, clock, en) == "Reminder: drink water."
    assert rem.answer("snooze", en) == "Okay, I will remind you again in 10 minutes."
    clock.now += timedelta(minutes=10, seconds=1)
    assert ring(rem, clock, en) == "Reminder: drink water."
    assert rem.answer("snooze 3 minutes", en) == "Okay, I will remind you again in 3 minutes."


def test_snooze_a_timer(tmp_path, en):
    rem, clock = store(tmp_path, TUESDAY)
    rem.answer("set a timer for 5 minutes", en)
    clock.now += timedelta(minutes=5, seconds=1)
    ring(rem, clock, en)
    rem.answer("remind me again in 2 minutes", en)
    clock.now += timedelta(minutes=2, seconds=1)
    assert ring(rem, clock, en) == "Your timer for 2 minutes is done."


def test_nothing_to_snooze_after_15_minutes(tmp_path, en):
    rem, clock = store(tmp_path, TUESDAY)
    rem.answer("remind me in 5 minutes to drink water", en)
    clock.now += timedelta(minutes=5, seconds=1)
    ring(rem, clock, en)
    clock.now += timedelta(minutes=16)
    assert rem.answer("snooze", en) == "There is nothing to snooze."
    assert rem.items == []


def test_remind_me_again_without_a_recent_ring_is_a_new_reminder(tmp_path, en):
    rem, _ = store(tmp_path, TUESDAY)
    assert rem.answer("remind me again in 10 minutes to stretch", en) == \
        "Okay, at 10:10 AM I will remind you: stretch."


def test_snooze_in_french_and_turkish(tmp_path, fr, tr):
    rem, clock = store(tmp_path, TUESDAY)
    rem.answer("mets un minuteur de 5 minutes", fr)
    clock.now += timedelta(minutes=5, seconds=1)
    ring(rem, clock, fr)
    assert rem.answer("repousse de 5 minutes", fr) == "D'accord, je vous le rappellerai dans 5 minutes."
    clock.now += timedelta(minutes=5, seconds=1)
    ring(rem, clock, tr)
    assert rem.answer("ertele", tr) == "Tamam, 10 dakika sonra tekrar hatırlatacağım."
