"""Offline speech-to-text using faster-whisper on the CPU."""
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Transcription:
    text: str
    language: str
    probability: float
    all_probs: dict = field(default_factory=dict)  # empty if the library gives none


class Transcriber:
    def __init__(self, model_size: str = "small", language: str = "en",
                 initial_prompt: str | None = None, languages: list | None = None):
        # Imported here so tests and other modules do not need the library loaded.
        from faster_whisper import WhisperModel

        self._model = WhisperModel(model_size, device="cpu", compute_type="int8")
        self._language = None if language == "auto" else language
        self._allowed = list(languages or [])   # e.g. ["en", "fr"]
        self._prompt = initial_prompt           # nudges Whisper towards expected words

    def _run(self, audio_int16: np.ndarray, language: str | None) -> Transcription:
        audio = audio_int16.astype(np.float32) / 32768.0  # the model expects -1..1
        segments, info = self._model.transcribe(
            audio, beam_size=5, language=language, vad_filter=True,
            initial_prompt=self._prompt,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        try:
            probs = dict(getattr(info, "all_language_probs", None) or [])
        except (TypeError, ValueError):
            probs = {}
        return Transcription(text, info.language, float(info.language_probability), probs)

    def _restricted(self, audio_int16: np.ndarray) -> Transcription:
        """Auto-detect, but if the guess is outside our allowed languages,
        redo it with the more likely allowed language."""
        result = self._run(audio_int16, None)
        if self._allowed and result.language not in self._allowed:
            probs = {k: v for k, v in result.all_probs.items() if k in self._allowed}
            pick = max(probs, key=probs.get) if probs else self._allowed[0]
            result = self._run(audio_int16, pick)
        return result

    def transcribe(self, audio_int16: np.ndarray) -> str:
        if audio_int16.size == 0:
            return ""
        if self._language is None:
            return self._restricted(audio_int16).text
        return self._run(audio_int16, self._language).text

    def transcribe_detailed(self, audio_int16: np.ndarray,
                            language: str | None = None) -> Transcription:
        """Raw result for testing. language=None means plain auto-detect."""
        if audio_int16.size == 0:
            return Transcription("", language or "", 0.0)
        return self._run(audio_int16, language)