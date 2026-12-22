"""Offline text-to-speech using Piper (piper-tts 1.8, OHF-Voice).

Voice pipelining (owner's choice 2026-12-21): the reply, already checked as a whole, is split into
sentences; sentence 1 plays while sentence 2 is being voiced, through one continuous sound stream.
Measured with python -m voice.reply_latency: up to about 0.3 s sooner on long answers.
"""
import queue
import re
import threading
import time
from pathlib import Path

import numpy as np

SENTENCE_SPLIT = re.compile(r"(?<=[.!?\u2026])\s+")
BLOCK_SECONDS = 0.1          # audio is written in 0.1 s pieces, so a stop takes effect at once

LEAD_SILENCE_SECONDS = 0.15  # lets the sound hardware wake up so the first word isn't clipped


def split_sentences(text: str) -> list[str]:
    """'Sure. It is 5 km away! Why?' -> ['Sure.', 'It is 5 km away!', 'Why?']"""
    return [s.strip() for s in SENTENCE_SPLIT.split((text or "").strip()) if s.strip()]


def sentence_spans(sentences: list[str]) -> list[tuple[float, float]]:
    """Where each sentence starts and ends in the whole reply, 0..1 (for the live captions)."""
    total = sum(len(s) + 1 for s in sentences) or 1
    spans, done = [], 0
    for s in sentences:
        spans.append((done / total, (done + len(s) + 1) / total))
        done += len(s) + 1
    return spans


def speak_in_sentences(sentences: list[str], synthesize, open_stream, cancel: threading.Event,
                       on_sentence=None) -> float | None:
    """Voice sentence N+1 in a helper thread while sentence N plays.

    synthesize(text) -> (audio int16, rate, seconds); open_stream(rate) -> a started output
    stream with write(), stop() (play what is left), abort() (cut off) and close().
    on_sentence(index, audio, rate) is called just before a sentence starts playing.
    cancel: set it to stop at once (the rest is not voiced or played).
    Returns how long the first sentence took to voice, or None if nothing was played."""
    ready: queue.Queue = queue.Queue()

    def produce() -> None:
        try:
            for i, sentence in enumerate(sentences):
                if cancel.is_set():
                    break
                ready.put((i, *synthesize(sentence)))
        except Exception as e:                     # say what was ready, then stop
            print(f"  (voice error, the rest is not spoken: {e})")
        finally:
            ready.put(None)

    threading.Thread(target=produce, daemon=True, name="evi-voice").start()
    stream, first = None, None
    try:
        while not cancel.is_set():
            item = ready.get()
            if item is None:
                break
            i, audio, rate, took = item
            if audio.size == 0 or cancel.is_set():
                continue
            if stream is None:
                first = took
                stream = open_stream(rate)
                stream.write(np.zeros((int(rate * LEAD_SILENCE_SECONDS), 1), dtype=np.int16))
            if on_sentence is not None:
                on_sentence(i, audio, rate)
            step = int(rate * BLOCK_SECONDS)
            for start in range(0, audio.size, step):
                if cancel.is_set():
                    break
                stream.write(audio[start:start + step].reshape(-1, 1))
    finally:
        if stream is not None:
            (stream.abort if cancel.is_set() else stream.stop)()
            stream.close()
    return first


def open_sound_stream(rate: int):
    """The real speakers: one continuous int16 mono stream."""
    import sounddevice as sd
    stream = sd.OutputStream(samplerate=rate, channels=1, dtype="int16")
    stream.start()
    return stream


def chunks_to_int16(chunks) -> tuple[np.ndarray, int]:
    """Join Piper's audio chunks into one int16 array. Returns (audio, sample_rate)."""
    parts, rate = [], None
    for chunk in chunks:
        rate = chunk.sample_rate
        parts.append(np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16))
    if not parts:
        return np.zeros(0, dtype=np.int16), rate or 22050
    return np.concatenate(parts), rate


def with_sounds(text: str, sounds: dict[str, str]) -> str:
    """Words Piper says wrongly, given as exact sounds: "Fajr" becomes "[[ fˈadʒɾ ]]" (Piper reads
    what is inside [[ ]] as phonemes). Whole words only, any case; the shown text is not changed."""
    for word, phonemes in sounds.items():
        text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", f"[[ {phonemes} ]]", text,
                      flags=re.IGNORECASE)
    return text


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
        self.sounds: dict[str, str] = {}    # [sounds] of the language pack, see with_sounds()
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
        if self.sounds:
            text = with_sounds(text, self.sounds)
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