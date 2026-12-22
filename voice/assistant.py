"""EVI voice assistant (prototype): wake word -> listen -> transcribe -> router or brain -> hub -> speak."""
import argparse
import threading
import time
from collections import deque

import httpx
import numpy as np
import sounddevice as sd

from core.config import ROOT, load_config
from core.language import available_languages, load_language
from core.hub_client import Hub
from voice.listen import (FRAME, SAMPLE_RATE, Endpointer, NoiseFloor, frame_dbfs, loudest_dbfs,
                          record_utterance)
from voice.mic_check import save_wav
from voice.stt import Transcriber
from voice.turn import Session, handle_text
from voice.wakeword_check import Debouncer
from voice.wake_model import resolve_wake_model, wake_label
from ui.status import Status, db_to_level, speech_levels
from voice.tts import (LEAD_SILENCE_SECONDS, open_sound_stream, sentence_spans,
                       speak_in_sentences, split_sentences)


BEEP_RATE = 16000


def beep_tone(freq: int = 880, ms: int = 150, rate: int = BEEP_RATE) -> np.ndarray:
    """A short sine tone with 10 ms fade in and out (no click), as 16-bit samples."""
    n = int(rate * ms / 1000)
    tone = 0.3 * np.sin(2 * np.pi * freq * np.arange(n) / rate)
    fade = min(n // 2, int(rate * 0.01))
    if fade:
        ramp = np.linspace(0.0, 1.0, fade)
        tone[:fade] *= ramp
        tone[-fade:] *= ramp[::-1]
    return (tone * 32767).astype(np.int16)


def beep(freq: int = 880, ms: int = 150) -> None:
    """Short tone meaning 'I'm listening'. Played like EVI's voice and waited for, so it has
    finished before the microphone opens. (winsound.Beep returned early: the follow-up beep was
    recorded 0.6 to 1 s after the microphone opened, 2026-12-14.)"""
    try:
        sd.play(beep_tone(freq, ms), BEEP_RATE)
        sd.wait()
    except Exception:
        pass


WAKE_KEEP_FRAMES = 32           # 2.6 s of sound before a wake-up, kept to explain false wake-ups


def wait_for_wake(model, debounce: Debouncer, device: int | None,
                  noise: NoiseFloor | None = None, status: Status | None = None):
    """Block until the wake word is heard, or the hotkey or the floating bar asks.
    Returns (detection score, the last 2.6 s of sound: what triggered it, command).
    command: None for the wake word, ('listen', '') or ('typed', text) from the hotkey or bar.
    noise: kept up to date with the room's background while waiting."""
    recent: deque = deque(maxlen=WAKE_KEEP_FRAMES)
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=FRAME, device=device) as stream:
        while True:
            audio, _ = stream.read(FRAME)
            frame = audio.ravel()
            recent.append(frame.copy())
            command = status.take_command() if status is not None else None
            if command is not None:
                return 0.0, np.concatenate(recent), command
            if noise is not None:
                noise.add(frame_dbfs(frame))
            scores = model.predict(frame)
            score = max(scores.values()) if scores else 0.0
            if debounce.check(score, time.monotonic()):
                return score, np.concatenate(recent), None


def start_prayer_clock(cfg: dict, status: Status, get_lang):
    """Prayer-time reminders in a background thread ([prayer] in evi.toml). None if off."""
    if not cfg.get("enabled", True):
        return None
    from core.prayer import METHODS
    from core.prayer_clock import PrayerClock
    from core.places import load_cities
    clock = PrayerClock(cfg)
    if not load_cities():
        print("  (prayer times: no city list yet; run python -m core.places import once)")
    if clock.place is None:
        print("  (prayer times: looking for your location; or say 'I am in' and your city)")
    else:
        print(f"  (prayer times: {clock.place.spoken()}, {METHODS[clock.method].name})")
    clock.start(status.announce, get_lang)
    return clock


def start_reminders(cfg: dict, status: Status, get_lang):
    """Reminders and timers in a background thread ([reminders] in evi.toml). None if off."""
    if not cfg.get("enabled", True):
        return None
    from core.reminders import Reminders
    store = Reminders(snooze_minutes=int(cfg.get("snooze_minutes", 10)))
    if store.items:
        print(f"  (reminders: {len(store.items)} waiting)")
    store.start(lambda text: status.announce(text, follow_up=True), get_lang)   # "snooze" may follow
    return store


def start_routines(cfg: dict, apps: list[str], status: Status, prayer, reminders, get_lang):
    """The owner's routines ([routines.<name>] in evi.toml); timed ones in a thread. None if
    there are none. Broken routines are refused with the reason printed."""
    from core.routines import Routines, load_routines
    found = load_routines(cfg, apps)
    if not found:
        return None
    routines = Routines(found, prayer=prayer, reminders=reminders)
    timed = [f"{r.name} {r.at[0]:02d}:{r.at[1]:02d} {r.days}" for r in found.values() if r.at]
    print(f"  (routines: {', '.join(found)}" + (f"; timed: {', '.join(timed)}" if timed else "")
          + ")")
    routines.start(lambda text, ask: status.announce(text, follow_up=ask), get_lang)
    status.routines = routines            # the bar's and tray's Routines menu
    return routines


def start_voice_check(voice_cfg: dict):
    """Speaker verification for "yes" and "Evi, resume" ([voice] speaker_check). None if off."""
    from voice.speaker import from_config
    check, why = from_config(voice_cfg)
    if check is None:
        print(f"  (voice check off: {why})")
    else:
        print(f"  (voice check on: yes and resume count only in your voice, threshold "
              f"{check.threshold:.2f})")
    return check


def voice_checker(check, audio, typed):
    """For handle_text: () -> (accepted, score) for this turn's sound, printed each time it is
    used so the threshold can be judged from real use. None when typed or the check is off."""
    if check is None or typed or audio is None or len(audio) == 0:
        return None

    def run():
        started = time.perf_counter()
        accepted, score = check.check(audio)
        print(f"  (voice check: {score:.2f}, {'yours' if accepted else 'not yours'}, "
              f"{1000 * (time.perf_counter() - started):.0f} ms)")
        return accepted, score
    return run


def start_hotkey(combo: str, on_press):
    """A Windows-wide hotkey: Ctrl+Alt+E listens ([voice] hotkey), Ctrl+Alt+S is the emergency
    stop ([voice] stop_hotkey). "" turns one off."""
    if not combo or not hasattr(__import__("ctypes"), "windll"):
        return None
    from ui.hotkey import Hotkey
    try:
        hotkey = Hotkey(combo, on_press)
    except ValueError as e:
        print(f"  (hotkey off: {e})")
        return None
    if not hotkey.start():
        print(f"  (hotkey off: {hotkey.error})")
        return None
    return hotkey


def load_speaker(voice_cfg: dict, voice_name: str | None = None):
    """Returns a Speaker, or None if speech is switched off or cannot start.
    voice_name: a Piper voice; None uses [voice] tts_voice from evi.toml."""
    if not voice_cfg.get("tts_enabled", True):
        return None
    from voice.tts import Speaker
    voice_dir = ROOT / voice_cfg.get("tts_voice_dir", "data/voices")
    try:
        return Speaker(voice_dir, voice_name or voice_cfg.get("tts_voice", "en_US-lessac-medium"),
                       voice_cfg.get("tts_length_scale", 1.0))
    except Exception as e:  # keep working as a text assistant
        print(f"  (spoken replies are off: {e})")
        return None


def load_speakers(voice_cfg: dict, packs: dict) -> dict:
    """One Speaker per language, loaded at start so switching is instant.
    A language whose own voice is missing uses the default voice, with a message saying so."""
    import copy
    default = load_speaker(voice_cfg)
    speakers = {}
    for code, pack in packs.items():
        speaker = load_speaker(voice_cfg, pack.tts_voice) if pack.tts_voice else None
        if pack.tts_voice and speaker is None and default is not None:
            print(f"  ({pack.name} uses the default voice until '{pack.tts_voice}' is downloaded)")
        if speaker is None and default is not None:
            speaker = copy.copy(default)        # same voice, this language's own [sounds]
        if speaker is not None:
            speaker.sounds = dict(pack.sounds)
        speakers[code] = speaker
    return speakers


def load_brain(cfg: dict, apps: list[str], folders: dict[str, str], lang=None, languages=None):
    """Returns a Brain with the model loaded, or None if the model cannot be used.
    EVI then works as before: exact commands only."""
    llm = cfg.get("llm")
    if not llm:
        print("  (no [llm] section in config: exact commands only)")
        return None
    from core.brain import Brain
    from core.hybrid import make_client
    from core.llm import LLMError, LLMTimeout
    client = make_client(llm)
    brain = Brain(client, apps, folders, cfg["voice"].get("max_commands", 3),
                  llm.get("max_history_messages", 12), lang, languages)
    if client.online is not None:
        print(f"  online model '{client.online.model}' (mode {client.mode}; "
              f"limit ${client.cap:.2f} a month)")
    else:
        from core.llm import has_claude_credentials
        if not has_claude_credentials():
            print("  (online model not set up: no ANTHROPIC_API_KEY in this window, so 'go online'"
                  " will not work)")
    t0 = time.monotonic()
    try:
        # loads the local model onto the graphics card now, not mid-chat (costs nothing online)
        Brain(client.local, apps, folders, lang=lang, languages=languages).respond("hello")
    except LLMTimeout as e:
        # Ollama is running but slow: the first load after the laptop starts took over 2 minutes
        # (2026-12-21). Keep the model; it is ready by the time it is needed.
        print(f"  (language model is still loading; it will answer once ready: {e})")
        return brain
    except LLMError as e:
        print(f"  (language model is off, exact commands only: {e})")
        return None
    print(f"  language model '{llm['model']}' ready ({time.monotonic() - t0:.1f} s)")
    return brain


SLOW_STT_SECONDS = 8.0         # --save-empty keeps clips that take longer than this to transcribe
FIRST_LISTEN_SECONDS = 4.0     # how long to wait for you to speak right after "Evi"


def main() -> None:
    ap = argparse.ArgumentParser(description="EVI voice prototype")
    ap.add_argument("--device", type=int, default=None, help="input device number")
    ap.add_argument("--no-llm", action="store_true",
                    help="exact commands only; do not use the language model")
    ap.add_argument("--save-empty", action="store_true",
                    help="save recordings with no words or ignored made-up words, and the sound that woke "
                         "EVI then, to data/wake_debug/")
    ap.add_argument("--bar", action="store_true",
                    help="show the floating bar (light, last lines, typing, stop button)")
    args = ap.parse_args()
    status = Status()            # what the floating bar shows; harmless without the bar
    if not args.bar:
        run(args, status)
        return
    import threading

    from ui.bar import run_bar   # PySide6 is only needed with --bar
    # The bar's window needs the main thread; the assistant listens and talks in a second one.
    worker = threading.Thread(target=run, args=(args, status), name="evi-assistant", daemon=True)
    worker.start()
    run_bar(status, load_config()["voice"].get("hotkey", ""), worker.is_alive)


def run(args, status: Status) -> None:
    """The assistant itself: wake word, listen, answer, speak. Updates status for the bar."""
    cfg = load_config()
    voice = cfg["voice"]
    apps = list(cfg["tools"]["open_app"]["allowed"].keys())
    folders = voice.get("folders", {})
    hub_url = cfg["hub"]["url"]
    max_commands = voice.get("max_commands", 3)
    end_silence = voice.get("end_silence_seconds", 1.2)
    conv_seconds = voice.get("conversation_seconds", 8.0)       # 0 switches conversation mode off
    settle = voice.get("conversation_settle_seconds", 0.4)      # let the speaker's echo die away
    max_turns = voice.get("conversation_max_turns", 10)         # then back to the wake word

    import openwakeword
    from openwakeword.model import Model

    openwakeword.utils.download_models()
    wake_args = {"wakeword_models": [resolve_wake_model(voice["wake_word_model"])],
                 "inference_framework": "onnx"}
    if voice.get("wake_vad_threshold", 0.0) > 0:
        wake_args["vad_threshold"] = voice["wake_vad_threshold"]
    wake = Model(**wake_args)
    debounce = Debouncer(voice["wake_threshold"])
    noise = NoiseFloor()                  # the room's background; raises the speech threshold
    noise_margin = voice.get("noise_margin_db", 10.0)
    start_frames = voice.get("speech_start_frames", 3)

    # Every pack in config/languages; "Evi, parle français" switches between them.
    packs = {code: load_language(code) for code in available_languages()}
    lang = packs[voice["language"]]               # the language EVI starts in

    def show_language() -> None:
        print(f"Language: {lang.name}" + ("" if lang.tools_allowed else " (chat only, no tools)"))

    show_language()
    print("Loading speech models...")
    # Whisper is always told the language; each language gets its own pack's hint.
    stt = Transcriber(voice["stt_model"], lang.whisper,
                      prompts={p.whisper: p.stt_hint(apps) for p in packs.values()})
    speakers = load_speakers(voice, packs)
    brain = None if args.no_llm else load_brain(cfg, apps, folders, lang, list(packs.values()))
    hybrid = getattr(brain, "hybrid", None)

    def show_status(**changes) -> None:
        """Keep the bar's language and online/offline tags current."""
        if hybrid is not None and hybrid.online is not None:
            changes.setdefault("online", hybrid.state != "offline" if hybrid.state else hybrid.mode != "local")
            changes.setdefault("model", hybrid.model_name if hybrid.state else hybrid.online.model)
        status.set(language=lang.code.upper(), **changes)

    cut_voice = threading.Event()            # set: the voice stops now, the rest is skipped

    def stop_voice() -> None:
        cut_voice.set()
        sd.stop()

    status.stop_speaking = stop_voice        # the bar's stop button cuts EVI's voice off
    hotkey = start_hotkey(voice.get("hotkey", "ctrl+alt+e"), status.ask_listen)
    session = None                           # set below, once the hub connection exists

    # Made once, now: creating an httpx client takes about 1.8 s on the owner's laptop (it loads
    # the certificate store), which delayed the hub's stop by that much (measured 2026-12-21).
    stop_client = httpx.Client(timeout=5)

    def emergency_stop() -> None:
        """Ctrl+Alt+S or the bar's menu: runs in the hotkey's own thread, so it works even
        while EVI speaks or thinks. Stops the voice, the hub, and anything waiting for a yes."""
        stop_voice()
        if session is not None:
            session.clear()
        try:
            Hub(stop_client, hub_url).stop()        # its own client: safe from this thread
            print("\n  (EMERGENCY STOP: no action runs until you say 'Evi, resume')")
        except httpx.HTTPError as e:
            print(f"\n  (emergency stop: the hub is not reachable, so nothing can run: {e})")
        status.set(stopped=True, state="idle")

    status.emergency_stop = emergency_stop
    stop_hotkey = start_hotkey(voice.get("stop_hotkey", "ctrl+alt+s"), emergency_stop)

    def say(text: str, t0: float | None = None) -> None:
        """Speak in the current language's voice. If t0 is given, report the wait."""
        speaker = speakers.get(lang.code)
        if speaker is None:
            return
        sentences = split_sentences(text)
        spans = sentence_spans(sentences)
        cut_voice.clear()

        def started(i: int, audio, rate: int) -> None:
            levels = speech_levels(audio, int(rate * 0.08))
            if i == 0:
                if t0 is not None:
                    waited = time.monotonic() - t0 + end_silence
                    print(f"  (voice ready: first of {len(sentences)} sentence(s); reply starts "
                          f"about {waited:.1f} s after you stopped speaking)")
                status.speaking(levels, LEAD_SILENCE_SECONDS, spans[i])
            else:
                status.speaking_more(levels, spans[i])

        speak_in_sentences(sentences, speaker.synthesize, open_sound_stream, cut_voice, started)

    prayer = start_prayer_clock(cfg.get("prayer", {}), status, lambda: lang)
    reminders = start_reminders(cfg.get("reminders", {}), status, lambda: lang)
    voice_check = start_voice_check(voice)
    routines = start_routines(cfg.get("routines", {}), apps, status, prayer, reminders,
                              lambda: lang)

    print(f"Ready. Say '{wake_label(voice['wake_word_model'])}'"
          + (f" or press {hotkey.combo}" if hotkey else "")
          + ", wait for the beep, then speak."
          + (f" Emergency stop: {stop_hotkey.combo} or 'Evi, stop'." if stop_hotkey else "")
          + " Ctrl+C quits.\n")
    show_status(state="idle")
    say(lang.reply("ready"))
    with httpx.Client(timeout=10) as client:
        hub = Hub(client, hub_url)
        session = Session(hub)               # yes/no and typed PIN between turns
        send = hub.request
        try:
            if hub.state().get("stopped"):
                print("  (EVI is stopped since an earlier emergency stop: say 'Evi, resume')")
                show_status(stopped=True)
                say(lang.reply("is_stopped"))
        except httpx.HTTPError:
            print("  (the hub is not running yet: start it with python -m core.run)")

        def save_debug(kind: str, audio, stamp: str) -> None:
            """--save-empty: keep a recording in data/wake_debug/ (git-ignored) to listen to."""
            if args.save_empty and audio.size:
                path = ROOT / "data" / "wake_debug" / f"{kind}_{stamp}.wav"
                save_wav(path, audio, SAMPLE_RATE)
                print(f"  (saved {path.relative_to(ROOT)})")

        try:
            while True:
                score, trigger, command = wait_for_wake(wake, debounce, args.device, noise, status)
                stamp = time.strftime("%Y%m%d_%H%M%S")    # names this wake-up's debug files
                wake.reset()                      # forget the audio that triggered us
                typed = ""
                follow_up = False
                if command is not None and command[0] == "announce":   # prayer time, reminder
                    print(f"  EVI: {command[1]}")
                    show_status(said=command[1])
                    beep(1046, 120)               # a short chime first, so it is noticed
                    say(command[1])
                    show_status(state="idle")
                    if not (len(command) > 2 and command[2]) or conv_seconds <= 0:
                        continue
                    follow_up = True              # a reminder: "snooze" needs no wake word
                    time.sleep(settle)
                    beep(660, 80)
                    print(f"  (listening for a follow-up for {conv_seconds:.0f} s...)")
                if follow_up:
                    pass
                elif command is None:
                    print(f"  (wake word heard at {time.strftime('%H:%M:%S')}, score {score:.2f})")
                elif command[0] == "listen":
                    print(f"  ({hotkey.combo if hotkey else 'bar'}: listening)")
                else:
                    typed = command[1]
                    print("  You typed your PIN (hidden)" if session.secret
                          else f"  You typed: {typed!r}")
                if not typed and not follow_up:
                    beep()
                turns = 1 if follow_up else 0         # after a reminder: as a follow-up turn
                while True:                       # one conversation: several turns, one wake word
                    endpointer = Endpointer(
                        speech_db=voice["speech_threshold_dbfs"],
                        silence_seconds=end_silence,
                        max_seconds=voice.get("max_command_seconds", 30.0),
                        start_timeout=FIRST_LISTEN_SECONDS if turns == 0 else conv_seconds,
                        start_frames=start_frames, noise=noise, noise_margin_db=noise_margin,
                    )
                    heard: list = []
                    if typed:                     # a sentence typed into the bar: no recording
                        audio, reason = np.zeros(0, dtype=np.int16), "typed"
                    else:
                        show_status(state="listening")
                        audio, reason = record_utterance(
                            endpointer, args.device, heard,
                            on_level=lambda db: status.set_level(db_to_level(db)))
                    if endpointer.speech_db > endpointer.base_db:
                        print(f"  (noisy room: background {noise.level():.0f} dBFS, speech counted "
                              f"from {endpointer.speech_db:.0f} dBFS)")
                    if audio.size == 0 and not typed:
                        if turns == 0:
                            # quiet speech, or a false wake-up? the loudest sound tells which
                            print(f"  (heard nothing: {reason}; loudest sound after the beep "
                                  f"{endpointer.loudest_db:.0f} dBFS, speech counted from "
                                  f"{endpointer.speech_db:.0f} dBFS)")
                            save_debug("wake", trigger, stamp)         # what woke EVI
                            if heard:
                                save_debug("nothing", np.concatenate(heard), stamp)
                        else:
                            print("  (no follow-up heard: conversation over)")
                        break
                    if reason == "max_length":
                        print("  (reached the maximum recording length; "
                              "anything after that was not heard)")
                    t0 = time.monotonic()
                    show_status(state="thinking")
                    secret = bool(typed) and session.secret     # a PIN: never shown
                    if typed:
                        text, stt_seconds = typed, 0.0
                    else:
                        text = stt.transcribe_detail(audio, lang.whisper)[0]
                        stt_seconds = time.monotonic() - t0
                        print(f"  You said: {text!r}  (speech-to-text {stt_seconds:.1f} s)")
                    show_status(heard="\u2022" * 4 if secret else text)
                    if stt_seconds > SLOW_STT_SECONDS:   # 23 s once (2026-12-21): keep it to measure
                        save_debug("slow", audio, stamp)
                    if not text.strip() and not typed:   # noise, or speech Whisper missed?
                        print(f"  (recorded {audio.size / SAMPLE_RATE:.1f} s, loudest "
                              f"{loudest_dbfs(audio):.0f} dBFS, speech starts at "
                              f"{endpointer.speech_db:.0f} dBFS; Whisper found no words)")
                        save_debug("empty", audio, stamp)
                        if turns == 0:
                            save_debug("wake", trigger, stamp)

                    turn = handle_text(text, apps, folders, max_commands, send, brain, lang,
                                       packs, session, typed=bool(typed), prayer=prayer,
                                       reminders=reminders, routines=routines,
                                       voice_ok=voice_checker(voice_check, audio, typed))
                    text = ""                     # a PIN must not linger
                    if turn.hub_stopped is not None:
                        show_status(stopped=turn.hub_stopped)
                    show_status(secret=session.secret)   # the bar hides typing while a PIN is due
                    if turn.source == "ignored":
                        save_debug("ignored", audio, stamp)
                        if turns == 0:
                            save_debug("wake", trigger, stamp)
                    for line in turn.lines:
                        print(f"  {line}" if line.startswith("(") else f"  EVI: {line}")
                    print(f"  (answered by {turn.source}; "
                          f"{time.monotonic() - t0:.1f} s after speech-to-text began)\n")
                    if turn.switch_to:            # before speaking: the reply is in the new voice
                        lang = packs[turn.switch_to]
                        if brain is not None:
                            brain.lang = lang     # the model now replies in this language
                        show_language()
                    show_status(said=turn.spoken)
                    if turn.spoken:
                        say(turn.spoken, None if typed else t0)
                    if turn.then is not None:     # a routine: its actions after its words
                        show_status(state="thinking")
                        more, printed = turn.then()
                        for line in printed:
                            print(f"  {line}")
                        if more:
                            print(f"  EVI: {more}")
                            show_status(said=more)
                            say(more)
                    show_status(state="idle")
                    turns += 1
                    typed = ""                    # after a typed sentence, follow-ups are spoken
                    if turn.ends_conversation or conv_seconds <= 0 or turns >= max_turns:
                        break
                    time.sleep(settle)            # the microphone was closed while we spoke
                    beep(660, 80)                 # softer tone: still listening, no wake word needed
                    print(f"  (listening for a follow-up for {conv_seconds:.0f} s...)")
                if session.current() == "confirm":
                    session.cancel()              # no yes heard: the waiting action is not done
                if brain is not None:
                    brain.forget()                # a new conversation starts with a clean memory
                wake.reset()                      # ignore echo of our own voice
                show_status(state="idle")
                print("  (waiting for the wake word)\n")
        except KeyboardInterrupt:
            print("\nStopped.")
        except sd.PortAudioError as e:
            print(f"Audio problem: {e}")
        finally:
            if hotkey:
                hotkey.stop()
            if stop_hotkey:
                stop_hotkey.stop()


if __name__ == "__main__":
    main()