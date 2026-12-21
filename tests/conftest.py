"""Shared test setup."""
import pytest


@pytest.fixture(autouse=True)
def empty_scripture_library(tmp_path, monkeypatch):
    """Tests never read the owner's downloaded texts in data/religion/: each starts empty."""
    import core.scripture
    folder = tmp_path / "religion"
    folder.mkdir()
    monkeypatch.setattr(core.scripture, "LIBRARY_DIR", folder)
    return folder


@pytest.fixture(autouse=True)
def no_real_pin_or_stop(tmp_path, monkeypatch):
    """Tests never see the owner's real PIN or emergency stop (data/pin.json, data/hub_stopped.json)."""
    import core.control
    import core.pin
    monkeypatch.setattr(core.pin, "PIN_FILE", tmp_path / "pin.json")
    monkeypatch.setattr(core.control, "STOP_FILE", tmp_path / "hub_stopped.json")
    core.control.reset_attempts()
