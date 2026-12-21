"""EVI's floating bar (PySide6, owner's pick 2026-12-21 after the glow test).

A small always-on-top pill: the light on the left (grey waits, blue listens, purple thinks,
green speaks, amber offline), what EVI heard and said (fades after 10 s), the language and
online/offline tags, a keyboard button to type, and a stop button for EVI's voice.
Drag it anywhere; it remembers where. Right-click: spending, online/offline, hide text, quit.

The bar only reads ui.status.Status and sends it commands. Everything it asks goes through
the assistant's normal turn (the same safety checks as speech); the bar runs no actions itself.
Started by: python -m voice.assistant --bar
"""
import json
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QToolButton, QWidget

from core.config import DATA_DIR
from core.language import load_language
from ui.glow import rings
from ui.status import TEXT_SECONDS, Snapshot, Status

SETTINGS_FILE = DATA_DIR / "ui.json"
WIDTH, HEIGHT = 480, 64
LIGHT = 56                       # the light's square, at the bar's left end
FRAME_MS = 33
GLOW_BOOST = 1.6                 # the light is drawn brighter on the dark bar than in the test
FADE_SECONDS = 1.0
BACKGROUND = QColor(28, 28, 30, 235)
TEXT = QColor(240, 240, 240)
MUTED = QColor(165, 165, 170)
STOPPED = QColor(226, 75, 74)          # the emergency-stop tag
HEADLINES = {"idle": "Say \u201cEvi\u201d or press {hotkey}", "listening": "Listening\u2026",
             "thinking": "Thinking\u2026", "speaking": "Speaking"}


def light_state(snap: Snapshot) -> str:
    """Amber while waiting or thinking offline; listening and speaking keep their colours."""
    if snap.online is False and snap.state in ("idle", "thinking"):
        return "offline"
    return snap.state


def text_alpha(age: float) -> float:
    """1 while fresh, fading to 0 over a second after TEXT_SECONDS."""
    return max(0.0, min(1.0, (TEXT_SECONDS + FADE_SECONDS - age) / FADE_SECONDS))


def detail_line(snap: Snapshot) -> str:
    if snap.said and snap.state in ("idle", "speaking"):
        return f"EVI: {snap.said}"
    if snap.heard:
        return f"You: {snap.heard}"
    return ""


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(settings: dict) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, indent=1), encoding="utf-8")


class Bar(QWidget):
    def __init__(self, status: Status, hotkey: str = "Ctrl+Alt+E", settings: dict | None = None,
                 save=save_settings):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.status, self.hotkey, self._save = status, hotkey, save
        self.settings = dict(settings if settings is not None else load_settings())
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)     # never steal focus from your work
        self.setFixedSize(WIDTH, HEIGHT)
        self.setWindowTitle("EVI")
        self._t0 = time.monotonic()
        self._drag_from = None
        self.snap = Snapshot()

        self.type_button = self._button("\u2328", "Type to EVI", self.start_typing)
        self.stop_button = self._button("\u25a0", "Stop speaking", status.ask_stop)
        self.type_button.move(WIDTH - 76, 16)
        self.stop_button.move(WIDTH - 42, 16)

        self.entry = QLineEdit(self)
        self.entry.setPlaceholderText("Type to EVI, then Enter")
        self.entry.setGeometry(LIGHT + 10, 16, WIDTH - LIGHT - 96, 32)
        self.entry.setStyleSheet("QLineEdit { background: rgba(255,255,255,30); color: white;"
                                 " border: 1px solid rgba(255,255,255,60); border-radius: 8px;"
                                 " padding: 0 8px; }")
        self.entry.returnPressed.connect(self.send_typed)
        self.entry.hide()

        self._place()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(FRAME_MS)

    def _button(self, label: str, tip: str, action) -> QToolButton:
        b = QToolButton(self)
        b.setText(label)
        b.setToolTip(tip)
        b.setFixedSize(32, 32)
        b.setStyleSheet("QToolButton { color: white; background: rgba(255,255,255,25);"
                        " border: none; border-radius: 16px; font-size: 16px; }"
                        "QToolButton:hover { background: rgba(255,255,255,55); }")
        b.clicked.connect(action)
        return b

    def _place(self) -> None:
        """Last position, or bottom centre of the main screen."""
        screen = QApplication.primaryScreen().availableGeometry()
        x = self.settings.get("x", screen.center().x() - WIDTH // 2)
        y = self.settings.get("y", screen.bottom() - HEIGHT - 24)
        x = max(screen.left(), min(x, screen.right() - WIDTH))     # never off-screen
        y = max(screen.top(), min(y, screen.bottom() - HEIGHT))
        self.move(x, y)

    # ---- typing ---------------------------------------------------------------------------
    def start_typing(self) -> None:
        self.entry.show()
        self.activateWindow()
        self.entry.setFocus()

    def send_typed(self) -> None:
        self.status.ask_typed(self.entry.text())
        self.entry.clear()
        self.entry.hide()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.entry.isVisible():
            self.entry.clear()
            self.entry.hide()
            if self.snap.secret:                      # no PIN: the waiting action is cancelled
                self.status.ask_typed("cancel")
        else:
            super().keyPressEvent(event)

    # ---- dragging and the right-click menu ---------------------------------------------------
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_from is not None:
            self.move(event.globalPosition().toPoint() - self._drag_from)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_from is not None:
            self._drag_from = None
            self.settings.update(x=self.x(), y=self.y())
            self._save(self.settings)

    def menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("Emergency stop (Ctrl+Alt+S)", self.status.ask_emergency_stop)
        menu.addSeparator()
        lang = load_language(self.snap.language.lower()) if self.snap.language else None
        phrase = lambda key: lang.connection.get(key, ("",))[0] if lang else ""
        # asked as typed sentences: the assistant answers them aloud, through its normal turn
        for label, key in (("How much did I spend?", "spend"), ("Go offline", "offline"),
                           ("Go online", "online")):
            act = QAction(label, menu)
            act.setEnabled(bool(phrase(key)) and self.snap.online is not None)
            act.triggered.connect(lambda _=False, k=key: self.status.ask_typed(phrase(k)))
            menu.addAction(act)
        menu.addSeparator()
        hide = QAction("Hide text", menu, checkable=True)
        hide.setChecked(self.settings.get("hide_text", False))
        hide.toggled.connect(self.set_hide_text)
        menu.addAction(hide)
        menu.addAction("Quit EVI", QApplication.quit)
        return menu

    def contextMenuEvent(self, event) -> None:
        self.menu().exec(event.globalPos())

    def set_hide_text(self, hidden: bool) -> None:
        self.settings["hide_text"] = hidden
        self._save(self.settings)

    # ---- drawing ---------------------------------------------------------------------------
    def tick(self) -> None:
        was_secret = self.snap.secret
        self.snap = self.status.snapshot()
        self.stop_button.setVisible(self.snap.state == "speaking")
        if self.snap.secret != was_secret:          # EVI waits for a PIN: hide what is typed
            self.entry.setEchoMode(QLineEdit.Password if self.snap.secret else QLineEdit.Normal)
            self.entry.setPlaceholderText("Type your PIN, then Enter (Esc cancels)"
                                          if self.snap.secret else "Type to EVI, then Enter")
            if self.snap.secret:
                self.start_typing()
        self.update()

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pill = QPainterPath()
        pill.addRoundedRect(QRectF(0.5, 0.5, WIDTH - 1, HEIGHT - 1), HEIGHT / 2, HEIGHT / 2)
        p.fillPath(pill, BACKGROUND)
        self._paint_light(p)
        tags_left = self._paint_tags(p)
        if not self.entry.isVisible():
            self._paint_text(p, tags_left)
        p.end()

    def _paint_light(self, p: QPainter) -> None:
        colour, ring_list = rings(light_state(self.snap), self.snap.level,
                                  time.monotonic() - self._t0)
        centre = QPointF(4 + LIGHT / 2, HEIGHT / 2)
        p.setPen(Qt.NoPen)
        for ring in reversed(ring_list):
            c = QColor(colour)
            c.setAlphaF(min(1.0, ring.alpha * GLOW_BOOST))
            p.setBrush(c)
            rad = ring.radius * LIGHT / 2
            p.drawEllipse(centre, rad, rad)

    def _paint_text(self, p: QPainter, tags_left: float) -> None:
        left = LIGHT + 12
        width = int(tags_left - left - 10)          # never under the tags
        line = "" if self.settings.get("hide_text") else detail_line(self.snap)
        alpha = text_alpha(self.snap.text_age)
        two_lines = bool(line) and alpha > 0
        headline = HEADLINES[self.snap.state].format(hotkey=self.hotkey)
        p.setPen(TEXT)
        p.setFont(QFont("Segoe UI", 10, QFont.DemiBold))
        top = 10 if two_lines else (HEIGHT - 22) / 2
        p.drawText(QRectF(left, top, width, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(headline, Qt.ElideRight, width))
        if two_lines:
            c = QColor(MUTED)
            c.setAlphaF(alpha)
            p.setPen(c)
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(QRectF(left, 32, width, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(line, Qt.ElideRight, width))

    def _paint_tags(self, p: QPainter) -> float:
        """Draws the language and online/offline tags; returns where they start (left edge)."""
        tags = (["STOPPED"] if self.snap.stopped else []) + [self.snap.language or "EN"]
        if self.snap.online is not None:
            tags.append(("online" if self.snap.online else "offline")
                        + (f" \u00b7 {short_model(self.snap.model)}" if self.snap.model else ""))
        p.setFont(QFont("Segoe UI", 8))
        right = WIDTH - 84
        for tag in reversed(tags):
            w = p.fontMetrics().horizontalAdvance(tag) + 14
            box = QRectF(right - w, HEIGHT / 2 - 10, w, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(STOPPED if tag == "STOPPED" else QColor(255, 255, 255, 28))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(TEXT if tag == "STOPPED" else MUTED)
            p.drawText(box, Qt.AlignCenter, tag)
            right -= w + 6
        return right


def short_model(model: str) -> str:
    """'claude-haiku-5-5' -> 'Haiku', 'qwen3.5:4b' -> 'qwen3.5'."""
    if model.startswith("claude-"):
        return model.split("-")[1].capitalize()
    return model.split(":")[0]


def run_bar(status: Status, hotkey: str, worker_alive) -> int:
    """Show the bar until Quit, or until the assistant stops (worker_alive() turns False)."""
    import signal
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, lambda *_: app.quit())   # Ctrl+C in the terminal still quits
    bar = Bar(status, hotkey.title() if hotkey else "the hotkey")
    bar.show()
    watch = QTimer()                      # also lets Ctrl+C in the terminal reach Python
    watch.timeout.connect(lambda: None if worker_alive() else app.quit())
    watch.start(250)
    return app.exec()
