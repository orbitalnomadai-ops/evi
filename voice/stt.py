"""Offline speech-to-text using faster-whisper on the CPU.

Two ways to choose the language:
  - fixed:  Transcriber("small", "en")      -> always English (the assistant today)
  - detect: Transcriber("small", "auto", allowed_languages=["en", "tr", "fr", "ar"])
            -> Whisper guesses the language, but may only pick one from the list.
"""
import numpy as np


def pick_language(all_probs, allowed=None) -> tuple[str, float]:
    """Most likely language, among the allowed ones if a list is given.

    all_probs: [(language code, probability), ...] as Whisper reports them.
    If no allowed language appears at all, the first allowed one is used (probability 0).
    """
    if allowed:
        allowed = list(allowed)
        found = [(lang, p) for lang, p in all_probs if lang in allowed]
        if not found:
            return allowed[0], 0.0
        return max(found, key=lambda lp: lp[1])
    return max(all_probs, key=lambda lp: lp[1])


class Transcriber:
    def __init__(self, model_size: str = "small", language: str = "en",
                 initial_prompt: str | None = None, allowed_languages=None,
                 prompts: dict[str, str] | None = None, beam_size: int = 5):
        """language: a code such as "en", or "auto" to detect it.
        initial_prompt: hint text, used for every clip (fixed-language mode).
        prompts: hint text per language, e.g. {"en": "..."}; overrides initial_prompt.
                 A language with no entry gets no hint.
        beam_size: how many candidate transcripts Whisper keeps while it decodes (1 is fastest;
                   measured with python -m voice.stt_compare --beam-sizes ...)."""
        # Imported here so tests and other modules do not need the library loaded.
        from faster_whisper import WhisperModel

        self._model = WhisperModel(model_size, device="cpu", compute_type="int8")
        self._language = None if language == "auto" else language
        self._allowed = list(allowed_languages) if allowed_languages else None
        self._prompt = initial_prompt  # nudges Whisper towards expected words
        self._prompts = prompts
        self.beam_size = beam_size

    def transcribe(self, audio_int16: np.ndarray) -> str:
        return self.transcribe_detail(audio_int16)[0]

    def transcribe_detail(self, audio_int16: np.ndarray,
                          language: str | None = None) -> tuple[str, str, float]:
        """Returns (text, language used, how sure the detection was 0..1).

        language: force this language for this clip; None uses the setting
        from __init__ (fixed language, or detection)."""
        lang = language or self._language
        if audio_int16.size == 0:
            return "", lang or "", 0.0
        audio = audio_int16.astype(np.float32) / 32768.0  # the model expects -1..1

        prob = 1.0
        if lang is None:
            try:
                _, _, all_probs = self._model.detect_language(audio, vad_filter=True)
                lang, prob = pick_language(all_probs, self._allowed)
            except Exception:       # e.g. no speech left after filtering: fall back
                lang, prob = (self._allowed or ["en"])[0], 0.0

        prompt = self._prompts.get(lang) if self._prompts is not None else self._prompt
        segments, _info = self._model.transcribe(
            audio, beam_size=self.beam_size, language=lang, vad_filter=True,
            initial_prompt=prompt or None,
        )
        return " ".join(s.text.strip() for s in segments).strip(), lang, prob
