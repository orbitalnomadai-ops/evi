"""What the floating bar shows, and what it asks the assistant to do (owner approved 2026-12-21).

The assistant writes here (state, sound level, what was heard and said, language, online or
offline); the bar reads a snapshot about 20 times a second. The bar writes commands back
(listen now, a typed sentence, stop speaking), which the assistant picks up between microphone
frames. Thread-safe and free of window code, so it is tested without a screen.
Without the bar nothing reads it and EVI works as before.
"""
import math
import queue
import threading
import time
from dataclasses import dataclass, field, replace

STATES = ("idle", "listening", "thinking", "speaking")
SPEECH_FRAME_SECONDS = 0.08     # EVI's voice is cut into 80 ms pieces for the light
TEXT_SECONDS = 10.0             # heard/said lines fade after this long


def db_to_level(dbfs: float) -> float:
    """Microphone loudness to 0..1 for the light: -60 dBFS (quiet room) = 0, -10 dBFS = 1."""
    return max(0.0, min(1.0, (dbfs + 60.0) / 50.0))


def speech_levels(audio, frame: int) -> list[float]:
    """0..1 loudness for every 80 ms piece of EVI's own voice (int16 samples), before playing."""
    import numpy as np
    out = []
    for i in range(0, len(audio), frame):
        piece = audio[i:i + frame].astype(np.float32)
        rms = float(np.sqrt(np.mean(piece * piece))) if piece.size else 0.0
        out.append(db_to_level(20 * math.log10(rms / 32768) if rms > 0 else -120.0))
    return out


@dataclass(frozen=True)
class Snapshot:
    state: str = "idle"
    level: float = 0.0          # 0..1, microphone while listening, EVI's voice while speaking
    heard: str = ""             # what Whisper wrote
    said: str = ""              # what EVI answered
    text_age: float = 1e9       # seconds since heard/said changed (the bar fades them)
    language: str = "EN"
    online: bool | None = None  # None: no online model set up
    model: str = ""
    stopped: bool = False       # emergency stop is on: the hub refuses every action
    secret: bool = False        # EVI waits for a typed PIN: the bar hides what is typed
    progress: float = 1.0       # how much of EVI's reply has been spoken, 0..1 (live captions)


@dataclass
class Status:
    clock: callable = time.monotonic
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _snap: Snapshot = field(default_factory=Snapshot)
    _text_at: float = -1e9
    _speech: list = field(default_factory=list)
    _speech_start: float = 0.0
    _spans: list = field(default_factory=list)      # (first frame, end frame, caption from, to)
    commands: queue.SimpleQueue = field(default_factory=queue.SimpleQueue, repr=False)
    stop_speaking: callable = None      # set by the assistant: cuts EVI's voice off
    emergency_stop: callable = None     # set by the assistant: stops the hub and EVI's voice
    routines: object = None             # set by the assistant: core.routines.Routines (menus)

    # ---- written by the assistant -----------------------------------------------------------
    def set(self, **changes) -> None:
        with self._lock:
            if "state" in changes and changes["state"] not in STATES:
                raise ValueError(f"unknown state {changes['state']!r}")
            if "heard" in changes or "said" in changes:
                self._text_at = self.clock()
            if changes.get("state") not in (None, "listening", "speaking"):
                changes.setdefault("level", 0.0)
            self._snap = replace(self._snap, **changes)

    def set_level(self, level: float) -> None:
        with self._lock:
            self._snap = replace(self._snap, level=max(0.0, min(1.0, level)))

    def speaking(self, levels: list[float], lead_seconds: float = 0.0,
                 span: tuple[float, float] = (0.0, 1.0)) -> None:
        """EVI starts speaking now; levels from speech_levels() drive the light as it plays.
        span: which part of the reply this audio is (0..1), for the captions."""
        with self._lock:
            self._speech = list(levels)
            self._spans = [(0, len(levels), *span)]
            self._speech_start = self.clock() + lead_seconds
            self._snap = replace(self._snap, state="speaking", level=0.0)

    def speaking_more(self, levels: list[float], span: tuple[float, float]) -> None:
        """The next sentence, played right after the one before (voice pipelining)."""
        with self._lock:
            start = len(self._speech)
            self._speech.extend(levels)
            self._spans.append((start, len(self._speech), *span))

    # ---- read by the bar --------------------------------------------------------------------
    def snapshot(self) -> Snapshot:
        with self._lock:
            snap, now = self._snap, self.clock()
            if snap.state == "speaking" and self._speech:
                i = int((now - self._speech_start) / SPEECH_FRAME_SECONDS)
                level = self._speech[i] if 0 <= i < len(self._speech) else 0.0
                snap = replace(snap, level=level, progress=self._progress(i))
            return replace(snap, text_age=now - self._text_at)

    def _progress(self, frame: int) -> float:
        if frame < 0 or not self._spans:
            return 0.0
        for start, end, p0, p1 in self._spans:
            if frame < end:
                return p0 + (p1 - p0) * (frame - start) / max(end - start, 1)
        return self._spans[-1][3]

    # ---- commands from the bar --------------------------------------------------------------
    def ask_listen(self) -> None:
        """Hotkey or the bar's button: listen now, as if "Evi" was heard."""
        self.commands.put(("listen", ""))

    def ask_typed(self, text: str) -> None:
        """A sentence typed into the bar: answered like a spoken one, through the same checks."""
        if text.strip():
            self.commands.put(("typed", text.strip()))

    def ask_stop(self) -> None:
        """Stop EVI's voice now (the rest of the reply is not spoken)."""
        if self.stop_speaking is not None:
            self.stop_speaking()

    def ask_emergency_stop(self) -> None:
        """The bar's menu: everything stops until "Evi, resume"."""
        if self.emergency_stop is not None:
            self.emergency_stop()

    def routine_menu(self, code: str) -> list[tuple[str, str]]:
        """(label, phrase) for each routine with a phrase: the menus send the phrase as typed
        text, so a routine from the menu goes through the same checks as a spoken one."""
        if self.routines is None:
            return []
        out = []
        for routine in self.routines.routines.values():
            phrase = routine.first_phrase(code)
            if phrase:
                out.append((routine.name.replace("_", " ").capitalize(), phrase))
        return out

    def announce(self, text: str, follow_up: bool = False) -> None:
        """Something EVI should say on its own (a prayer time, a reminder), when it is free.
        follow_up: listen a few seconds afterwards without the wake word ("snooze")."""
        if text.strip():
            self.commands.put(("announce", text.strip(), follow_up))

    def take_command(self):
        """('listen', '') or ('typed', text), or None. Called by the assistant between frames."""
        try:
            return self.commands.get_nowait()
        except queue.Empty:
            return None
