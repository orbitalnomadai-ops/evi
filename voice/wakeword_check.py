"""Wake-word test: listens to the microphone and reports each detection."""
import argparse
import time

import sounddevice as sd

SAMPLE_RATE = 16000
FRAME = 1280  # 80 ms of audio at 16 kHz, the frame size openWakeWord expects


class Debouncer:
    """Turns a stream of scores into discrete detections, with a cooldown so
    one spoken word does not trigger many times in a row."""

    def __init__(self, threshold: float = 0.5, cooldown: float = 2.0):
        self.threshold = threshold
        self.cooldown = cooldown
        self._last: float | None = None

    def check(self, score: float, now: float) -> bool:
        if score < self.threshold:
            return False
        if self._last is not None and now - self._last < self.cooldown:
            return False
        self._last = now
        return True


def main() -> None:
    ap = argparse.ArgumentParser(description="Live wake-word test")
    ap.add_argument("--model", default="hey_jarvis", help="pre-trained model name")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--seconds", type=int, default=60, help="how long to listen")
    ap.add_argument("--device", type=int, default=None, help="input device number")
    args = ap.parse_args()

    # Imported here so the tests do not need the library installed.
    import openwakeword
    from openwakeword.model import Model

    print("Preparing models (the first run downloads them; needs internet)...")
    openwakeword.utils.download_models()
    model = Model(wakeword_models=[args.model], inference_framework="onnx")
    debounce = Debouncer(args.threshold)

    print(f"Listening for '{args.model}' for {args.seconds} s. Ctrl+C stops early.")
    start = time.monotonic()
    detections: list[tuple[float, float]] = []
    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                            blocksize=FRAME, device=args.device) as stream:
            while time.monotonic() - start < args.seconds:
                audio, overflowed = stream.read(FRAME)
                if overflowed:
                    print("  (warning: audio was dropped, the computer is busy)")
                scores = model.predict(audio.ravel())
                score = max(scores.values()) if scores else 0.0
                now = time.monotonic()
                if debounce.check(score, now):
                    elapsed = now - start
                    detections.append((elapsed, score))
                    print(f"  DETECTED at {elapsed:5.1f} s  (score {score:.2f})")
    except sd.PortAudioError as e:
        print(f"Could not open the microphone: {e}")
        return
    except KeyboardInterrupt:
        pass

    total = time.monotonic() - start
    print(f"\n{len(detections)} detection(s) in {total:.0f} s "
          f"({len(detections) / max(total, 1) * 3600:.1f} per hour)")


if __name__ == "__main__":
    main()