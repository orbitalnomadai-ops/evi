"""Plays the same calm sentence in several male voices so you can pick one.

Usage:  python -m voice.voice_compare                    (English, normal pace)
        python -m voice.voice_compare --scale 1.15       (15% slower)
        python -m voice.voice_compare --language fr      (French voices)
        python -m voice.voice_compare --language tr      (Turkish voices)
Missing voices are downloaded first (needs internet; about 30 to 120 MB each).
The chosen voice goes in that language's pack: tts_voice in config/languages/<code>.toml
(English uses tts_voice in config/evi.toml).
"""
import argparse
import subprocess
import sys

from core.config import ROOT, load_config
from voice.tts import Speaker

CANDIDATES = {
    "en": ["en_US-ryan-high", "en_US-john-medium", "en_US-bryce-medium", "en_GB-alan-medium",
           "en_GB-northern_english_male-medium"],
    # Piper's French male voices (siwis is female; mls and upmc mix several speakers).
    "fr": ["fr_FR-tom-medium", "fr_FR-gilles-low"],
    # The only Turkish voice Piper offers (2026-12-14).
    "tr": ["tr_TR-dfki-medium"],
}
SENTENCES = {
    "en": ("Good evening. I have opened notepad. Your processor is at fourteen "
           "percent and memory is at twenty two percent. Everything looks normal."),
    "fr": ("Bonsoir. J'ai ouvert le bloc-notes. Votre processeur est à quatorze pour cent "
           "et la mémoire à vingt-deux pour cent. Tout semble normal."),
    "tr": ("İyi akşamlar. Not defterini açtım. İşlemciniz yüzde on dört, bellek yüzde "
           "yirmi iki seviyesinde. Her şey normal görünüyor."),
}


def ensure_voice(voice_dir, name: str) -> bool:
    if (voice_dir / f"{name}.onnx").exists():
        return True
    print(f"  downloading {name} ...")
    result = subprocess.run([sys.executable, "-m", "piper.download_voices", name,
                             "--data-dir", str(voice_dir)])
    return result.returncode == 0 and (voice_dir / f"{name}.onnx").exists()


def main() -> None:
    try:                                     # so French and Turkish letters can be printed
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=float, default=None,
                    help="pace: 1.0 normal, 1.15 slower (default: tts_length_scale from config)")
    ap.add_argument("--language", default="en", choices=sorted(CANDIDATES),
                    help="which language's voices to compare (default: en)")
    args = ap.parse_args()
    cfg = load_config()["voice"]
    scale = args.scale if args.scale is not None else cfg.get("tts_length_scale", 1.0)
    voice_dir = ROOT / cfg.get("tts_voice_dir", "data/voices")
    voice_dir.mkdir(parents=True, exist_ok=True)
    print(f"Language: {args.language}. Pace: {scale}. Listen to each voice and note its number.\n")

    for i, name in enumerate(CANDIDATES[args.language], 1):
        print(f"[{i}] {name}")
        if not ensure_voice(voice_dir, name):
            print("  could not get this voice, skipping\n")
            continue
        try:
            speaker = Speaker(voice_dir, name, scale)
            audio, rate, took = speaker.synthesize(SENTENCES[args.language])
        except Exception as e:
            print(f"  failed: {e}\n")
            continue
        print(f"  {audio.size / rate:.1f} s of speech, made in {took:.2f} s")
        speaker.play(audio, rate)
        print()
    print("Tell me the number of the one you like. Settings to use: see the reply.")


if __name__ == "__main__":
    main()
