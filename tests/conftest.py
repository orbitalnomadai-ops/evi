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
