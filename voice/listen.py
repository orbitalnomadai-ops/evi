"""Records one spoken command and decides when you have finished speaking."""
from collections import deque

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
FRAME = 1280                 # 80 ms per frame
# Keep 0.8 s from before speech is detected. A softly spoken first word ("Open", "Thanks") can stay
# below speech_threshold_dbfs for more than 0.3 s; with 0.32 s it was lost (2026-12-14 recordings).
# Only sound from after the microphone opens is kept, so EVI's own beep is never included.
PRE_ROLL_FRAMES = 10


def frame_dbfs(frame: np.ndarray) -> float:
    """Loudness of one frame in dB relative to full scale (0 = maximum)."""
    x = frame.astype(np.float64) / 32768.0
    rms = float(np.sqrt(np.mean(x ** 2))) if x.size else 0.0
    return float(20 * np.log10(max(rms, 1e-9)))


class Endpointer:
    """Decides when a spoken command has ended, from per-frame loudness.

    feed() returns None while recording should continue, or a reason string:
    "done" (you stopped talking), "no_speech", or "max_length".
    Counts are kept in whole frames to avoid rounding errors.
    """

    def __init__(self, speech_db: float = -35.0, silence_seconds: float = 0.8,
                 max_seconds: float = 8.0, start_timeout: float = 4.0,
                 frame_seconds: float = FRAME / SAMPLE_RATE):
        self.speech_db = speech_db
        self._silence_limit = round(silence_seconds / frame_seconds)
        self._max_frames = round(max_seconds / frame_seconds)
        self._start_limit = round(start_timeout / frame_seconds)
        self.started = False
        self._frames = 0
        self._silent = 0

    def feed(self, level_db: float) -> str | None:
        self._frames += 1
        loud = level_db >= self.speech_db
        if not self.started:
            if loud:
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


def record_utterance(endpointer: Endpointer, device: int | None = None):
    """Record from the microphone until the endpointer says stop.
    Returns (int16 audio, reason). Audio is empty if nothing was said."""
    preroll: deque = deque(maxlen=PRE_ROLL_FRAMES)
    audio: list = []
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=FRAME, device=device) as stream:
        while True:
            frame, _ = stream.read(FRAME)
            frame = frame.ravel()
            was_started = endpointer.started
            reason = endpointer.feed(frame_dbfs(frame))
            if endpointer.started:
                if not was_started:
                    audio.extend(preroll)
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
