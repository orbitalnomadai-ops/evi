"""EVI's icon in the Windows system tray (next to the clock), while EVI runs with --bar.

The dot takes the light's colour (grey waits, blue listens, purple thinks, green speaks, amber
offline, red stopped). Click it to show or hide the bar; when the bar sits behind other apps
("Always on top" off), a click brings it to the front instead. Right-click: show/hide the bar, listen
now, emergency stop, quit EVI. Closing the bar (its x button) only hides it: EVI keeps
listening for "Evi" and the hotkeys, and this icon brings the bar back.
"""
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from ui.glow import STATES
from ui.status import Snapshot

STOPPED_COLOUR = "#E24B4A"
TIPS = {"idle": "waiting for \u201cEvi\u201d", "listening": "listening", "thinking": "thinking",
        "speaking": "speaking", "offline": "offline, waiting", "stopped": "STOPPED"}


def tray_state(snap: Snapshot, light: str) -> str:
    """The icon's state: 'stopped' wins over the light's own state."""
    return "stopped" if snap.stopped else light


def dot_pixmap(state: str, size: int) -> QPixmap:
    """EVI's light in miniature: a dark disc with a coloured centre, so it shows on a light or a
    dark taskbar. A stop adds a red ring."""
    colour = QColor(STATES.get(state, STATES["idle"])[0] if state != "stopped" else "#9a9aa0")
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(28, 28, 30))
    p.drawEllipse(QRectF(0.5, 0.5, size - 1, size - 1))
    inner = size * 0.52
    p.setBrush(colour)
    p.drawEllipse(QRectF((size - inner) / 2, (size - inner) / 2, inner, inner))
    if state == "stopped":
        width = max(1.5, size / 10)
        p.setPen(QPen(QColor(STOPPED_COLOUR), width))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(width / 2, width / 2, size - width, size - width))
    p.end()
    return pixmap


def dot_icon(state: str, size: int = 32) -> QIcon:
    """The tray icon, drawn in code at the sizes Windows uses (no image file needed)."""
    icon = QIcon()
    for s in sorted({16, 20, 24, 32, 48, size}):
        icon.addPixmap(dot_pixmap(state, s))
    return icon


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
        self.routines_menu = self.menu.addMenu("Routines")
        self.routines_menu.menuAction().setVisible(False)     # shown when there are routines
        self.menu.addSeparator()
        self.menu.addAction("Settings...", self._settings)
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

    def _fill_routines(self) -> None:
        """Rebuilt each time the menu opens: the routines in the current language."""
        self.routines_menu.clear()
        code = (self.status.snapshot().language or "en").lower()
        items = self.status.routine_menu(code)
        self.routines_menu.menuAction().setVisible(bool(items))
        for label, said in items:
            self.routines_menu.addAction(label, lambda s=said: self.status.ask_typed(s))

    def _settings(self) -> None:
        from ui.bar import open_settings
        open_settings()

    def _update_menu(self) -> None:
        self.toggle_action.setText("Hide the bar" if self.bar.isVisible() else "Show the bar")
        self._fill_routines()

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
