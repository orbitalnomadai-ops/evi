"""The actual tools. They run only after the permission gate allows an action."""
import subprocess
from pathlib import Path

import psutil

from core.config import load_config

MAX_ENTRIES = 200


class ToolError(Exception):
    """A tool refused or failed in an expected way. Safe to show to the user."""


def open_app(params: dict) -> dict:
    name = str(params.get("name", "")).strip().lower()
    allowed = load_config().get("tools", {}).get("open_app", {}).get("allowed", {})
    exe = allowed.get(name)
    if exe is None:
        raise ToolError(f"'{name}' is not in the allowed apps list")
    try:
        subprocess.Popen([exe])  # list form, no shell: nothing can be injected
    except OSError as e:
        raise ToolError(f"Could not start {name}: {e}") from e
    return {"opened": name}


def _allowed_roots() -> list[Path]:
    roots = load_config().get("tools", {}).get("list_folder", {}).get("allowed_roots", [])
    return [Path(r).expanduser().resolve() for r in roots]


def list_folder(params: dict) -> dict:
    raw = params.get("path")
    if not raw:
        raise ToolError("path is required")
    try:
        target = Path(str(raw)).expanduser().resolve()  # resolves '..' and shortcuts
    except (OSError, RuntimeError) as e:
        raise ToolError("Invalid path") from e
    if not any(target.is_relative_to(root) for root in _allowed_roots()):
        raise ToolError("That folder is outside the allowed locations")
    if not target.is_dir():
        raise ToolError("Not a folder")

    entries, truncated = [], False
    try:
        for i, child in enumerate(sorted(target.iterdir())):
            if i >= MAX_ENTRIES:
                truncated = True
                break
            try:
                size = child.stat().st_size if child.is_file() else None
            except OSError:
                size = None
            entries.append({"name": child.name, "is_dir": child.is_dir(), "size": size})
    except PermissionError as e:
        raise ToolError("Permission denied by Windows") from e
    return {"path": str(target), "entries": entries, "truncated": truncated}


def system_stats(params: dict) -> dict:
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage(Path.home().anchor or "/")
    battery = psutil.sensors_battery()
    return {
        "cpu_percent": psutil.cpu_percent(interval=0.3),
        "ram_percent": mem.percent,
        "ram_used_gb": round(mem.used / 1e9, 1),
        "ram_total_gb": round(mem.total / 1e9, 1),
        "disk_percent": disk.percent,
        "disk_free_gb": round(disk.free / 1e9, 1),
        "battery_percent": None if battery is None else round(battery.percent),
        "plugged_in": None if battery is None else battery.power_plugged,
    }


# The registry: an action name maps to its tool. Actions with no tool do nothing.
TOOLS = {
    "open_app": open_app,
    "list_folder": list_folder,
    "system_stats": system_stats,
}