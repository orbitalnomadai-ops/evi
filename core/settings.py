"""EVI's settings: what the settings window may change in config/evi.toml (2026-12-22).

Only the settings listed in SETTINGS can be changed, each with its own check (a range, a list
of choices, a time). A change edits just that one line of evi.toml, so comments and the order
stay; the whole file is read back before it is saved, and the old file is kept as evi.toml.bak.

Security settings (`security=True`: the voice check, the stop hotkey, the folders EVI may see)
are changed only with the owner's current PIN once a PIN exists (the window asks). Blocked words
and the safety rules themselves are not settings on purpose: they live in the language packs and
in the code, and change only through a reviewed edit.
"""
from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from core.config import ROOT

CONFIG = ROOT / "config" / "evi.toml"
HOTKEY = re.compile(r"^(ctrl|alt|shift|win)(\+(ctrl|alt|shift|win))*\+[a-z0-9]$")
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
NEVER_ROOTS = ("windows", "program files", "program files (x86)", "programdata", "appdata")


class SettingError(Exception):
    """A value that is not allowed; the message is shown in the window."""


@dataclass(frozen=True)
class Setting:
    table: str                  # "voice", "tools.list_folder", "routines.morning"
    key: str
    label: str
    kind: str                   # bool, int, float, choice, text, hotkey, time, days, folders
    section: str
    help: str = ""
    low: float | None = None
    high: float | None = None
    choices: tuple = ()
    security: bool = False      # needs the current PIN once a PIN is set
    restart: str = "EVI"        # what must restart to use it: "EVI", "the hub", "EVI and the hub"
    blank_ok: bool = False


def _methods() -> tuple:
    try:
        from core.prayer import METHODS
        return ("",) + tuple(METHODS)
    except Exception:
        return ("",)


SETTINGS: list[Setting] = [
    # Security
    Setting("voice", "speaker_check", "Voice check for \"yes\" and \"Evi, resume\"", "bool",
            "Security", "Only your voice can confirm actions or lift an emergency stop.",
            security=True),
    Setting("voice", "speaker_threshold", "Voice check strictness", "float", "Security",
            "Higher is stricter. Measured: your lowest 0.58, a guest's highest 0.48.",
            0.45, 0.75, security=True),
    Setting("voice", "stop_hotkey", "Emergency stop key", "hotkey", "Security",
            "Stops every action from any window, e.g. ctrl+alt+s.", security=True),
    Setting("tools.list_folder", "allowed_roots", "Folders EVI may see", "folders", "Security",
            "One folder per line. EVI finds, opens and reads files only inside these.",
            security=True, restart="the hub"),
    # Voice
    Setting("voice", "language", "Starting language", "choice", "Voice",
            "The language EVI starts in (you can still say \"speak French\").",
            choices=("en", "fr", "tr")),
    Setting("voice", "tts_length_scale", "Speaking pace", "float", "Voice",
            "1.0 is normal; 1.15 is 15% slower and calmer.", 0.8, 1.5),
    Setting("voice", "wake_threshold", "Wake word sensitivity", "float", "Voice",
            "Lower wakes more easily (and on more room sounds). Measured best: 0.7.", 0.4, 0.9),
    Setting("voice", "end_silence_seconds", "Pause that ends a command (seconds)", "float",
            "Voice", "How long EVI waits after you stop speaking.", 1.0, 4.0),
    Setting("voice", "hotkey", "Listen key", "hotkey", "Voice",
            "Starts listening without the wake word, e.g. ctrl+alt+e. Empty = off.",
            blank_ok=True),
    Setting("llm", "conversation_seconds", "Follow-up listening (seconds)", "float", "Voice",
            "How long EVI listens for a follow-up without the wake word.", 3.0, 20.0),
    # Online
    Setting("llm", "mode", "Brain", "choice", "Online",
            "local: never online. auto: Claude when online, else local. online: Claude only.",
            choices=("local", "auto", "online")),
    Setting("llm", "monthly_cap_usd", "Monthly limit for Claude (US dollars)", "float", "Online",
            "EVI stops using Claude for the month at this amount.", 0.0, 50.0),
    # Prayer
    Setting("prayer", "enabled", "Prayer-time reminders", "bool", "Prayer"),
    Setting("prayer", "method", "Calculation method", "choice", "Prayer",
            "Empty = chosen by country (Turkey: Diyanet).", choices=_methods(), blank_ok=True),
    Setting("prayer", "remind_before_minutes", "Also remind before (minutes)", "int", "Prayer",
            "0 = only at the time.", 0, 60),
    Setting("prayer", "location", "Location", "choice", "Prayer",
            "auto: Windows' location. named: only cities you name.", choices=("auto", "named")),
    # Reminders and routines
    Setting("reminders", "snooze_minutes", "Snooze (minutes)", "int", "Reminders", "", 1, 60),
    Setting("routines.morning", "at", "Morning routine time", "time", "Reminders",
            "HH:MM, e.g. 07:00. Empty = only when you say it.", blank_ok=True),
    Setting("routines.morning", "days", "Morning routine days", "choice", "Reminders",
            "daily, weekdays, or one day of the week.",
            choices=("daily", "weekdays", "monday", "tuesday", "wednesday", "thursday", "friday",
                     "saturday", "sunday")),
]


def by_id(setting_id: str) -> Setting:
    for s in SETTINGS:
        if f"{s.table}.{s.key}" == setting_id:
            return s
    raise SettingError(f"{setting_id} is not a setting the window may change")


def current(path: Path = CONFIG) -> dict[str, object]:
    """{'voice.language': 'en', ...} for every setting present in the file."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = {}
    for s in SETTINGS:
        node = data
        for part in s.table.split("."):
            node = node.get(part, {}) if isinstance(node, dict) else {}
        if isinstance(node, dict) and s.key in node:
            out[f"{s.table}.{s.key}"] = node[s.key]
    return out


def _folder_ok(raw: str) -> str:
    path = Path(raw).expanduser()
    try:
        resolved = path.resolve()
    except OSError as e:
        raise SettingError(f"{raw}: not a folder") from e
    if not resolved.is_dir():
        raise SettingError(f"{raw}: no such folder")
    if resolved.parent == resolved:
        raise SettingError(f"{raw}: a whole drive is too much; choose a folder")
    if any(p.lower() in NEVER_ROOTS for p in resolved.parts):
        raise SettingError(f"{raw}: Windows, program and AppData folders stay closed")
    return raw.replace("\\", "/")


def check(s: Setting, value):
    """The value in its TOML type, or SettingError."""
    if isinstance(value, str):
        value = value.strip()
    if s.blank_ok and value in ("", None):
        return ""
    if s.kind == "bool":
        if isinstance(value, bool):
            return value
        raise SettingError(f"{s.label}: on or off")
    if s.kind in ("int", "float"):
        try:
            number = int(value) if s.kind == "int" else round(float(value), 3)
        except (TypeError, ValueError) as e:
            raise SettingError(f"{s.label}: a number") from e
        if not s.low <= number <= s.high:
            raise SettingError(f"{s.label}: between {s.low:g} and {s.high:g}")
        return number
    if s.kind == "choice":
        if value not in s.choices:
            raise SettingError(f"{s.label}: one of {', '.join(c or '(empty)' for c in s.choices)}")
        return value
    if s.kind == "hotkey":
        value = str(value).lower().replace(" ", "")
        if not HOTKEY.match(value):
            raise SettingError(f"{s.label}: like ctrl+alt+s (ctrl, alt, shift or win, then one key)")
        return value
    if s.kind == "time":
        if not TIME.match(str(value)):
            raise SettingError(f"{s.label}: HH:MM, e.g. 07:00")
        return value
    if s.kind == "folders":
        items = value if isinstance(value, list) else str(value).splitlines()
        items = [i.strip() for i in items if i.strip()]
        if not items:
            raise SettingError(f"{s.label}: at least one folder")
        return [_folder_ok(i) for i in items]
    raise SettingError(f"{s.label}: unknown kind {s.kind}")


def toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(json.dumps(v, ensure_ascii=False) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def _split_comment(rest: str) -> tuple[str, str]:
    """'"en"   # language pack' -> ('"en"', '   # language pack'); a # inside quotes is kept."""
    quote = None
    for i, c in enumerate(rest):
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "#":
            j = i
            while j > 0 and rest[j - 1] == " ":
                j -= 1
            return rest[:j], rest[j:]
    return rest.rstrip(), ""


def edit_text(text: str, table: str, key: str, value) -> str:
    """The file with one key changed (or added at the end of its table)."""
    lines = text.splitlines(keepends=True)
    header = re.compile(r"^\s*\[\s*" + re.escape(table) + r"\s*\]\s*(#.*)?$")
    start = next((i for i, l in enumerate(lines) if header.match(l.rstrip("\r\n"))), None)
    if start is None:
        raise SettingError(f"[{table}] is missing from evi.toml")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^\s*\[", lines[i])),
               len(lines))
    line_re = re.compile(r"^(\s*" + re.escape(key) + r"\s*=\s*)(.*?)(\r?\n)?$")
    for i in range(start + 1, end):
        m = line_re.match(lines[i])
        if m:
            old, comment = _split_comment(m.group(2))
            last = i
            if old.lstrip().startswith("[") and not old.rstrip().endswith("]"):
                # a list over several lines: it becomes one line, the closing line's comment kept
                last = next((j for j in range(i + 1, end)
                             if _split_comment(lines[j].rstrip("\r\n"))[0].rstrip().endswith("]")),
                            None)
                if last is None:
                    raise SettingError(f"{key} could not be read in evi.toml")
                comment = _split_comment(lines[last].rstrip("\r\n"))[1]
            lines[i:last + 1] = [m.group(1) + toml_value(value) + comment + "\n"]
            return "".join(lines)
    last = max((i for i in range(start + 1, end) if re.match(r"^\s*[\w\"]", lines[i])),
               default=start)
    lines.insert(last + 1, f"{key} = {toml_value(value)}\n")
    return "".join(lines)


def save(changes: dict[str, object], path: Path = CONFIG) -> list[str]:
    """Check and write the changes ({'voice.language': 'fr'}); returns what must restart.
    Nothing is written unless every change is allowed and the new file reads back right."""
    text = path.read_text(encoding="utf-8")
    checked = {}
    for setting_id, value in changes.items():
        s = by_id(setting_id)
        checked[setting_id] = (s, check(s, value))
    for setting_id, (s, value) in checked.items():
        text = edit_text(text, s.table, s.key, value)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise SettingError(f"the new evi.toml would not read: {e}") from e
    for setting_id, (s, value) in checked.items():
        node = data
        for part in s.table.split("."):
            node = node[part]
        if node.get(s.key) != value:
            raise SettingError(f"{setting_id} did not save as expected; nothing changed")
    backup = path.with_suffix(".toml.bak")
    backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    tmp = path.with_suffix(".toml.new")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return sorted({s.restart for s, _ in checked.values()})


def needs_pin(changes: dict[str, object]) -> bool:
    return any(by_id(k).security for k in changes)
