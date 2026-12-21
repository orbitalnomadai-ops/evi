"""Endpoints that request actions. All of them pass through the permission gate.

Emergency stop (roadmap 8): while the hub is stopped (core/control.py) every action is refused
and nothing waits for a yes. MEDIUM actions wait 60 s for the owner's yes; HIGH ones also need
the PIN once one is set (core/pin.py), otherwise they stay blocked.
"""
import logging
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import audit, control, pin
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
    pin: str | None = Field(default=None, max_length=16)


class Resume(BaseModel):
    pin: str | None = Field(default=None, max_length=16)


def _purge_expired() -> None:
    now = time.monotonic()
    for pid in [p for p, item in _pending.items() if item["expires"] < now]:
        item = _pending.pop(pid)
        audit.record("system", item["action"], item["params"], item["risk"],
                     "expired", "Confirmation timed out; nothing was done")


def _cancel_all(reason: str) -> int:
    """Drop every action waiting for a yes or a PIN. Returns how many."""
    count = 0
    for pid in list(_pending):
        item = _pending.pop(pid)
        audit.record("system", item["action"], item["params"], item["risk"], "cancelled", reason)
        count += 1
    return count


def _stopped_answer(action: str, params: dict) -> dict:
    audit.record("owner", action, params, "-", "stopped", "Emergency stop is on")
    return {"status": "stopped", "reason": "EVI is stopped; resume it first"}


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
    if control.is_stopped():
        return _stopped_answer(req.action, req.params)
    result = evaluate(req.action, pin_set=pin.has_pin())

    if result.decision == Decision.BLOCKED:
        audit.record("owner", req.action, req.params, result.risk_name,
                     "blocked", result.reason)
        return {"status": "blocked", "reason": result.reason}

    if result.decision in (Decision.CONFIRM, Decision.PIN):
        pid = uuid.uuid4().hex
        _pending[pid] = {
            "action": req.action, "params": req.params, "risk": result.risk_name,
            "expires": time.monotonic() + PENDING_TTL_SECONDS,
            "needs_pin": result.decision == Decision.PIN,
        }
        audit.record("owner", req.action, req.params, result.risk_name,
                     "pin_requested" if result.decision == Decision.PIN
                     else "confirmation_requested", result.reason)
        return {"status": result.decision.value, "pending_id": pid,
                "action": req.action, "params": req.params,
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
    if control.is_stopped():
        return _stopped_answer(item["action"], item["params"])
    if not body.approve:
        audit.record("owner", item["action"], item["params"], item["risk"],
                     "declined", "Owner declined; nothing was done")
        return {"status": "declined"}
    if item.get("needs_pin"):
        outcome = control.try_pin(body.pin)
        if outcome != "ok":
            audit.record("owner", item["action"], item["params"], item["risk"],
                         f"pin_{outcome}", "PIN not accepted; nothing was done")
            if outcome == "wait":
                _cancel_all("Too many wrong PINs")
            return {"status": f"pin_{outcome}"}
    audit.record("owner", item["action"], item["params"], item["risk"],
                 "confirmed", "Owner approved" + (" with PIN" if item.get("needs_pin") else ""))
    return {"status": "approved", **_execute(item["action"], item["params"], item["risk"])}


@router.get("/control")
def control_state() -> dict:
    return {"stopped": control.is_stopped(), "pin_set": pin.has_pin(),
            "waiting": len(_pending)}


@router.post("/control/stop")
def emergency_stop() -> dict:
    """Stop everything: no action runs, nothing waits for a yes, until resumed."""
    cancelled = _cancel_all("Emergency stop")
    control.stop("emergency stop")
    audit.record("owner", "emergency_stop", {}, "-", "stopped", f"{cancelled} waiting cancelled")
    return {"status": "stopped", "cancelled": cancelled}


@router.post("/control/resume")
def resume(body: Resume) -> dict:
    """Undo the stop. With a PIN set, only with the PIN."""
    if not control.is_stopped():
        return {"status": "running"}
    if pin.has_pin():
        if body.pin is None:
            return {"status": "needs_pin"}
        outcome = control.try_pin(body.pin)
        if outcome != "ok":
            audit.record("owner", "resume", {}, "-", f"pin_{outcome}", "Still stopped")
            return {"status": f"pin_{outcome}"}
    control.resume()
    audit.record("owner", "resume", {}, "-", "resumed", "Emergency stop lifted")
    return {"status": "running"}


@router.get("/audit")
def get_audit(limit: int = 20) -> list[dict]:
    return audit.recent(min(max(limit, 1), 200))
