"""Endpoints that request actions. All of them pass through the permission gate."""
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import audit
from core.auth import require_token
from core.policy import Decision, evaluate

router = APIRouter(dependencies=[Depends(require_token)])

PENDING_TTL_SECONDS = 60
_pending: dict[str, dict] = {}  # confirmations waiting for the owner


class ActionRequest(BaseModel):
    action: str = Field(min_length=1, max_length=64)
    params: dict = Field(default_factory=dict)


class Confirmation(BaseModel):
    approve: bool


def _purge_expired() -> None:
    now = time.monotonic()
    for pid in [p for p, item in _pending.items() if item["expires"] < now]:
        item = _pending.pop(pid)
        audit.record("system", item["action"], item["params"], item["risk"],
                     "expired", "Confirmation timed out; nothing was done")


@router.post("/actions/request")
def request_action(req: ActionRequest) -> dict:
    _purge_expired()
    result = evaluate(req.action)

    if result.decision == Decision.BLOCKED:
        audit.record("owner", req.action, req.params, result.risk_name,
                     "blocked", result.reason)
        return {"status": "blocked", "reason": result.reason}

    if result.decision == Decision.CONFIRM:
        pid = uuid.uuid4().hex
        _pending[pid] = {
            "action": req.action, "params": req.params, "risk": result.risk_name,
            "expires": time.monotonic() + PENDING_TTL_SECONDS,
        }
        audit.record("owner", req.action, req.params, result.risk_name,
                     "confirmation_requested", result.reason)
        return {"status": "needs_confirmation", "pending_id": pid,
                "expires_in_seconds": PENDING_TTL_SECONDS}

    audit.record("owner", req.action, req.params, result.risk_name,
                 "allowed", "Approved; no executor connected yet")
    return {"status": "allowed", "executed": False}


@router.post("/actions/{pending_id}/confirm")
def confirm_action(pending_id: str, body: Confirmation) -> dict:
    _purge_expired()
    item = _pending.pop(pending_id, None)
    if item is None:
        raise HTTPException(status_code=404, detail="Unknown or expired confirmation")
    if body.approve:
        audit.record("owner", item["action"], item["params"], item["risk"],
                     "confirmed", "Owner approved; no executor connected yet")
        return {"status": "approved", "executed": False}
    audit.record("owner", item["action"], item["params"], item["risk"],
                 "declined", "Owner declined; nothing was done")
    return {"status": "declined"}


@router.get("/audit")
def get_audit(limit: int = 20) -> list[dict]:
    return audit.recent(min(max(limit, 1), 200))