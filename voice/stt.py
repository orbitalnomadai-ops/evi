"""Offline speech-to-text using faster-whisper on the CPU."""
import numpy as np


class Transcriber:
    def __init__(self, model_size: str = "small", language: str = "en",
                 initial_prompt: str | None = None):
        # Imported here so tests and other modules do not need the library loaded.
        from faster_whisper import WhisperModel

        self._model = WhisperModel(model_size, device="cpu", compute_type="int8")
        self._language = None if language == "auto" else language
        self._prompt = initial_prompt  # nudges Whisper towards expected words

    def transcribe(self, audio_int16: np.ndarray) -> str:
        if audio_int16.size == 0:
            return ""
        audio = audio_int16.astype(np.float32) / 32768.0  # the model expects -1..1
        segments, _info = self._model.transcribe(
            audio, beam_size=5, language=self._language, vad_filter=True,
            initial_prompt=self._prompt,
        )
        return " ".join(s.text.strip() for s in segments).strip()