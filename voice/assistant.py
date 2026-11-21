"""EVI voice assistant (prototype): wake word -> listen -> transcribe -> hub."""
import argparse
import time

import httpx
import sounddevice as sd

from core.auth import get_or_create_token
from core.config import load_config
from voice.commands import describe, parse_many
from voice.listen import FRAME, SAMPLE_RATE, Endpointer, record_utterance
from voice.stt import Transcriber
from voice.wakeword_check import Debouncer


def beep() -> None:
    """Short tone meaning 'I'm listening'. Windows only; skipped elsewhere."""
    try:
        import winsound
        winsound.Beep(880, 150)
    except Exception:
        pass


def wait_for_wake(model, debounce: Debouncer, device: int | None) -> float:
    """Block until the wake word is heard. Returns the detection score."""
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=FRAME, device=device) as stream:
        while True:
            audio, _ = stream.read(FRAME)
            scores = model.predict(audio.ravel())
            score = max(scores.values()) if scores else 0.0
            if debounce.check(score, time.monotonic()):
                return score


def send_to_hub(client: httpx.Client, url: str, request: dict) -> dict:
    token = get_or_create_token()
    r = client.post(f"{url}/actions/request", json=request,
                    headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()


def main() -> None:
    ap = argparse.ArgumentParser(description="EVI voice prototype")
    ap.add_argument("--device", type=int, default=None, help="input device number")
    args = ap.parse_args()

    cfg = load_config()
    voice = cfg["voice"]
    apps = list(cfg["tools"]["open_app"]["allowed"].keys())
    folders = voice.get("folders", {})
    hub_url = cfg["hub"]["url"]
    max_commands = voice.get("max_commands", 3)

    import openwakeword
    from openwakeword.model import Model

    openwakeword.utils.download_models()
    wake = Model(wakeword_models=[voice["wake_word_model"]], inference_framework="onnx")
    debounce = Debouncer(voice["wake_threshold"])

    hint = ("Computer commands: open " + ", open ".join(apps)
            + ", system stats, list project folder, list documents folder.")
    print("Loading speech model...")
    stt = Transcriber(voice["stt_model"], voice["language"], initial_prompt=hint)

    print(f"Ready. Say '{voice['wake_word_model'].replace('_', ' ')}', wait for the beep, "
          "then speak. Ctrl+C quits.\n")
    with httpx.Client(timeout=10) as client:
        try:
            while True:
                wait_for_wake(wake, debounce, args.device)
                wake.reset()                      # forget the audio that triggered us
                beep()
                endpointer = Endpointer(
                    speech_db=voice["speech_threshold_dbfs"],
                    silence_seconds=voice.get("end_silence_seconds", 1.2),
                    max_seconds=voice.get("max_command_seconds", 30.0),
                )
                audio, reason = record_utterance(endpointer, args.device)
                if audio.size == 0:
                    print(f"  (heard nothing: {reason})")
                    continue
                if reason == "max_length":
                    print("  (reached the maximum recording length; "
                          "anything after that was not heard)")
                t0 = time.monotonic()
                text = stt.transcribe(audio)
                t1 = time.monotonic()
                print(f"  You said: {text!r}  (speech-to-text {t1 - t0:.1f} s)")

                requests = parse_many(text, apps, folders, max_commands)
                if not requests:
                    print("  EVI: I did not understand that command.\n")
                    continue
                for request in requests:
                    try:
                        reply = describe(send_to_hub(client, hub_url, request))
                    except httpx.HTTPError as e:
                        print(f"  EVI: The hub is not reachable ({e}). "
                              "Start it with: python -m core.run")
                        break
                    print(f"  EVI: {reply}")
                print(f"  (total after speech {time.monotonic() - t0:.1f} s)\n")
        except KeyboardInterrupt:
            print("\nStopped.")
        except sd.PortAudioError as e:
            print(f"Microphone problem: {e}")


if __name__ == "__main__":
    main()