"""Interactive speech-to-text check: speak a command, see the text and the timing."""
import time

import sounddevice as sd

from core.config import load_config
from voice.listen import SAMPLE_RATE, Endpointer, record_utterance
from voice.stt import Transcriber


def main() -> None:
    cfg = load_config()["voice"]
    print(f"Loading model '{cfg['stt_model']}' (the first run downloads it)...")
    t0 = time.monotonic()
    stt = Transcriber(cfg["stt_model"], cfg["language"])
    print(f"Model ready in {time.monotonic() - t0:.1f} s.\n")

    while True:
        choice = input("Press Enter, then speak a command (or type q to quit): ").strip().lower()
        if choice == "q":
            break
        ep = Endpointer(speech_db=cfg["speech_threshold_dbfs"])
        try:
            audio, reason = record_utterance(ep)
        except sd.PortAudioError as e:
            print(f"Could not open the microphone: {e}")
            return
        if audio.size == 0:
            print(f"  Heard nothing ({reason}). Try speaking sooner or louder.\n")
            continue
        seconds = audio.size / SAMPLE_RATE
        t1 = time.monotonic()
        text = stt.transcribe(audio)
        took = time.monotonic() - t1
        print(f"  Recorded {seconds:.1f} s ({reason}); transcribed in {took:.1f} s")
        print(f"  Text: {text!r}\n")


if __name__ == "__main__":
    main()