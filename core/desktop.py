"""Controlling apps on the Windows desktop (roadmap 19, step 2 of app control; owner approved 2026-12-21).

Everything here uses Windows' own functions through ctypes: nothing is installed, nothing goes
online. Only apps in [tools.open_app.allowed] can be switched to, minimised, maximised or closed,
and EVI types only into apps listed in [tools.desktop] type_into, and only while one of them is
the window in front. Typing never presses Enter or shortcuts, so it cannot run a command.

Buttons inside apps (2026-12-21): Windows' accessibility interface (UI Automation, through the
`uiautomation` package, chosen over pywinauto on measurement: `python -m core.uia_compare`). Only in
[tools.desktop] press_in apps; a button whose name holds a never_press word or any blocked word is
never pressed; buttons are pressed through their own accessibility action, the mouse never moves.

Tools (core/tools.py) call `get_desktop()`; tests replace it with a fake, so they never touch
your real windows, keys or volume.
"""
import contextlib
import ctypes
import difflib
import os
import time
from dataclasses import dataclass, field

from core.language import fold, words

# Windows that are part of Windows itself, never an app window: the desktop, the taskbar, and
# the inner part of a Store app (its outer frame is the window to act on).
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow"}

VK = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1,
      "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}
VOLUME_STEPS = 5                 # one key press is 2% on Windows: "volume up" = 10%
MAX_TYPED = 500                  # characters per typing request
SW_MINIMIZE, SW_MAXIMIZE, SW_RESTORE = 6, 3, 9
WM_CLOSE = 0x0010
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
VK_MENU = 0x12


@dataclass(frozen=True)
class Window:
    handle: int
    title: str
    process: str          # e.g. "notepad.exe"
    cls: str              # Windows' window class, e.g. "CabinetWClass" for File Explorer


@dataclass(frozen=True)
class AppMatch:
    """How EVI recognises an allowed app's windows: its program, and optionally the title or
    window class (Calculator lives in a shared frame program; File Explorer shares its program
    with the desktop)."""
    process: str
    title: str = ""
    cls: str = ""

    def matches(self, w: Window) -> bool:
        return (w.process.lower() == self.process.lower()
                and (not self.title or w.title == self.title)
                and (not self.cls or w.cls == self.cls)
                and w.cls not in SHELL_CLASSES)


def app_matches(tools_cfg: dict) -> dict[str, AppMatch]:
    """{app name: AppMatch} for every allowed app. [tools.desktop.windows] overrides the default,
    which is the program started by [tools.open_app.allowed] (notepad = "notepad.exe")."""
    allowed = tools_cfg.get("open_app", {}).get("allowed", {})
    special = tools_cfg.get("desktop", {}).get("windows", {})
    out = {}
    for name, exe in allowed.items():
        spec = special.get(name, {})
        program = exe[0] if isinstance(exe, list) else exe
        out[name] = AppMatch(spec.get("process", os.path.basename(program)),
                             spec.get("title", ""), spec.get("class", ""))
    return out


@dataclass(frozen=True)
class Control:
    """A button, menu item or tab inside an app's window."""
    kind: str             # "Button", "MenuItem", "TabItem", ...
    name: str             # what Windows calls it: "Seven", "File", "Close Calculator"
    ref: object = field(default=None, compare=False, repr=False)


# Pressable kinds, in the order preferred when two have the same name (Notepad: menu "File").
PRESSABLE = ("Button", "MenuItem", "TabItem", "SplitButton", "Hyperlink", "CheckBox",
             "RadioButton", "ListItem")
MAX_PRESSES = 12
MAX_CONTROLS = 600
DIGITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def _key(text: str) -> str:
    return " ".join(words(text))


def plan_presses(spoken: str, controls: list[Control], aliases: dict | None = None) -> list[Control] | None:
    """Which controls, in order, for what was said. "seven" -> [Seven]; "7 plus 3 equals" ->
    [Seven, Plus, Three, Equals]. The whole phrase first, then word by word (longest match
    first, digits as their English names, aliases such as "times" -> "Multiply by"), then one
    close match for the whole phrase. None if any part matches nothing."""
    aliases = {_key(k): _key(v) for k, v in (aliases or {}).items()}
    by_name: dict[str, Control] = {}
    for kind in PRESSABLE:                         # preferred kinds win a shared name
        for c in controls:
            if c.kind == kind and _key(c.name):
                by_name.setdefault(_key(c.name), c)

    def lookup(phrase: str) -> Control | None:
        return by_name.get(phrase) or by_name.get(aliases.get(phrase, ""))

    said = words(spoken)
    if not said:
        return None
    whole = lookup(" ".join(said))
    if whole:
        return [whole]
    tokens = []
    for w in said:                                  # "73" -> seven three
        tokens += [DIGITS[int(d)] for d in w] if w.isdigit() else [w]
    plan, i = [], 0
    while i < len(tokens):
        for j in range(min(len(tokens), i + 4), i, -1):
            found = lookup(" ".join(tokens[i:j]))
            if found:
                plan.append(found)
                i = j
                break
        else:
            plan = None
            break
    if plan:
        return plan[:MAX_PRESSES] if len(plan) <= MAX_PRESSES else None
    close = difflib.get_close_matches(" ".join(said), list(by_name), n=1, cutoff=0.8)
    return [by_name[close[0]]] if close else None


def refused(name: str, never: list[str], packs=()) -> str | None:
    """The word that makes a button unpressable ("close" in "Close Calculator"), or None."""
    for w in words(name):
        if w in {fold(n) for n in never}:
            return w
        for pack in packs:
            if pack.is_blocked(w) or pack.near_blocked(w):
                return w
    return None


def find_windows(windows: list[Window], match: AppMatch) -> list[Window]:
    return [w for w in windows if match.matches(w)]


def clean_typed(text: str) -> str:
    """What may be typed: no line breaks (no Enter), no control characters, at most 500."""
    text = " ".join(str(text).split())
    text = "".join(ch for ch in text if ch.isprintable())
    return text[:MAX_TYPED]


class WindowsDesktop:
    """The real desktop, through user32.dll."""

    def __init__(self):
        from ctypes import wintypes
        self.w = wintypes
        self.user32 = ctypes.windll.user32

    def windows(self) -> list[Window]:
        import psutil
        u, w = self.user32, self.w
        found: list[Window] = []

        @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def each(handle, _):
            # visible, titled, and not owned by another window (dialogs belong to their app)
            if u.IsWindowVisible(handle) and u.GetWindowTextLengthW(handle) \
                    and not u.GetWindow(handle, 4):
                title = ctypes.create_unicode_buffer(512)
                u.GetWindowTextW(handle, title, 512)
                cls = ctypes.create_unicode_buffer(256)
                u.GetClassNameW(handle, cls, 256)
                pid = w.DWORD()
                u.GetWindowThreadProcessId(handle, ctypes.byref(pid))
                try:
                    process = psutil.Process(pid.value).name()
                except (psutil.Error, ValueError):
                    process = ""
                found.append(Window(int(handle), title.value, process, cls.value))
            return True

        u.EnumWindows(each, 0)
        return found

    def foreground(self) -> Window | None:
        handle = self.user32.GetForegroundWindow()
        return next((w for w in self.windows() if w.handle == handle), None)

    def focus(self, window: Window) -> bool:
        """Bring a window to the front. Windows only lets the active program do this, so EVI
        taps Alt first (the usual way around it). True if it worked."""
        u = self.user32
        if u.IsIconic(window.handle):
            u.ShowWindow(window.handle, SW_RESTORE)
        u.keybd_event(VK_MENU, 0, 0, 0)
        u.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        u.SetForegroundWindow(window.handle)
        time.sleep(0.15)
        return u.GetForegroundWindow() == window.handle

    def show(self, window: Window, how: str) -> None:
        self.user32.ShowWindow(window.handle, {"minimize": SW_MINIMIZE, "maximize": SW_MAXIMIZE,
                                               "restore": SW_RESTORE}[how])

    def close(self, window: Window) -> None:
        """Asks the window to close, as its x button does: the app may ask to save first."""
        self.user32.PostMessageW(window.handle, WM_CLOSE, 0, 0)

    def is_minimized(self, window: Window) -> bool:
        return bool(self.user32.IsIconic(window.handle))

    def ui_session(self):
        """UI Automation needs COM set up in the thread that uses it (the hub runs tools in
        worker threads); controls found inside one session are pressed inside it."""
        import uiautomation as auto
        auto.Logger.SetLogFile("")                 # no @AutomationLog.txt in the project folder
        return auto.UIAutomationInitializerInThread()

    def controls(self, window: Window) -> list[Control]:
        import uiautomation as auto
        root = auto.ControlFromHandle(window.handle)
        found = []
        for c, _depth in auto.WalkControl(root, maxDepth=12):
            kind = c.ControlTypeName.removesuffix("Control")
            if kind in PRESSABLE and c.Name and not c.IsOffscreen:
                found.append(Control(kind, c.Name, c))
                if len(found) >= MAX_CONTROLS:
                    break
        return found

    def activate(self, control: Control) -> None:
        """Press through the control's own accessibility action (the mouse never moves)."""
        import uiautomation as auto
        c = control.ref
        for pattern, act in ((auto.PatternId.InvokePattern, "Invoke"),
                             (auto.PatternId.TogglePattern, "Toggle"),
                             (auto.PatternId.SelectionItemPattern, "Select"),
                             (auto.PatternId.ExpandCollapsePattern, "Expand")):
            p = c.GetPattern(pattern)
            if p is not None:
                getattr(p, act)()
                return
        raise RuntimeError(f"'{control.name}' cannot be pressed without the mouse")

    def press(self, key: str, times: int = 1) -> None:
        for _ in range(times):
            self.user32.keybd_event(VK[key], 0, 0, 0)
            self.user32.keybd_event(VK[key], 0, KEYEVENTF_KEYUP, 0)

    def type_text(self, text: str) -> None:
        """Types the characters into the window in front (Unicode, so é, ş, ğ work)."""
        w = self.w

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD),
                        ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class INPUT(ctypes.Structure):
            class _U(ctypes.Union):
                _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
            _anonymous_ = ("u",)
            _fields_ = [("type", w.DWORD), ("u", _U)]

        events = []
        for unit in _utf16_units(text):
            for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                events.append(INPUT(type=1, ki=KEYBDINPUT(0, unit, flags, 0, 0)))
        array = (INPUT * len(events))(*events)
        self.user32.SendInput(len(events), array, ctypes.sizeof(INPUT))


def _utf16_units(text: str) -> list[int]:
    data = text.encode("utf-16-le")
    return [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]


_desktop = None


def get_desktop():
    """The real desktop (created on first use). Tests set core.desktop._desktop to a fake."""
    global _desktop
    if _desktop is None:
        _desktop = WindowsDesktop()
    return _desktop
