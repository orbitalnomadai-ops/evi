"""EVI voice assistant (prototype): wake word -> listen -> transcribe -> hub -> speak."""
import argparse
import time

import httpx
import sounddevice as sd

from core.auth import get_or_create_token
from core.config import ROOT, load_config
from voice.commands import describe, describe_spoken, parse_many
from voice.listen import FRAME, SAMPLE_RATE, Endpointer, record_utterance
from voice.stt import Transcriber
from voice.wakeword_check import Debouncer
from voice.wake_model import resolve_wake_model, wake_label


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


def load_speaker(voice_cfg: dict):
    """Returns a Speaker, or None if speech is switched off or cannot start."""
    if not voice_cfg.get("tts_enabled", True):
        return None
    from voice.tts import Speaker
    voice_dir = ROOT / voice_cfg.get("tts_voice_dir", "data/voices")
    try:
        return Speaker(voice_dir, voice_cfg.get("tts_voice", "en_US-lessac-medium"),
                       voice_cfg.get("tts_length_scale", 1.0))
    except Exception as e:  # keep working as a text assistant
        print(f"  (spoken replies are off: {e})")
        return None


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
    end_silence = voice.get("end_silence_seconds", 1.2)

    import openwakeword
    from openwakeword.model import Model

    openwakeword.utils.download_models()
    wake_args = {"wakeword_models": [resolve_wake_model(voice["wake_word_model"])],
                 "inference_framework": "onnx"}
    if voice.get("wake_vad_threshold", 0.0) > 0:
        wake_args["vad_threshold"] = voice["wake_vad_threshold"]
    wake = Model(**wake_args)
    debounce = Debouncer(voice["wake_threshold"])

    hint = ("Computer commands: open " + ", open ".join(apps)
            + ", system stats, list project folder, list documents folder.")
    print("Loading speech models...")
    stt = Transcriber(voice["stt_model"], voice["language"], initial_prompt=hint)
    speaker = load_speaker(voice)

    def say(text: str, t0: float | None = None) -> None:
        """Speak. If t0 is given, report how long you waited for the voice."""
        if speaker is None:
            return
        audio, rate, synth = speaker.synthesize(text)
        if t0 is not None:
            waited = time.monotonic() - t0 + end_silence
            print(f"  (voice ready: {synth:.1f} s to synthesize; reply starts about "
                  f"{waited:.1f} s after you stopped speaking)")
        speaker.play(audio, rate)

    print(f"Ready. Say '{wake_label(voice['wake_word_model'])}', wait for the beep, "
          "then speak. Ctrl+C quits.\n")
    say("EVI is ready.")
    with httpx.Client(timeout=10) as client:
        try:
            while True:
                wait_for_wake(wake, debounce, args.device)
                wake.reset()                      # forget the audio that triggered us
                beep()
                endpointer = Endpointer(
                    speech_db=voice["speech_threshold_dbfs"],
                    silence_seconds=end_silence,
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
                print(f"  You said: {text!r}  (speech-to-text {time.monotonic() - t0:.1f} s)")

                requests = parse_many(text, apps, folders, max_commands)
                if not requests:
                    print("  EVI: I did not understand that command.\n")
                    say("Sorry, I did not understand that.", t0)
                    wake.reset()
                    continue

                spoken: list[str] = []
                for request in requests:
                    try:
                        response = send_to_hub(client, hub_url, request)
                    except httpx.HTTPError as e:
                        print(f"  EVI: The hub is not reachable ({e}). "
                              "Start it with: python -m core.run")
                        spoken.append("The hub is not running.")
                        break
                    print(f"  EVI: {describe(response)}")
                    spoken.append(describe_spoken(response, folders))
                print(f"  (actions done {time.monotonic() - t0:.1f} s after speech-to-text began)\n")
                say(" ".join(spoken), t0)
                wake.reset()                      # ignore echo of our own voice
        except KeyboardInterrupt:
            print("\nStopped.")
        except sd.PortAudioError as e:
            print(f"Audio problem: {e}")


if __name__ == "__main__":
    main()