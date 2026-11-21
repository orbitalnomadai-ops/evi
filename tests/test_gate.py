import sqlite3

import pytest
from fastapi.testclient import TestClient

from core import actions, audit
from core.auth import get_or_create_token
from core.main import app

client = TestClient(app)
HEADERS = {"Authorization": f"Bearer {get_or_create_token()}"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Each test gets its own empty audit database and no pending items."""
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")
    actions._pending.clear()


def request(action):
    return client.post("/actions/request", json={"action": action}, headers=HEADERS)


def test_actions_require_token():
    r = client.post("/actions/request", json={"action": "open_app"})
    assert r.status_code == 401


def test_low_risk_allowed_and_logged():
    assert request("system_stats").json()["status"] == "allowed"
    assert [e["decision"] for e in audit.recent(2)] == ["executed", "allowed"]


def test_medium_risk_needs_confirmation_then_approved():
    body = request("write_file").json()
    assert body["status"] == "needs_confirmation"
    r = client.post(f"/actions/{body['pending_id']}/confirm",
                    json={"approve": True}, headers=HEADERS)
    assert r.json()["status"] == "approved"
    assert [e["decision"] for e in audit.recent(2)] == ["confirmed", "confirmation_requested"]


def test_declined_confirmation_is_final():
    pid = request("write_file").json()["pending_id"]
    r = client.post(f"/actions/{pid}/confirm", json={"approve": False}, headers=HEADERS)
    assert r.json()["status"] == "declined"
    again = client.post(f"/actions/{pid}/confirm", json={"approve": True}, headers=HEADERS)
    assert again.status_code == 404  # cannot be revived after declining


@pytest.mark.parametrize("action", ["delete_file", "change_account_password", "format_disk"])
def test_high_critical_and_unknown_are_blocked(action):
    assert request(action).json()["status"] == "blocked"
    assert audit.recent(1)[0]["decision"] == "blocked"


def test_audit_log_is_append_only():
    audit.record("owner", "open_app", {}, "LOW", "allowed", "test")
    with sqlite3.connect(audit.AUDIT_DB) as con:
        with pytest.raises(sqlite3.DatabaseError):
            con.execute("DELETE FROM audit_log")
        with pytest.raises(sqlite3.DatabaseError):
            con.execute("UPDATE audit_log SET decision = 'x'")