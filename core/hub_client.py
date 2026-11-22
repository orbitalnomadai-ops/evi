"""Sends action requests to the hub. Shared by every client."""
import httpx

from core.auth import get_or_create_token


def send_to_hub(client: httpx.Client, url: str, request: dict) -> dict:
    token = get_or_create_token()
    r = client.post(f"{url}/actions/request", json=request,
                    headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()