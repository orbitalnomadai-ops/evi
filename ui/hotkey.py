"""A Windows-wide hotkey (default Ctrl+Alt+E) that works while another window is active.

Uses Windows' own RegisterHotKey through ctypes, so nothing extra is installed. The hotkey
belongs to a small background thread that waits for Windows to report the key press.
"""
import ctypes
import threading
from ctypes import wintypes

MODIFIERS = {"ctrl": 0x0002, "alt": 0x0001, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000           # holding the keys down fires once, not over and over
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012


def parse(combo: str) -> tuple[int, int]:
    """'ctrl+alt+e' -> (modifier flags, virtual key code). Letters, digits and F1-F12."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError(f"a hotkey needs a modifier and a key, like ctrl+alt+e, not {combo!r}")
    *mods, key = parts
    flags = 0
    for m in mods:
        if m not in MODIFIERS:
            raise ValueError(f"unknown modifier {m!r} in {combo!r} (use ctrl, alt, shift, win)")
        flags |= MODIFIERS[m]
    if len(key) == 1 and key.isalnum():
        code = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 12:
        code = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"unknown key {key!r} in {combo!r}")
    return flags, code


class Hotkey:
    def __init__(self, combo: str, on_press):
        self.flags, self.code = parse(combo)
        self.combo, self.on_press = combo, on_press
        self._thread_id = None
        self._ready = threading.Event()
        self.error = ""

    def start(self) -> bool:
        """True if Windows accepted the hotkey (another program may already use it)."""
        threading.Thread(target=self._run, name="evi-hotkey", daemon=True).start()
        self._ready.wait(2.0)
        return not self.error

    def stop(self) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, self.flags | MOD_NOREPEAT, self.code):
            self.error = f"{self.combo} is already used by another program"
            self._ready.set()
            return
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self.on_press()
        finally:
            user32.UnregisterHotKey(None, 1)
