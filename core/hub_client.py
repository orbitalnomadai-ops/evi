"""Sends action requests to the hub. Shared by every client."""
import httpx

from core.auth import get_or_create_token


def _headers() -> dict:
    return {"Authorization": f"Bearer {get_or_create_token()}"}


def send_to_hub(client: httpx.Client, url: str, request: dict) -> dict:
    r = client.post(f"{url}/actions/request", json=request, headers=_headers())
    r.raise_for_status()
    return r.json()


class Hub:
    """The hub's safety controls: answer a waiting action, emergency stop, resume."""

    def __init__(self, client: httpx.Client, url: str):
        self.client, self.url = client, url

    def _post(self, path: str, body: dict | None = None) -> dict:
        r = self.client.post(f"{self.url}{path}", json=body or {}, headers=_headers())
        if r.status_code == 404:                  # the waiting action expired or was cancelled
            return {"status": "expired"}
        r.raise_for_status()
        return r.json()

    def request(self, request: dict) -> dict:
        return send_to_hub(self.client, self.url, request)

    def confirm(self, pending_id: str, approve: bool, pin: str | None = None) -> dict:
        return self._post(f"/actions/{pending_id}/confirm", {"approve": approve, "pin": pin})

    def stop(self) -> dict:
        return self._post("/control/stop")

    def resume(self, pin: str | None = None) -> dict:
        return self._post("/control/resume", {"pin": pin})

    def state(self) -> dict:
        r = self.client.get(f"{self.url}/control", headers=_headers())
        r.raise_for_status()
        return r.json()
