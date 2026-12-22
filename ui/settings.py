"""The settings window (2026-12-22): change EVI's settings and the PIN without editing files.

    python -m ui.settings          # on its own; also "Settings..." in the bar's and tray's menu

What can be changed, and each check, is in core/settings.py. Security settings (the voice
check, the stop key, the folders EVI may see) and the PIN itself need the current PIN once a PIN
exists. Three wrong PINs lock the window's security changes for 5 minutes. The PIN is typed in
hidden fields and never shown, printed or saved anywhere but as a scrypt hash (core/pin.py).
"""
from __future__ import annotations

import sys
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from core import pin, settings
from core.settings import Setting, SettingError

CHOICE_NAMES = {"en": "English", "fr": "French", "tr": "Turkish"}
LOCK_SECONDS = 300
MAX_TRIES = 3


class PinGate:
    """Asks for the current PIN; after three wrong tries, refuses for 5 minutes."""

    def __init__(self, pin_file=None):
        self.pin_file, self.wrong, self.locked_until = pin_file, 0, 0.0

    def locked(self) -> bool:
        return time.monotonic() < self.locked_until

    def try_pin(self, typed: str) -> bool:
        if self.locked():
            return False
        if pin.check_pin(typed, self.pin_file):
            self.wrong = 0
            return True
        self.wrong += 1
        if self.wrong >= MAX_TRIES:
            self.wrong, self.locked_until = 0, time.monotonic() + LOCK_SECONDS
        return False

    def ask(self, parent, why: str) -> bool:
        """True if no PIN is set or the owner typed it."""
        if not pin.has_pin(self.pin_file):
            return True
        if self.locked():
            QMessageBox.warning(parent, "EVI", "Three wrong PINs: security changes are locked "
                                               "for 5 minutes.")
            return False
        typed, ok = QInputDialog.getText(parent, "EVI", f"Your current PIN, to {why}:",
                                         QLineEdit.Password)
        if not ok:
            return False
        if self.try_pin(typed):
            return True
        QMessageBox.warning(parent, "EVI", "Wrong PIN; nothing changed.")
        return False


def _field(s: Setting, value):
    if s.kind == "bool":
        w = QCheckBox()
        w.setChecked(bool(value))
        return w, w.isChecked
    if s.kind == "int":
        w = QSpinBox()
        w.setRange(int(s.low), int(s.high))
        w.setValue(int(value or 0))
        return w, w.value
    if s.kind == "float":
        w = QDoubleSpinBox()
        w.setRange(s.low, s.high)
        w.setDecimals(2)
        w.setSingleStep(0.05 if s.high <= 2 else 0.5)
        w.setValue(float(value or 0))
        return w, lambda: round(w.value(), 3)
    if s.kind == "choice":
        w = QComboBox()
        for c in s.choices:
            w.addItem(CHOICE_NAMES.get(c, c or "(by country)"), c)
        w.setCurrentIndex(max(0, w.findData(value)))
        return w, w.currentData
    if s.kind == "folders":
        w = QPlainTextEdit("\n".join(value or []))
        w.setFixedHeight(120)
        return w, lambda: [l.strip() for l in w.toPlainText().splitlines() if l.strip()]
    w = QLineEdit(str(value or ""))
    return w, w.text


class SettingsWindow(QDialog):
    def __init__(self, path=None, pin_file=None, parent=None):
        super().__init__(parent)
        self.path = path or settings.CONFIG
        self.pin_file = pin_file
        self.gate = PinGate(pin_file)
        self.setWindowTitle("EVI settings")
        self.setMinimumWidth(560)
        self.values = settings.current(self.path)
        self.read = {}                     # setting id -> function returning the shown value
        tabs = QTabWidget()
        sections = []
        for s in settings.SETTINGS:
            if s.section not in sections:
                sections.append(s.section)
        for section in sections:
            page, form = QWidget(), QFormLayout()
            form.setRowWrapPolicy(QFormLayout.WrapAllRows)     # each label above its field
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            page.setLayout(form)
            if section == "Security":
                form.addRow(self._pin_row())
            for s in (x for x in settings.SETTINGS if x.section == section):
                sid = f"{s.table}.{s.key}"
                if sid not in self.values:
                    continue
                widget, getter = _field(s, self.values[sid])
                if s.help:
                    widget.setToolTip(s.help)
                label = QLabel(s.label + (" 🔒" if s.security else ""))
                label.setToolTip(s.help)
                form.addRow(label, widget)
                if s.help:
                    hint = QLabel(s.help)
                    hint.setWordWrap(True)
                    hint.setStyleSheet("color: gray; font-size: 11px; margin-bottom: 6px;")
                    form.addRow(hint)
                self.read[sid] = getter
            tabs.addTab(page, section)
        note = QLabel("🔒 needs your PIN once one is set. Blocked words and safety rules are not "
                      "settings: they change only through a reviewed edit.")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        save, cancel = QPushButton("Save"), QPushButton("Close")
        save.clicked.connect(self.save)
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(note)
        layout.addLayout(buttons)

    # ---- PIN ----------------------------------------------------------------------------------
    def _pin_row(self) -> QWidget:
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 8)
        self.pin_state = QLabel()
        self.set_pin_button = QPushButton()
        self.remove_pin_button = QPushButton("Remove PIN")
        self.set_pin_button.clicked.connect(self.set_pin)
        self.remove_pin_button.clicked.connect(self.remove_pin)
        box.addWidget(self.pin_state)
        box.addStretch()
        box.addWidget(self.set_pin_button)
        box.addWidget(self.remove_pin_button)
        self._show_pin_state()
        return row

    def _show_pin_state(self) -> None:
        has = pin.has_pin(self.pin_file)
        self.pin_state.setText("PIN: set (high-risk actions ask for it)" if has
                               else "PIN: not set (high-risk actions are blocked)")
        self.set_pin_button.setText("Change PIN" if has else "Set PIN")
        self.remove_pin_button.setEnabled(has)

    def set_pin(self) -> None:
        if not self.gate.ask(self, "change it"):
            return
        new, ok = QInputDialog.getText(self, "EVI", f"New PIN ({pin.MIN_DIGITS} to "
                                       f"{pin.MAX_DIGITS} digits):", QLineEdit.Password)
        if not ok:
            return
        if not pin.valid_format(new):
            QMessageBox.warning(self, "EVI", f"A PIN is {pin.MIN_DIGITS} to {pin.MAX_DIGITS} "
                                             "digits; nothing changed.")
            return
        again, ok = QInputDialog.getText(self, "EVI", "Type it again:", QLineEdit.Password)
        if not ok or again != new:
            QMessageBox.warning(self, "EVI", "The two PINs differ; nothing changed.")
            return
        pin.set_pin(new, self.pin_file)
        self._show_pin_state()
        QMessageBox.information(self, "EVI", "PIN saved. Restart the hub (python -m core.run) "
                                             "so it uses it.")

    def remove_pin(self) -> None:
        if not pin.has_pin(self.pin_file) or not self.gate.ask(self, "remove it"):
            return
        sure = QMessageBox.question(self, "EVI", "Remove the PIN? High-risk actions will be "
                                                 "blocked again until you set a new one.")
        if sure != QMessageBox.Yes:
            return
        pin.remove_pin(self.pin_file)
        self._show_pin_state()
        QMessageBox.information(self, "EVI", "PIN removed. Restart the hub so it knows.")

    # ---- saving -------------------------------------------------------------------------------
    def changes(self) -> dict:
        return {sid: get() for sid, get in self.read.items() if get() != self.values.get(sid)}

    def save(self) -> None:
        changes = self.changes()
        if not changes:
            QMessageBox.information(self, "EVI", "Nothing changed.")
            return
        if settings.needs_pin(changes) and not self.gate.ask(self, "change security settings"):
            return
        try:
            restart = settings.save(changes, self.path)
        except SettingError as e:
            QMessageBox.warning(self, "EVI", f"Not saved: {e}")
            return
        self.values = settings.current(self.path)
        names = ", ".join(settings.by_id(k).label for k in changes)
        QMessageBox.information(self, "EVI", f"Saved: {names}.\nRestart {' and '.join(restart)} "
                                             "to use the new settings.")


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    window = SettingsWindow()
    window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    window.exec()


if __name__ == "__main__":
    main()
