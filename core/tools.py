"""The actual tools. They run only after the permission gate allows an action."""
import time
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
    command = [str(x) for x in exe] if isinstance(exe, list) else [exe]
    try:
        subprocess.Popen(command)  # list form, no shell: nothing can be injected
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


# ---- app control (core/desktop.py) -----------------------------------------------------------

def _app_windows(params: dict):
    """(name, desktop, the allowed app's open windows). Refuses apps not on the list."""
    from core.desktop import app_matches, find_windows, get_desktop
    name = str(params.get("name", "")).strip().lower()
    matches = app_matches(load_config().get("tools", {}))
    if name not in matches:
        raise ToolError(f"'{name}' is not in the allowed apps list")
    desktop = get_desktop()
    found = find_windows(desktop.windows(), matches[name])
    if not found:
        raise ToolError(f"{name} is not open")
    return name, desktop, found


def switch_to_app(params: dict) -> dict:
    name, desktop, found = _app_windows(params)
    if not desktop.focus(found[0]):
        raise ToolError(f"Windows did not let EVI bring {name} to the front")
    return {"switched": name}


def window_size(params: dict) -> dict:
    how = str(params.get("how", ""))
    if how not in ("minimize", "maximize", "restore"):
        raise ToolError("how must be minimize, maximize or restore")
    name, desktop, found = _app_windows(params)
    desktop.show(found[0], how)
    return {"sized": name, "how": how}


def close_app(params: dict) -> dict:
    """Asks every window of the app to close, like its x button (unsaved work: the app asks)."""
    name, desktop, found = _app_windows(params)
    for window in found:
        desktop.close(window)
    return {"closed": name, "windows": len(found)}


def media(params: dict) -> dict:
    from core.desktop import get_desktop
    key = str(params.get("key", ""))
    if key not in ("play_pause", "next", "previous"):
        raise ToolError("key must be play_pause, next or previous")
    get_desktop().press(key)
    return {"media": key}


def volume(params: dict) -> dict:
    from core.desktop import VOLUME_STEPS, get_desktop
    change = str(params.get("change", ""))
    if change == "set":          # routines: "volume 30". Down to 0 (50 presses of 2%), then up.
        try:
            level = int(params.get("level"))
        except (TypeError, ValueError):
            raise ToolError("level must be a whole number from 0 to 100") from None
        if not 0 <= level <= 100:
            raise ToolError("level must be a whole number from 0 to 100")
        desktop = get_desktop()
        desktop.press("volume_down", 50)
        desktop.press("volume_up", round(level / 2))
        return {"volume": "set", "level": level}
    if change not in ("up", "down", "mute"):
        raise ToolError("change must be up, down, mute or set")
    get_desktop().press("mute" if change == "mute" else f"volume_{change}",
                        1 if change == "mute" else VOLUME_STEPS)
    return {"volume": change}


def type_text(params: dict) -> dict:
    """Types into the window in front, only if it belongs to a type_into app. Never Enter."""
    from core.desktop import app_matches, clean_typed, get_desktop
    text = clean_typed(params.get("text", ""))
    if not text:
        raise ToolError("Nothing to type")
    tools_cfg = load_config().get("tools", {})
    targets = tools_cfg.get("desktop", {}).get("type_into", [])
    matches = app_matches(tools_cfg)
    desktop = get_desktop()
    front = desktop.foreground()
    app = next((n for n in targets if n in matches and front and matches[n].matches(front)), None)
    if app is None:
        raise ToolError("I only type into " + (", ".join(targets) or "no app yet")
                        + "; bring it to the front first")
    desktop.type_text(text)
    return {"typed": len(text), "into": app}


def press_button(params: dict) -> dict:
    """Press buttons inside an allowed app ("seven", "7 plus 3 equals", "File"). In the named app,
    or in the window in front. Nothing is pressed if any button is unknown or refused."""
    from core.desktop import app_matches, find_windows, get_desktop, plan_presses, refused
    from core.language import available_languages, load_language
    spoken = str(params.get("button", "")).strip()
    if not spoken:
        raise ToolError("Which button?")
    tools_cfg = load_config().get("tools", {})
    dcfg = tools_cfg.get("desktop", {})
    allowed = [a for a in dcfg.get("press_in", []) if a in app_matches(tools_cfg)]
    matches = app_matches(tools_cfg)
    desktop = get_desktop()
    name = str(params.get("name", "") or "").strip().lower()
    if name:
        if name not in allowed:
            raise ToolError(f"I only press buttons in {', '.join(allowed) or 'no app yet'}")
        found = find_windows(desktop.windows(), matches[name])
        if not found:
            raise ToolError(f"{name} is not open")
        window = found[0]
    else:
        front = desktop.foreground()
        name = next((a for a in allowed if front and matches[a].matches(front)), "")
        if not name:
            raise ToolError(f"I only press buttons in {', '.join(allowed) or 'no app yet'}; "
                            "name the app or bring it to the front")
        window = front
    if desktop.is_minimized(window):           # a minimised Store app shows no buttons
        desktop.show(window, "restore")
        time.sleep(0.6)
    packs = [load_language(code) for code in available_languages()]
    with desktop.ui_session():
        plan = plan_presses(spoken, desktop.controls(window), dcfg.get("aliases", {}))
        if not plan:
            raise ToolError(f"I could not find '{spoken}' in {name}")
        for control in plan:                    # check every one before pressing any
            bad = refused(control.name, dcfg.get("never_press", []), packs)
            if bad:
                raise ToolError(f"I never press '{control.name}' (because of '{bad}')")
        for control in plan:
            desktop.activate(control)
            time.sleep(0.05)
    return {"pressed": [c.name for c in plan], "in": name}


# The registry: an action name maps to its tool. Actions with no tool do nothing.
TOOLS = {
    "open_app": open_app,
    "list_folder": list_folder,
    "system_stats": system_stats,
    "switch_to_app": switch_to_app,
    "window_size": window_size,
    "close_app": close_app,
    "media": media,
    "volume": volume,
    "type_text": type_text,
    "press_button": press_button,
}