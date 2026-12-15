"""Measures a wake-word model with real numbers.

  python -m voice.wake_eval --mode trials          say the wake word 20 times
  python -m voice.wake_eval --mode false --minutes 10   normal talk/noise, NO wake word

One run records the score of every attempt, so the report shows what each
threshold (0.3 ... 0.8) would have given. Pick the threshold from that table.

Every frame also gets a speech score (Silero, the same filter openWakeWord uses
for `wake_vad_threshold`), so the same run also shows what each speech-filter
setting (off, 0.3, 0.5, 0.7) would have given.
"""
import argparse
import random
import time

import sounddevice as sd

from core.config import load_config
from voice.listen import FRAME, SAMPLE_RATE
from voice.wake_model import resolve_wake_model, wake_label

THRESHOLDS = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
COOLDOWN = 2.0      # seconds: one spoken word counts once
LOG_FLOOR = 0.2     # only scores at or above this are kept in the false-trigger log
VAD_LEVELS = [0.0, 0.3, 0.5, 0.7]   # speech-filter settings compared (0 = off)


def detection_rate(trial_scores: list[float], threshold: float) -> float:
    """Share of attempts whose best score reached the threshold."""
    if not trial_scores:
        return 0.0
    return sum(1 for s in trial_scores if s >= threshold) / len(trial_scores)


def count_events(frames: list[tuple[float, float]], threshold: float,
                 cooldown: float = COOLDOWN) -> int:
    """Number of separate detections in a stream of (time, score) pairs."""
    events, last = 0, None
    for t, score in frames:
        if score < threshold:
            continue
        if last is not None and t - last < cooldown:
            continue
        events += 1
        last = t
    return events


def format_report(trial_scores: list[float] | None, frames: list[tuple[float, float]] | None,
                  seconds: float | None) -> str:
    lines = []
    if trial_scores:
        lines.append(f"Detection over {len(trial_scores)} attempts:")
        for th in THRESHOLDS:
            hit = sum(1 for s in trial_scores if s >= th)
            lines.append(f"  threshold {th:.1f}: {hit}/{len(trial_scores)} "
                         f"({detection_rate(trial_scores, th) * 100:.0f}%)")
    if frames is not None and seconds:
        hours = seconds / 3600
        lines.append(f"False triggers in {seconds / 60:.1f} minutes of listening:")
        for th in THRESHOLDS:
            n = count_events(frames, th)
            if n == 0:
                lines.append(f"  threshold {th:.1f}: 0 (true rate is probably below "
                             f"{3 / hours:.0f} per hour)")
            else:
                lines.append(f"  threshold {th:.1f}: {n} ({n / hours:.1f} per hour)")
    return "\n".join(lines)


def gate(frames: list[tuple[float, float, float]], vad: float) -> list[tuple[float, float]]:
    """(time, score, speech) frames -> (time, score) frames the speech filter lets through."""
    return [(t, score) for t, score, speech in frames if vad <= 0 or speech >= vad]


def best_with_filter(pairs: list[tuple[float, float]], vad: float) -> float:
    """Best wake score of one attempt, (score, speech) pairs, with the speech filter at vad."""
    return max((score for score, speech in pairs if vad <= 0 or speech >= vad), default=0.0)


def format_filter_report(trials: list[list[tuple[float, float]]] | None,
                         frames: list[tuple[float, float, float]] | None,
                         seconds: float | None) -> str:
    """One report per speech-filter setting."""
    parts = []
    for vad in VAD_LEVELS:
        title = "Speech filter OFF" if vad <= 0 else f"Speech filter {vad:.1f} (wake_vad_threshold = {vad})"
        scores = [best_with_filter(t, vad) for t in trials] if trials else None
        gated = gate(frames, vad) if frames is not None else None
        parts.append(f"=== {title} ===\n" + format_report(scores, gated, seconds))
    return "\n\n".join(parts)


class SpeechScore:
    """Speech score per 80 ms frame, computed the way openWakeWord's filter does it:
    the highest Silero score 0.40 to 0.56 s before the current frame."""

    def __init__(self):
        import openwakeword
        self.vad = openwakeword.VAD()

    def reset(self) -> None:
        self.vad.reset_states()
        self.vad.prediction_buffer.clear()

    def update(self, audio) -> float:
        self.vad(audio)
        recent = list(self.vad.prediction_buffer)[-7:-4]
        return float(max(recent)) if recent else 0.0


def beep() -> None:
    try:
        import winsound
        winsound.Beep(880, 150)
    except Exception:
        pass


def make_model(spec: str):
    """The wake model WITHOUT its speech filter; SpeechScore measures the filter separately."""
    import openwakeword
    from openwakeword.model import Model

    openwakeword.utils.download_models()
    return Model(wakeword_models=[resolve_wake_model(spec)], inference_framework="onnx")


def _best(scores: dict) -> float:
    return max(scores.values()) if scores else 0.0


def run_trials(model, speech: SpeechScore, trials: int, window: float,
               device) -> list[list[tuple[float, float]]]:
    """Per attempt: the (wake score, speech score) of every frame scoring LOG_FLOOR or more."""
    results = []
    for i in range(trials):
        time.sleep(random.uniform(1.0, 2.5))
        model.reset()
        speech.reset()
        beep()
        pairs, end = [], time.monotonic() + window
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                            blocksize=FRAME, device=device) as stream:
            while time.monotonic() < end:
                audio, _ = stream.read(FRAME)
                audio = audio.ravel()
                score = _best(model.predict(audio))
                sp = speech.update(audio)
                if score >= LOG_FLOOR:
                    pairs.append((score, sp))
        print(f"  {i + 1:2d}/{trials}  best score {best_with_filter(pairs, 0):.2f}, "
              f"with filter 0.5: {best_with_filter(pairs, 0.5):.2f}")
        results.append(pairs)
    return results


def run_false(model, speech: SpeechScore, minutes: float,
              device) -> tuple[list[tuple[float, float, float]], float]:
    """(time, wake score, speech score) of every frame scoring LOG_FLOOR or more."""
    frames: list[tuple[float, float, float]] = []
    start = time.monotonic()
    model.reset()
    speech.reset()
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=FRAME, device=device) as stream:
        while time.monotonic() - start < minutes * 60:
            audio, _ = stream.read(FRAME)
            audio = audio.ravel()
            score = _best(model.predict(audio))
            sp = speech.update(audio)
            if score >= LOG_FLOOR:
                t = time.monotonic() - start
                frames.append((t, score, sp))
                if score >= 0.5:
                    print(f"  {time.strftime('%H:%M:%S')}  wake score {score:.2f}, "
                          f"speech {sp:.2f}")
    return frames, time.monotonic() - start


def main() -> None:
    ap = argparse.ArgumentParser(description="Wake-word measurement")
    ap.add_argument("--mode", choices=["trials", "false"], required=True)
    ap.add_argument("--model", default=None, help="name or .onnx path (default: from config)")
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--window", type=float, default=3.0, help="seconds to listen per attempt")
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--device", type=int, default=None)
    args = ap.parse_args()

    voice = load_config()["voice"]
    spec = args.model or voice["wake_word_model"]
    model = make_model(spec)
    speech = SpeechScore()
    label = wake_label(spec)
    now = voice.get("wake_vad_threshold", 0.0)
    print(f"Wake threshold now {voice.get('wake_threshold')}, speech filter now "
          f"{now if now > 0 else 'off'}. The report covers every combination.")

    try:
        if args.mode == "trials":
            input(f"After each beep, say '{label}' once, normally, at your usual distance. "
                  f"{args.trials} attempts. Press Enter to start...")
            trials = run_trials(model, speech, args.trials, args.window, args.device)
            print(format_filter_report(trials, None, None))
        else:
            print(f"Listening for {args.minutes:g} minutes. Do NOT say '{label}'. "
                  "Talk, work, play music or a video as you normally would. Ctrl+C stops early.")
            frames, seconds = run_false(model, speech, args.minutes, args.device)
            print(format_filter_report(None, frames, seconds))
    except KeyboardInterrupt:
        print("\nStopped.")
    except sd.PortAudioError as e:
        print(f"Microphone problem: {e}")


if __name__ == "__main__":
    main()