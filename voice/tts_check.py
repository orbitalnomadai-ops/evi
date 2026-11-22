"""Speech output check: speaks sample replies and reports how fast they are made."""
from core.config import ROOT, load_config
from voice.tts import Speaker

SAMPLES = [
    "EVI is ready.",
    "Opened notepad.",
    "CPU 14 percent, memory 22 percent, disk 51 percent.",
    "Opened notepad. CPU 56 percent, memory 22 percent, disk 51 percent. "
    "27 items in the documents folder.",
]


def main() -> None:
    cfg = load_config()["voice"]
    voice_dir = ROOT / cfg.get("tts_voice_dir", "data/voices")
    name = cfg.get("tts_voice", "en_US-lessac-medium")
    print(f"Loading voice '{name}'...")
    try:
        speaker = Speaker(voice_dir, name, cfg.get("tts_length_scale", 1.0))
    except FileNotFoundError as e:
        print(e)
        return
    for text in SAMPLES:
        audio, rate, took = speaker.synthesize(text)
        length = audio.size / rate
        print(f"\n  {text}\n  audio {length:.1f} s, made in {took:.2f} s "
              f"({took / max(length, 0.01):.2f} s of work per second of speech)")
        speaker.play(audio, rate)


if __name__ == "__main__":
    main()