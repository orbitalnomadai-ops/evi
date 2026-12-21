import pytest
from fastapi.testclient import TestClient

from core import actions, audit, tools
from core.auth import get_or_create_token
from core.main import app

client = TestClient(app)
HEADERS = {"Authorization": f"Bearer {get_or_create_token()}"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")
    actions._pending.clear()
    safe = tmp_path / "safe"
    safe.mkdir()
    (safe / "a.txt").write_text("hi")
    fake_config = {"tools": {
        "open_app": {"allowed": {"notepad": "notepad.exe"}},
        "list_folder": {"allowed_roots": [str(safe)]},
    }}
    monkeypatch.setattr(tools, "load_config", lambda: fake_config)
    return safe


def call(action, params):
    return client.post("/actions/request",
                       json={"action": action, "params": params}, headers=HEADERS).json()


def test_list_folder_inside_allowed_root(isolated):
    r = call("list_folder", {"path": str(isolated)})
    assert r["executed"] is True
    assert [e["name"] for e in r["result"]["entries"]] == ["a.txt"]


def test_list_folder_outside_allowed_root_refused(isolated):
    r = call("list_folder", {"path": str(isolated.parent)})
    assert r["executed"] is False and "outside" in r["error"]


def test_list_folder_dotdot_escape_refused(isolated):
    r = call("list_folder", {"path": str(isolated / ".." / "..")})
    assert r["executed"] is False


def test_open_app_not_in_allowlist_refused(monkeypatch):
    started = []
    monkeypatch.setattr(tools.subprocess, "Popen", lambda args: started.append(args))
    r = call("open_app", {"name": "powershell"})
    assert r["executed"] is False and started == []


def test_open_app_allowlisted_starts_program(monkeypatch):
    started = []
    monkeypatch.setattr(tools.subprocess, "Popen", lambda args: started.append(args))
    r = call("open_app", {"name": "Notepad"})
    assert r["executed"] is True and started == [["notepad.exe"]]


def test_system_stats_returns_numbers():
    r = call("system_stats", {})
    assert r["executed"] is True
    assert 0 <= r["result"]["ram_percent"] <= 100
    

def test_open_camera_store_app_without_a_shell(monkeypatch):
    from core.config import load_config
    real = load_config()                         # the real list in config/evi.toml
    monkeypatch.setattr(tools, "load_config", lambda: real)
    started = []
    monkeypatch.setattr(tools.subprocess, "Popen", lambda args: started.append(args))
    assert tools.open_app({"name": "camera"}) == {"opened": "camera"}
    assert started == [["explorer.exe",
                        "shell:AppsFolder\\Microsoft.WindowsCamera_8wekyb3d8bbwe!App"]]


def test_camera_window_is_recognised():
    from core.config import load_config
    from core.desktop import Window, app_matches
    match = app_matches(load_config()["tools"])["camera"]
    assert match.matches(Window(1, "Camera", "ApplicationFrameHost.exe", "ApplicationFrameWindow"))
    assert not match.matches(Window(2, "Calculator", "ApplicationFrameHost.exe",
                                    "ApplicationFrameWindow"))
