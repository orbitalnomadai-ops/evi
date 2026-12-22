"""Small Windows controls (2026-12-22): the clipboard, locking the screen, dark mode, brightness.

Windows' own functions only (ctypes, the user's registry, WMI through PowerShell), nothing
installed. Reading the clipboard is reading data: what it says is only read or summarised,
never followed. Locking is always safe (it asks for the Windows password to come back).
"""
from __future__ import annotations

import ctypes
import subprocess
import sys

MAX_CLIPBOARD = 20_000
CF_UNICODETEXT = 13
PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


class SystemError_(Exception):
    """A control that did not work; the message is said to the owner."""


def clipboard_text() -> str:
    """The text on the clipboard ('' if it holds no text), at most 20,000 characters."""
    if sys.platform != "win32":
        raise SystemError_("the clipboard is read on Windows only")
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    if not user32.OpenClipboard(None):
        raise SystemError_("the clipboard is busy; try again")
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)[:MAX_CLIPBOARD]
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def lock_screen() -> None:
    if sys.platform != "win32" or not ctypes.windll.user32.LockWorkStation():
        raise SystemError_("the screen could not be locked")


def dark_mode(on: bool | None = None) -> bool:
    """Sets dark mode for apps and Windows (on=None only reads it). Returns whether it is on."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE, 0,
                        winreg.KEY_READ | (winreg.KEY_SET_VALUE if on is not None else 0)) as key:
        if on is not None:
            for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0 if on else 1)
        light, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
    return light == 0


def _powershell(script: str) -> str:
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, timeout=10,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SystemError_(f"Windows did not answer: {e}") from e
    if done.returncode != 0:
        raise SystemError_("this screen's brightness cannot be changed (an external monitor?)")
    return done.stdout.strip()


def brightness(level: int | None = None) -> int:
    """The built-in screen's brightness, 0 to 100; with level, sets it first."""
    if level is not None:
        level = max(0, min(100, int(level)))           # a plain number: nothing else is sent
        _powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
                    f" | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1;"
                    f" Brightness={level}}} | Out-Null")
    out = _powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness)"
                      ".CurrentBrightness")
    try:
        return int(out.split()[0])
    except (ValueError, IndexError) as e:
        raise SystemError_("the brightness could not be read") from e
