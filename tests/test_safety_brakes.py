"""Emergency stop, confirmation and PIN on the hub (roadmap 8)."""
import pytest
from fastapi.testclient import TestClient

from core import actions, audit, control, pin
from core.auth import get_or_create_token
from core.main import app

client = TestClient(app)
HEADERS = {"Authorization": f"Bearer {get_or_create_token()}"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "AUDIT_DB", tmp_path / "audit.db")
    actions._pending.clear()


def request(action, **params):
    return client.post("/actions/request", json={"action": action, "params": params},
                       headers=HEADERS).json()


def confirm(pid, approve=True, pin_=None):
    return client.post(f"/actions/{pid}/confirm", json={"approve": approve, "pin": pin_},
                       headers=HEADERS)


def stop():
    return client.post("/control/stop", headers=HEADERS).json()


def resume(pin_=None):
    return client.post("/control/resume", json={"pin": pin_}, headers=HEADERS).json()


# ---- emergency stop -----------------------------------------------------------------------

def test_control_needs_the_token():
    assert client.post("/control/stop").status_code == 401
    assert client.post("/control/resume", json={}).status_code == 401


def test_stop_refuses_every_action_until_resumed():
    assert request("system_stats")["status"] == "allowed"
    assert stop()["status"] == "stopped"
    assert request("system_stats")["status"] == "stopped"
    assert request("open_app", name="notepad")["status"] == "stopped"
    assert resume()["status"] == "running"
    assert request("system_stats")["status"] == "allowed"


def test_stop_cancels_what_waits_for_a_yes():
    pid = request("write_file")["pending_id"]
    assert stop()["cancelled"] == 1
    assert confirm(pid).status_code == 404          # gone: a yes cannot run it any more


def test_a_waiting_action_cannot_run_while_stopped():
    pid = request("write_file")["pending_id"]
    control.stop("test")                            # stopped some other way
    assert confirm(pid).json()["status"] == "stopped"


def test_stop_survives_a_hub_restart():
    stop()
    assert control.STOP_FILE.exists()               # the next hub reads this file
    assert client.get("/control", headers=HEADERS).json()["stopped"] is True


def test_stop_and_resume_are_logged():
    stop()
    resume()
    assert [e["decision"] for e in audit.recent(2)] == ["resumed", "stopped"]


# ---- confirmation (MEDIUM) ------------------------------------------------------------------

def test_medium_action_waits_and_says_what_it_is():
    body = request("write_file", path="notes.txt")
    assert body["status"] == "needs_confirmation"
    assert body["action"] == "write_file" and body["params"] == {"path": "notes.txt"}


def test_no_runs_nothing():
    pid = request("write_file")["pending_id"]
    assert confirm(pid, approve=False).json()["status"] == "declined"
    assert confirm(pid).status_code == 404          # a later yes is too late


# ---- PIN (HIGH) ---------------------------------------------------------------------------

def test_high_risk_blocked_without_a_pin():
    assert request("delete_file")["status"] == "blocked"


def test_high_risk_asks_for_the_pin_once_set():
    pin.set_pin("4821")
    body = request("delete_file", path="x.txt")
    assert body["status"] == "needs_pin"
    assert confirm(body["pending_id"], pin_="4821").json()["status"] == "approved"


def test_a_yes_without_the_pin_does_nothing():
    pin.set_pin("4821")
    pid = request("delete_file")["pending_id"]
    assert confirm(pid).json()["status"] == "pin_wrong"
    assert confirm(pid, pin_="4821").status_code == 404     # that request is gone


def test_three_wrong_pins_stop_the_hub_and_wait():
    pin.set_pin("4821")
    for expected in ("pin_wrong", "pin_wrong", "pin_wait"):
        pid = request("delete_file")["pending_id"]
        assert confirm(pid, pin_="0000").json()["status"] == expected
    assert control.is_stopped()
    assert resume("4821")["status"] == "pin_wait"           # even the right PIN waits 5 minutes
    control.reset_attempts()                                # (time passes)
    assert resume("4821")["status"] == "running"


def test_critical_never_runs_even_with_a_pin():
    pin.set_pin("4821")
    assert request("change_account_password")["status"] == "blocked"


def test_resume_needs_the_pin_when_one_is_set():
    pin.set_pin("4821")
    stop()
    assert resume()["status"] == "needs_pin"
    assert resume("1111")["status"] == "pin_wrong"
    assert control.is_stopped()
    assert resume("4821")["status"] == "running"


# ---- the PIN file ---------------------------------------------------------------------------

def test_pin_is_never_stored_in_plain_text():
    pin.set_pin("4821")
    text = pin.PIN_FILE.read_text()
    assert "4821" not in text and "hash" in text


@pytest.mark.parametrize("bad", ["123", "123456789", "12a4", "", " 1234"])
def test_pin_format(bad):
    with pytest.raises(ValueError):
        pin.set_pin(bad)


def test_check_pin():
    assert not pin.check_pin("4821")                        # none set
    pin.set_pin("4821")
    assert pin.check_pin("4821") and not pin.check_pin("4822") and not pin.check_pin(None)
