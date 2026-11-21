from fastapi.testclient import TestClient

from core.auth import get_or_create_token
from core.main import app

client = TestClient(app)


def test_health_is_public():
    assert client.get("/health").status_code == 200


def test_status_requires_token():
    assert client.get("/status").status_code == 401


def test_status_rejects_wrong_token():
    r = client.get("/status", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401


def test_status_accepts_valid_token():
    token = get_or_create_token()
    r = client.get("/status", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["authenticated"] is True