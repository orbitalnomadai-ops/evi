"""Plays the same calm sentence in several male voices so you can pick one.

Usage:  python -m voice.voice_compare            (normal pace)
        python -m voice.voice_compare --scale 1.15   (15% slower)
Missing voices are downloaded first (needs internet; some are over 100 MB).
"""
import argparse
import subprocess
import sys

from core.config import ROOT, load_config
from voice.tts import Speaker

CANDIDATES = [
    "en_US-ryan-high",
    "en_US-john-medium",
    "en_US-bryce-medium",
    "en_GB-alan-medium",
    "en_GB-northern_english_male-medium",
]
SENTENCE = ("Good evening. I have opened notepad. Your processor is at fourteen "
            "percent and memory is at twenty two percent. Everything looks normal.")


def ensure_voice(voice_dir, name: str) -> bool:
    if (voice_dir / f"{name}.onnx").exists():
        return True
    print(f"  downloading {name} ...")
    result = subprocess.run([sys.executable, "-m", "piper.download_voices", name,
                             "--data-dir", str(voice_dir)])
    return result.returncode == 0 and (voice_dir / f"{name}.onnx").exists()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=float, default=None,
                    help="pace: 1.0 normal, 1.15 slower (default: tts_length_scale from config)")
    args = ap.parse_args()
    cfg = load_config()["voice"]
    scale = args.scale if args.scale is not None else cfg.get("tts_length_scale", 1.0)
    voice_dir = ROOT / cfg.get("tts_voice_dir", "data/voices")
    voice_dir.mkdir(parents=True, exist_ok=True)
    print(f"Pace: {scale}. Listen to each voice and note its number.\n")

    for i, name in enumerate(CANDIDATES, 1):
        print(f"[{i}] {name}")
        if not ensure_voice(voice_dir, name):
            print("  could not get this voice, skipping\n")
            continue
        try:
            speaker = Speaker(voice_dir, name, scale)
            audio, rate, took = speaker.synthesize(SENTENCE)
        except Exception as e:
            print(f"  failed: {e}\n")
            continue
        print(f"  {audio.size / rate:.1f} s of speech, made in {took:.2f} s")
        speaker.play(audio, rate)
        print()
    print("Tell me the number of the one you like. Settings to use: see the reply.")


if __name__ == "__main__":
    main()