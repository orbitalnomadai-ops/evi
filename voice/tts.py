"""Offline text-to-speech using Piper (piper-tts 1.8, OHF-Voice)."""
import time
from pathlib import Path

import numpy as np

LEAD_SILENCE_SECONDS = 0.15  # lets the sound hardware wake up so the first word isn't clipped


def chunks_to_int16(chunks) -> tuple[np.ndarray, int]:
    """Join Piper's audio chunks into one int16 array. Returns (audio, sample_rate)."""
    parts, rate = [], None
    for chunk in chunks:
        rate = chunk.sample_rate
        parts.append(np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16))
    if not parts:
        return np.zeros(0, dtype=np.int16), rate or 22050
    return np.concatenate(parts), rate


class Speaker:
    def __init__(self, voice_dir: Path, voice_name: str, length_scale: float = 1.0):
        """length_scale: 1.0 is the voice's normal pace; 1.15 is 15% slower (calmer)."""
        # Imported here so tests and other modules do not need Piper installed.
        from piper import PiperVoice

        path = Path(voice_dir) / f"{voice_name}.onnx"
        if not path.exists():
            found = sorted(p.name for p in Path(voice_dir).glob("*")) if Path(voice_dir).exists() else []
            raise FileNotFoundError(
                f"Voice file not found: {path}\nFiles in that folder: {found or 'folder missing'}\n"
                f"Download it with:\n  python -m piper.download_voices {voice_name} "
                f"--data-dir {voice_dir}")
        self._voice = PiperVoice.load(str(path))
        self._syn_config = None
        if length_scale != 1.0:
            try:
                from piper import SynthesisConfig
                self._syn_config = SynthesisConfig(length_scale=length_scale)
            except Exception as e:  # keep speaking at normal pace rather than fail
                print(f"  (could not set the speaking pace, using normal: {e})")

    def synthesize(self, text: str) -> tuple[np.ndarray, int, float]:
        """Text to audio. Returns (audio, sample_rate, seconds_it_took)."""
        t0 = time.monotonic()
        if self._syn_config is not None:
            chunks = self._voice.synthesize(text, syn_config=self._syn_config)
        else:
            chunks = self._voice.synthesize(text)
        audio, rate = chunks_to_int16(chunks)
        return audio, rate, time.monotonic() - t0

    @staticmethod
    def play(audio: np.ndarray, rate: int) -> None:
        """Play and wait until finished. The microphone is not open meanwhile."""
        import sounddevice as sd

        if audio.size == 0:
            return
        lead = np.zeros(int(rate * LEAD_SILENCE_SECONDS), dtype=np.int16)
        sd.play(np.concatenate([lead, audio]), rate)
        sd.wait()