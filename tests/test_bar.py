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


def make_bar(status=None, settings=None, animate=False):
    saved = []
    bar = Bar(status or Status(), "Ctrl+Alt+E", settings=settings or {}, save=saved.append)
    if not animate:
        bar.anim_seconds = 0                 # most tests check the end result at once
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
    labels = [a.text() for a in tray.menu.actions() if a.text() and a.isVisible()]
    assert labels == ["Hide the bar", "Listen now", "Emergency stop (Ctrl+Alt+S)", "Settings...",
                      "Quit EVI"]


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


# ---- layout: no overlaps, the light never moves (owner's request 2026-12-21) ------------------

def _rect(w):
    g = w.geometry()
    return g.left(), g.right()


def test_buttons_do_not_touch_each_other_or_the_round_end(app):
    from ui.bar import END_PAD, WIDTH
    bar, _ = make_bar(settings={"compact": False, "x": 100})
    t, c = _rect(bar.type_button), _rect(bar.close_button)
    assert t[1] < c[0] - 2                                   # a gap between them
    assert c[1] <= WIDTH - END_PAD                           # clear of the rounded end
    left, right = bar.content_span()
    assert bar.entry.geometry().right() <= right < t[0]      # typing field stops before buttons


def test_near_the_right_edge_the_bar_opens_leftwards_and_the_light_stays(app):
    from PySide6.QtWidgets import QApplication
    screen = QApplication.primaryScreen().availableGeometry()
    bar, _ = make_bar(settings={"x": screen.right() - 70, "y": 100})
    light = bar.x() + bar.light_centre_x()
    bar.set_expanded(True)
    assert bar.flipped and bar.x() + bar.light_centre_x() == light
    t, c = _rect(bar.type_button), _rect(bar.close_button)
    assert c[1] < t[0] and t[1] < bar.content_span()[0]      # buttons at the left end now
    bar.set_expanded(False)
    assert bar.x() + bar.light_centre_x() == light


def test_crowded_tags_drop_the_model_name(app):
    status = Status()
    status.set(stopped=True, language="TR", online=False, model="qwen3.5:4b")
    bar, _ = make_bar(status, settings={"compact": False})
    bar.tick()
    assert bar._tags(with_model=True)[-1] == "offline \u00b7 qwen3.5"
    bar.grab()                                               # paints without errors


def test_tray_dot_has_every_size(app):
    from ui.tray import dot_icon
    sizes = {s.width() for s in dot_icon("stopped").availableSizes()}
    assert {16, 24, 32} <= sizes


# ---- live: animation, captions, tap to talk (owner's request 2026-12-21) ----------------------

def test_the_bar_grows_out_of_the_light(app):
    import time as _time
    from ui.bar import HEIGHT, WIDTH
    status = Status()
    bar, _ = make_bar(status, settings={"x": 100, "y": 100}, animate=True)
    bar.show()
    light = bar.x() + bar.light_centre_x()
    status.set(state="listening")
    bar.tick()
    assert bar.expanded and bar._anim is not None and bar.width() < WIDTH
    assert not bar.close_button.isVisible()                    # buttons wait until it is open
    bar.grab()                                                 # paints the light only, no error
    _time.sleep(bar.anim_seconds + 0.05)
    bar.tick()
    assert bar.width() == WIDTH and bar._anim is None and bar.close_button.isVisible()
    assert bar.x() + bar.light_centre_x() == light
    status.set(state="idle")
    status._text_at = -1e9
    bar.tick()
    _time.sleep(bar.anim_seconds + 0.05)
    bar.tick()
    assert bar.width() == HEIGHT and bar.x() + bar.light_centre_x() == light


@pytest.mark.parametrize("progress, shown", [(0.0, "One"), (0.5, "One two three four"),
                                             (1.0, "One two three four five six")])
def test_captions_follow_the_voice(progress, shown):
    from ui.bar import caption
    assert caption("One two three four five six", progress) == shown


def test_status_reports_how_much_was_spoken():
    now = [100.0]
    status = Status(clock=lambda: now[0])
    status.speaking([0.5] * 10)                                # 10 x 80 ms = 0.8 s of voice
    now[0] += 0.4
    assert abs(status.snapshot().progress - 0.5) < 0.01


def test_tapping_the_light_talks_or_stops(app):
    status = Status()
    stopped = []
    status.stop_speaking = lambda: stopped.append(True)
    bar, _ = make_bar(status)
    bar.tick()
    bar.tap_light()
    assert status.take_command() == ("listen", "")
    status.set(state="speaking")
    bar.tick()
    bar.tap_light()
    assert stopped == [True]


def test_a_tap_is_not_a_drag(app):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent
    status = Status()
    bar, saved = make_bar(status, settings={"x": 100, "y": 100})
    bar.show()
    bar.tick()
    local = QPointF(32, 32)
    glob = QPointF(bar.mapToGlobal(QPoint(32, 32)))
    for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
        ev = QMouseEvent(kind, local, glob, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        (bar.mousePressEvent if kind == QEvent.MouseButtonPress else bar.mouseReleaseEvent)(ev)
    assert status.take_command() == ("listen", "") and saved == []   # no new position saved
