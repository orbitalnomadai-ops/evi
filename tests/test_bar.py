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
