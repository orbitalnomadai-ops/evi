"""Records one spoken command and decides when you have finished speaking."""
from collections import deque

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
FRAME = 1280                 # 80 ms per frame
# Keep 0.8 s from before speech is detected. A softly spoken first word ("Open", "Thanks") can stay
# below speech_threshold_dbfs for more than 0.3 s; with 0.32 s it was lost (2026-12-14 recordings).
# Only sound from after the microphone opens is kept. (EVI's beep can still arrive late: see
# Endpointer start_frames and beep() in assistant.py.)
PRE_ROLL_FRAMES = 10


def frame_dbfs(frame: np.ndarray) -> float:
    """Loudness of one frame in dB relative to full scale (0 = maximum)."""
    x = frame.astype(np.float64) / 32768.0
    rms = float(np.sqrt(np.mean(x ** 2))) if x.size else 0.0
    return float(20 * np.log10(max(rms, 1e-9)))


class NoiseFloor:
    """Tracks the room's background loudness from recent microphone frames.

    The background is a low percentile of the last 30 s of frames: speech is louder and has
    pauses, so the quietest tenth is the room itself. The startup frames of a new microphone
    stream (digital silence, below -90 dBFS) are skipped.
    Measured 2026-12-14: quiet room -48 to -59 dBFS, noisy room (fan) -37 dBFS with most frames
    at -30, which is above speech_threshold_dbfs = -35, so noise counted as speech."""

    def __init__(self, seconds: float = 30.0, percentile: float = 10.0, min_seconds: float = 1.0,
                 frame_seconds: float = FRAME / SAMPLE_RATE):
        self._levels: deque = deque(maxlen=round(seconds / frame_seconds))
        self._min_frames = round(min_seconds / frame_seconds)
        self.percentile = percentile

    def add(self, level_db: float) -> None:
        if level_db > -90:
            self._levels.append(level_db)

    def level(self) -> float | None:
        """Background loudness in dBFS, or None until about a second has been heard."""
        if len(self._levels) < self._min_frames:
            return None
        return float(np.percentile(np.fromiter(self._levels, float), self.percentile))

    def threshold(self, base_db: float, margin_db: float = 10.0, cap_db: float = -20.0) -> float:
        """Speech threshold: the configured one, raised to background + margin in a noisy room,
        but never above cap_db (louder than that, speech could not be heard at all)."""
        level = self.level()
        if level is None:
            return base_db
        return max(base_db, min(level + margin_db, cap_db))


class Endpointer:
    """Decides when a spoken command has ended, from per-frame loudness.

    feed() returns None while recording should continue, or a reason string:
    "done" (you stopped talking), "no_speech", or "max_length".
    Counts are kept in whole frames to avoid rounding errors.
    start_frames: loud frames in a row needed to count as speech. EVI's own beep reaches the
    microphone late and was loud for 2 frames; the owner's speech starts with at least 15.
    noise: a NoiseFloor; every frame is added to it and the threshold follows the room.
    """

    def __init__(self, speech_db: float = -35.0, silence_seconds: float = 0.8,
                 max_seconds: float = 8.0, start_timeout: float = 4.0,
                 frame_seconds: float = FRAME / SAMPLE_RATE, start_frames: int = 1,
                 noise: NoiseFloor | None = None, noise_margin_db: float = 10.0):
        self.base_db = speech_db
        self.speech_db = speech_db
        self.noise = noise
        self.noise_margin_db = noise_margin_db
        self._silence_limit = round(silence_seconds / frame_seconds)
        self._max_frames = round(max_seconds / frame_seconds)
        self._start_limit = round(start_timeout / frame_seconds)
        self._start_frames = max(1, start_frames)
        self.started = False
        self.loudest_db = float("-inf")   # loudest frame heard so far, to explain "no_speech"
        self._frames = 0
        self._silent = 0
        self._loud_run = 0

    def feed(self, level_db: float) -> str | None:
        self._frames += 1
        self.loudest_db = max(self.loudest_db, level_db)
        if self.noise is not None:
            self.noise.add(level_db)
            self.speech_db = self.noise.threshold(self.base_db, self.noise_margin_db)
        loud = level_db >= self.speech_db
        if not self.started:
            self._loud_run = self._loud_run + 1 if loud else 0
            if self._loud_run >= self._start_frames:
                self.started = True
                self._silent = 0
            elif self._frames >= self._start_limit:
                return "no_speech"
        else:
            self._silent = 0 if loud else self._silent + 1
            if self._silent >= self._silence_limit:
                return "done"
        if self._frames >= self._max_frames:
            return "max_length"
        return None


def record_utterance(endpointer: Endpointer, device: int | None = None,
                     heard: list | None = None, on_level=None):
    """Record from the microphone until the endpointer says stop.
    Returns (int16 audio, reason). Audio is empty if nothing was said.
    heard: if a list is given, every frame read is added to it (to save what a "no_speech" heard).
    on_level: called with each frame's loudness in dBFS (the floating bar's light)."""
    preroll: deque = deque(maxlen=PRE_ROLL_FRAMES)
    audio: list = []
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=FRAME, device=device) as stream:
        while True:
            frame, _ = stream.read(FRAME)
            frame = frame.ravel()
            if heard is not None:
                heard.append(frame)
            was_started = endpointer.started
            db = frame_dbfs(frame)
            if on_level is not None:
                on_level(db)
            reason = endpointer.feed(db)
            if endpointer.started:
                if not was_started:
                    audio.extend(preroll)     # includes the first loud frames of a start_frames run
                audio.append(frame)
            else:
                preroll.append(frame)
            if reason:
                data = np.concatenate(audio) if audio else np.zeros(0, dtype=np.int16)
                return data, reason

def loudest_dbfs(audio: np.ndarray) -> float:
    """Loudness of the loudest 80 ms frame in a recording (dBFS). Used to explain empty wake-ups."""
    if audio.size == 0:
        return frame_dbfs(audio)
    return max(frame_dbfs(audio[i:i + FRAME]) for i in range(0, audio.size, FRAME))
