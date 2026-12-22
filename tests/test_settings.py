"""The settings store and window (2026-12-22): one line changed, checks, the PIN gate.
Every test works on a copy of evi.toml and a temporary PIN file."""
import shutil
import tomllib

import pytest

from core import pin, settings
from core.settings import SettingError


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "evi.toml"
    shutil.copy(settings.CONFIG, path)
    return path


def test_every_setting_exists_in_the_real_file():
    assert set(settings.current()) == {f"{s.table}.{s.key}" for s in settings.SETTINGS}


def test_one_line_changes_and_comments_stay(config):
    before = config.read_text(encoding="utf-8").splitlines()
    assert settings.save({"voice.language": "fr"}, config) == ["EVI"]
    after = config.read_text(encoding="utf-8").splitlines()
    changed = [(a, b) for a, b in zip(before, after) if a != b]
    assert len(before) == len(after) and len(changed) == 1
    assert changed[0][1].startswith('language = "fr"') and "# language pack" in changed[0][1]
    assert config.with_suffix(".toml.bak").exists()


def test_values_read_back_with_their_types(config):
    settings.save({"voice.tts_length_scale": "1.2", "prayer.remind_before_minutes": 10,
                   "prayer.enabled": False, "routines.morning.at": "06:45",
                   "tools.list_folder.allowed_roots": ["~/Documents"]}, config)
    data = tomllib.loads(config.read_text(encoding="utf-8"))
    assert data["voice"]["tts_length_scale"] == 1.2
    assert data["prayer"]["remind_before_minutes"] == 10 and data["prayer"]["enabled"] is False
    assert data["routines"]["morning"]["at"] == "06:45"
    assert data["tools"]["list_folder"]["allowed_roots"] == ["~/Documents"]


@pytest.mark.parametrize("change, why", [
    ({"voice.wake_threshold": 0.1}, "between"),
    ({"voice.stop_hotkey": ""}, "like ctrl"),
    ({"voice.hotkey": "ctrl+alt+enter"}, "like ctrl"),
    ({"voice.language": "de"}, "one of"),
    ({"routines.morning.at": "7am"}, "HH:MM"),
    ({"tools.list_folder.allowed_roots": ["C:/"]}, "whole drive"),
    ({"tools.list_folder.allowed_roots": ["C:/Windows"]}, "stay closed"),
    ({"tools.list_folder.allowed_roots": []}, "at least one"),
    ({"voice.blocked_words": ["x"]}, "not a setting"),
    ({"hub.port": 1}, "not a setting"),
])
def test_refused_and_nothing_written(config, change, why):
    before = config.read_text(encoding="utf-8")
    with pytest.raises(SettingError, match=why):
        settings.save(change, config)
    assert config.read_text(encoding="utf-8") == before


def test_security_settings_need_the_pin():
    assert settings.needs_pin({"voice.speaker_check": False})
    assert settings.needs_pin({"tools.list_folder.allowed_roots": ["~/Documents"]})
    assert not settings.needs_pin({"voice.language": "fr"})


def test_pin_gate_locks_after_three_wrong(tmp_path):
    from ui.settings import PinGate
    pin_file = tmp_path / "pin.json"
    pin.set_pin("4821", pin_file)
    gate = PinGate(pin_file)
    assert gate.try_pin("4821")
    assert not any(gate.try_pin("0000") for _ in range(3))
    assert gate.locked() and not gate.try_pin("4821")     # even the right PIN, for 5 minutes


def test_window_builds_and_saves(config, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from ui.settings import SettingsWindow
    QApplication.instance() or QApplication([])
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append(a[2]))
    window = SettingsWindow(config, tmp_path / "pin.json")
    assert window.changes() == {}
    window.read["voice.language"] = lambda: "tr"
    window.save()
    assert tomllib.loads(config.read_text(encoding="utf-8"))["voice"]["language"] == "tr"
    assert shown[-1].startswith("Saved: Starting language.")
