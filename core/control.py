"""The hub's emergency stop and PIN attempts (roadmap 8, owner approved 2026-12-21).

Stopped: the hub refuses every action and cancels those waiting for a yes, until resumed.
The stop is written to data/hub_stopped.json, so a crash or restart does not quietly undo it.
Resuming needs the PIN when one is set. Three wrong PINs in a row stop the hub and refuse
further PINs for five minutes.
"""
import json
import time
from pathlib import Path

from core.config import DATA_DIR
from core.pin import check_pin, has_pin

STOP_FILE = DATA_DIR / "hub_stopped.json"
MAX_WRONG = 3
WAIT_SECONDS = 300.0

_wrong = {"count": 0, "until": 0.0}      # wrong PINs in a row; no PIN accepted before "until"


def _path(path: Path | None) -> Path:
    return path or STOP_FILE


def is_stopped(path: Path | None = None) -> bool:
    return _path(path).exists()


def stop(reason: str, path: Path | None = None) -> None:
    p = _path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"since": time.strftime("%Y-%m-%d %H:%M:%S"), "reason": reason}),
                 encoding="utf-8")


def resume(path: Path | None = None) -> None:
    _path(path).unlink(missing_ok=True)


def try_pin(pin: str | None, clock=time.monotonic) -> str:
    """'ok', 'wrong', 'wait' (too many wrong PINs, try later) or 'no_pin' (none is set).
    The third wrong PIN in a row stops the hub and returns 'wait'."""
    if not has_pin():
        return "no_pin"
    if clock() < _wrong["until"]:
        return "wait"
    if check_pin(pin or ""):
        _wrong["count"] = 0
        return "ok"
    _wrong["count"] += 1
    if _wrong["count"] >= MAX_WRONG:
        _wrong["count"] = 0
        _wrong["until"] = clock() + WAIT_SECONDS
        stop("three wrong PINs")
        return "wait"
    return "wrong"


def reset_attempts() -> None:
    _wrong.update(count=0, until=0.0)
