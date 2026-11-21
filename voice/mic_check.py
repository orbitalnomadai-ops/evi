"""Microphone check: records 5 s, measures noise vs. voice, plays it back."""
import wave

import numpy as np
import sounddevice as sd

from core.config import DATA_DIR

SAMPLE_RATE = 16000   # the rate speech models expect
SECONDS = 5
QUIET_SECONDS = 2     # first 2 s: stay silent. Last 3 s: speak.
OUT = DATA_DIR / "mic_test.wav"  # inside data/, which Git ignores


def _dbfs(value: float) -> float:
    """Convert a 0..1 level to decibels relative to full scale (0 = maximum)."""
    return float(20 * np.log10(max(value, 1e-9)))


def analyze(samples: np.ndarray, rate: int, quiet_seconds: float) -> dict:
    x = samples.astype(np.float64).ravel() / 32768.0
    split = int(rate * quiet_seconds)
    quiet, speech = x[:split], x[split:]
    noise = _dbfs(float(np.sqrt(np.mean(quiet ** 2))))
    voice = _dbfs(float(np.sqrt(np.mean(speech ** 2))))
    return {
        "noise_floor_dbfs": round(noise, 1),
        "speech_dbfs": round(voice, 1),
        "snr_db": round(voice - noise, 1),
        "peak_dbfs": round(_dbfs(float(np.max(np.abs(x)))), 1),
    }


def verdict(m: dict) -> list[str]:
    notes = []
    if m["peak_dbfs"] > -1:
        notes.append("Clipping: the input is too loud. Lower the mic level in Windows.")
    if m["speech_dbfs"] < -35:
        notes.append("Voice is very quiet: raise the mic level or move closer.")
    if m["snr_db"] < 15:
        notes.append("Voice barely rises above room noise: expect poor wake-word accuracy.")
    elif m["snr_db"] < 25:
        notes.append("Usable, but expect some missed or false wake-ups.")
    else:
        notes.append("Good separation between voice and background noise.")
    return notes


def save_wav(path, samples: np.ndarray, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)  # 16-bit
        f.setframerate(rate)
        f.writeframes(samples.astype("<i2").tobytes())


def main() -> None:
    print("Audio devices (the default input is marked with >):")
    default_in = sd.default.device[0]
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            mark = ">" if i == default_in else " "
            print(f" {mark} [{i}] {d['name']}")

    input(f"\nPress Enter, stay SILENT for {QUIET_SECONDS} s, then say "
          "'Evi, what time is it?' normally...")
    try:
        rec = sd.rec(int(SECONDS * SAMPLE_RATE), samplerate=SAMPLE_RATE,
                     channels=1, dtype="int16")
        sd.wait()
    except sd.PortAudioError as e:
        print(f"Could not record: {e}\nCheck the Windows microphone privacy setting.")
        return

    samples = rec.ravel()
    save_wav(OUT, samples, SAMPLE_RATE)
    metrics = analyze(samples, SAMPLE_RATE, QUIET_SECONDS)
    print("\nResults:")
    for key, value in metrics.items():
        print(f"  {key}: {value}")
    for note in verdict(metrics):
        print(f"  -> {note}")
    print(f"\nRecording saved to {OUT} (local only). Playing it back...")
    sd.play(samples, SAMPLE_RATE)
    sd.wait()


if __name__ == "__main__":
    main()