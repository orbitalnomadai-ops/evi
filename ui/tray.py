"""EVI's icon in the Windows system tray (next to the clock), while EVI runs with --bar.

The dot takes the light's colour (grey waits, blue listens, purple thinks, green speaks, amber
offline, red stopped). Click it to show or hide the bar; when the bar sits behind other apps
("Always on top" off), a click brings it to the front instead. Right-click: show/hide the bar, listen
now, emergency stop, quit EVI. Closing the bar (its x button) only hides it: EVI keeps
listening for "Evi" and the hotkeys, and this icon brings the bar back.
"""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from ui.glow import STATES
from ui.status import Snapshot

STOPPED_COLOUR = "#E24B4A"
TIPS = {"idle": "waiting for \u201cEvi\u201d", "listening": "listening", "thinking": "thinking",
        "speaking": "speaking", "offline": "offline, waiting", "stopped": "STOPPED"}


def tray_state(snap: Snapshot, light: str) -> str:
    """The icon's state: 'stopped' wins over the light's own state."""
    return "stopped" if snap.stopped else light


def dot_icon(state: str, size: int = 32) -> QIcon:
    """A round dot in the state's colour, drawn in code (no image file needed)."""
    colour = STOPPED_COLOUR if state == "stopped" else STATES.get(state, STATES["idle"])[0]
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QColor(255, 255, 255, 200))
    p.setBrush(QColor(colour))
    p.drawEllipse(2, 2, size - 4, size - 4)
    p.end()
    return QIcon(pixmap)


class Tray:
    def __init__(self, bar, status, light_state):
        self.bar, self.status, self.light_state = bar, status, light_state
        self.icon = QSystemTrayIcon(dot_icon("idle"))
        self.icon.setToolTip("EVI")
        self.icon.activated.connect(self._clicked)
        self.menu = QMenu()
        self.toggle_action = QAction("Hide the bar", self.menu)
        self.toggle_action.triggered.connect(self.show_or_hide)
        self.menu.addAction(self.toggle_action)
        self.menu.addAction("Listen now", status.ask_listen)
        self.menu.addAction("Emergency stop (Ctrl+Alt+S)", status.ask_emergency_stop)
        self.menu.addSeparator()
        self.menu.addAction("Quit EVI", QApplication.quit)
        self.menu.aboutToShow.connect(self._update_menu)
        self.icon.setContextMenu(self.menu)
        self._shown_state = None
        self._told_hidden = False
        self.timer = QTimer()
        self.timer.timeout.connect(self.refresh)
        self.timer.start(250)

    def show(self) -> None:
        self.icon.show()

    def refresh(self) -> None:
        """Repaint the dot only when the state changes (four checks a second)."""
        snap = self.status.snapshot()
        state = tray_state(snap, self.light_state(snap))
        if state != self._shown_state:
            self._shown_state = state
            self.icon.setIcon(dot_icon(state))
            self.icon.setToolTip(f"EVI: {TIPS.get(state, state)}")

    def _update_menu(self) -> None:
        self.toggle_action.setText("Hide the bar" if self.bar.isVisible() else "Show the bar")

    def _clicked(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.toggle_bar()

    def toggle_bar(self) -> None:
        if not self.bar.isVisible():
            self.bar.bring_to_front()
        elif not self.bar.on_top:              # behind other apps: bring it forward first
            self.bar.bring_to_front()
        else:
            self.hide_bar()

    def show_or_hide(self) -> None:
        """The menu's "Show/Hide the bar": exactly what it says."""
        if self.bar.isVisible():
            self.hide_bar()
        else:
            self.bar.bring_to_front()

    def hide_bar(self) -> None:
        self.bar.hide()
        if not self._told_hidden:          # once per run: say where EVI went
            self._told_hidden = True
            self.icon.showMessage("EVI is still running",
                                  "Say \u201cEvi\u201d as usual. Click this icon to bring the bar back.",
                                  QSystemTrayIcon.Information, 4000)
