"""Endpoints that request actions. All of them pass through the permission gate."""
import logging
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import audit
from core.auth import require_token
from core.policy import Decision, evaluate
from core.tools import TOOLS, ToolError

log = logging.getLogger("evi.actions")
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


def _execute(action: str, params: dict, risk: str) -> dict:
    """Run the tool for an action the gate has already approved, and log the outcome."""
    tool = TOOLS.get(action)
    if tool is None:
        return {"executed": False, "note": "No tool is connected for this action yet"}
    try:
        result = tool(params)
    except ToolError as e:
        audit.record("owner", action, params, risk, "failed", str(e))
        return {"executed": False, "error": str(e)}
    except Exception:
        log.exception("Unexpected tool failure: %s", action)
        audit.record("owner", action, params, risk, "failed", "Unexpected error")
        return {"executed": False, "error": "Unexpected error; see the hub log"}
    audit.record("owner", action, params, risk, "executed", "Completed")
    return {"executed": True, "result": result}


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
                 "allowed", result.reason)
    return {"status": "allowed", **_execute(req.action, req.params, result.risk_name)}


@router.post("/actions/{pending_id}/confirm")
def confirm_action(pending_id: str, body: Confirmation) -> dict:
    _purge_expired()
    item = _pending.pop(pending_id, None)
    if item is None:
        raise HTTPException(status_code=404, detail="Unknown or expired confirmation")
    if body.approve:
        audit.record("owner", item["action"], item["params"], item["risk"],
                     "confirmed", "Owner approved")
        return {"status": "approved",
                **_execute(item["action"], item["params"], item["risk"])}
    audit.record("owner", item["action"], item["params"], item["risk"],
                 "declined", "Owner declined; nothing was done")
    return {"status": "declined"}


@router.get("/audit")
def get_audit(limit: int = 20) -> list[dict]:
    return audit.recent(min(max(limit, 1), 200))