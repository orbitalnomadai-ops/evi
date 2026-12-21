"""The floating bar window (PySide6), drawn off-screen: no window appears during tests."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.bar import Bar, detail_line, light_state, short_model, text_alpha  # noqa: E402
from ui.status import Snapshot, Status  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def make_bar(status=None, settings=None):
    saved = []
    bar = Bar(status or Status(), "Ctrl+Alt+E", settings=settings or {}, save=saved.append)
    return bar, saved


def test_offline_turns_the_waiting_light_amber():
    assert light_state(Snapshot(state="idle", online=False)) == "offline"
    assert light_state(Snapshot(state="thinking", online=False)) == "offline"
    assert light_state(Snapshot(state="listening", online=False)) == "listening"
    assert light_state(Snapshot(state="idle", online=None)) == "idle"     # no online model at all


def test_lines_fade_after_ten_seconds():
    assert text_alpha(0) == 1.0
    assert text_alpha(10.5) == pytest.approx(0.5)
    assert text_alpha(30) == 0.0


def test_detail_line_shows_the_answer_once_given():
    assert detail_line(Snapshot(state="thinking", heard="hi")) == "You: hi"
    assert detail_line(Snapshot(state="idle", heard="hi", said="Hello.")) == "EVI: Hello."


@pytest.mark.parametrize("model, short", [("claude-haiku-5-5", "Haiku"),
                                          ("claude-sonnet-5-5", "Sonnet"), ("qwen3.5:4b", "qwen3.5")])
def test_short_model_names(model, short):
    assert short_model(model) == short


@pytest.mark.parametrize("state", ["idle", "listening", "thinking", "speaking"])
def test_every_state_draws(app, state):
    s = Status()
    s.set(state=state, heard="open notepad", said="Opening Notepad.", online=False, model="qwen3.5:4b")
    bar, _ = make_bar(s)
    bar.tick()
    assert not bar.grab().isNull()
    assert bar.stop_button.isVisibleTo(bar) == (state == "speaking")


def test_typing_sends_the_sentence_to_the_assistant(app):
    s = Status()
    bar, _ = make_bar(s)
    bar.start_typing()
    bar.entry.setText("what time is it?")
    bar.send_typed()
    assert s.take_command() == ("typed", "what time is it?")
    assert not bar.entry.isVisibleTo(bar)


def test_stop_button_stops_the_voice(app):
    stopped = []
    s = Status()
    s.stop_speaking = lambda: stopped.append(True)
    bar, _ = make_bar(s)
    bar.stop_button.click()
    assert stopped == [True]


def test_menu_asks_through_the_language_pack(app):
    s = Status()
    s.set(language="FR", online=True, model="claude-haiku-5-5")
    bar, _ = make_bar(s)
    bar.tick()
    actions = {a.text(): a for a in bar.menu().actions()}
    actions["Go offline"].trigger()
    assert s.take_command() == ("typed", "reste hors ligne")


def test_menu_online_items_are_off_without_claude(app):
    bar, _ = make_bar()
    bar.tick()
    actions = {a.text(): a for a in bar.menu().actions()}
    assert not actions["Go online"].isEnabled()


def test_hide_text_is_remembered(app):
    bar, saved = make_bar()
    bar.set_hide_text(True)
    assert saved[-1]["hide_text"] is True


def test_position_is_kept_on_screen(app):
    bar, _ = make_bar(settings={"x": -5000, "y": 99999})
    screen = QApplication.primaryScreen().availableGeometry()
    assert screen.contains(bar.geometry())


def test_pin_typing_is_hidden_and_escape_cancels(app):
    from PySide6.QtWidgets import QLineEdit
    status = Status()
    bar, _ = make_bar(status)
    bar.show()
    status.set(secret=True)
    bar.tick()
    assert bar.entry.echoMode() == QLineEdit.Password and bar.entry.isVisible()
    bar.entry.setText("4821")
    bar.keyPressEvent(type("Key", (), {"key": lambda self: Qt.Key_Escape})())
    assert status.take_command() == ("typed", "cancel") and bar.entry.text() == ""
    status.set(secret=False)
    bar.tick()
    assert bar.entry.echoMode() == QLineEdit.Normal


def test_emergency_stop_from_the_menu(app):
    status = Status()
    pressed = []
    status.emergency_stop = lambda: pressed.append(True)
    bar, _ = make_bar(status)
    first = bar.menu().actions()[0]
    assert first.text().startswith("Emergency stop")
    first.trigger()
    assert pressed == [True]


def test_stopped_tag_is_drawn(app):
    status = Status()
    status.set(stopped=True)
    bar, _ = make_bar(status)
    bar.tick()
    assert bar.grab().width() > 0 and bar.snap.stopped


def test_close_button_shows_unless_speaking(app):
    status = Status()
    bar, _ = make_bar(status, settings={"compact": False})
    bar.show()
    bar.tick()
    assert bar.close_button.isVisible() and not bar.stop_button.isVisible()
    status.set(state="speaking")
    bar.tick()
    assert bar.stop_button.isVisible() and not bar.close_button.isVisible()


def test_close_hides_and_never_quits(app):
    bar, _ = make_bar()
    closed = []
    bar.on_close = lambda: closed.append(True)
    bar.close_bar()
    bar.close()                                    # Alt+F4 does the same, nothing more
    assert closed == [True, True]


def test_a_pin_brings_a_hidden_bar_back(app):
    status = Status()
    bar, _ = make_bar(status)
    bar.hide()
    status.set(secret=True)
    bar.tick()
    assert bar.isVisible()


def test_tray_toggles_the_bar_and_shows_the_state(app):
    from ui.bar import light_state
    from ui.tray import Tray, tray_state
    status = Status()
    bar, _ = make_bar(status)
    bar.show()
    tray = Tray(bar, status, light_state)
    tray.toggle_bar()
    assert not bar.isVisible()
    tray.toggle_bar()
    assert bar.isVisible()
    status.set(state="listening")
    tray.refresh()
    assert tray.icon.toolTip() == "EVI: listening"
    status.set(stopped=True)
    tray.refresh()
    assert tray.icon.toolTip() == "EVI: STOPPED"
    assert tray_state(Snapshot(stopped=True), "idle") == "stopped"
    labels = [a.text() for a in tray.menu.actions() if a.text()]
    assert labels == ["Hide the bar", "Listen now", "Emergency stop (Ctrl+Alt+S)", "Quit EVI"]


# ---- round when idle, always on top (owner's request 2026-12-21) ------------------------------

def test_round_by_default_and_full_when_needed(app):
    from ui.bar import HEIGHT, WIDTH
    status = Status()
    bar, _ = make_bar(status)
    bar.show()
    bar.tick()
    assert not bar.expanded and bar.width() == HEIGHT          # a round light, 64 x 64
    assert not bar.type_button.isVisible()
    status.set(state="listening")
    bar.tick()
    assert bar.expanded and bar.width() == WIDTH
    status.set(state="idle", said="Opened Notepad.")           # the answer is still showing
    bar.tick()
    assert bar.expanded
    status._text_at = -1e9                                     # ten seconds later
    bar.tick()
    assert not bar.expanded


@pytest.mark.parametrize("snap, hovering, typing, full", [
    (Snapshot(), False, False, False),
    (Snapshot(state="thinking"), False, False, True),
    (Snapshot(text_age=3.0), False, False, True),
    (Snapshot(secret=True), False, False, True),
    (Snapshot(), True, False, True),
    (Snapshot(), False, True, True)])
def test_when_the_full_bar_opens(snap, hovering, typing, full):
    from ui.bar import wants_full_bar
    assert wants_full_bar(snap, hovering, typing) is full


def test_hover_opens_it_and_it_stays_a_moment(app):
    bar, _ = make_bar()
    bar.show()
    bar.enterEvent(None)
    bar.tick()
    assert bar.expanded
    bar.leaveEvent(None)
    bar.tick()
    assert bar.expanded                                        # still open for 1.5 s
    bar._hover_until = 0.0
    bar.tick()
    assert not bar.expanded


def test_the_light_stays_where_it_is(app):
    bar, _ = make_bar(settings={"x": 100, "y": 100})
    bar.show()
    x = bar.x()
    bar.set_expanded(True)
    assert bar.x() == x
    bar.set_expanded(False)
    assert bar.x() == x


def test_round_mode_can_be_switched_off_and_is_saved(app):
    bar, saved = make_bar()
    bar.set_compact(False)
    bar.tick()
    assert bar.expanded and saved[-1]["compact"] is False
    labels = [a.text() for a in bar.menu().actions()]
    assert "Round when idle" in labels and "Always on top" in labels


def test_always_on_top_can_be_switched_off(app):
    bar, saved = make_bar()
    bar.show()
    assert bar.on_top
    bar.set_on_top(False)
    assert not bar.on_top and bar.isVisible() and saved[-1]["on_top"] is False
    bar2, _ = make_bar(settings={"on_top": False})
    assert not bar2.on_top


def test_tray_click_brings_a_bar_behind_apps_forward(app):
    from ui.bar import light_state
    from ui.tray import Tray
    status = Status()
    bar, _ = make_bar(status, settings={"on_top": False})
    bar.show()
    tray = Tray(bar, status, light_state)
    tray.toggle_bar()
    assert bar.isVisible()                                     # brought forward, not hidden
    tray.show_or_hide()
    assert not bar.isVisible()                                 # the menu item still hides it


def test_a_pin_opens_the_round_bar(app):
    status = Status()
    bar, _ = make_bar(status)
    bar.show()
    bar.tick()
    status.set(secret=True)
    bar.tick()
    assert bar.expanded and not bar.entry.isHidden()
