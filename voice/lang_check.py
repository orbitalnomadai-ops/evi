"""Language check: how well does Whisper handle English, French, Turkish, Arabic?"""
import time

from core.config import load_config
from voice.listen import Endpointer, record_utterance
from voice.stt import Transcriber

# Say these, or an equivalent in your own words. Press s to skip a language you don't use.
PHRASES = {
    "en": ["Open Notepad.", "Show me the system stats."],
    "fr": ["Ouvre le Bloc-notes.", "Quelle heure est-il ?"],
    "tr": ["Not Defteri'ni aç.", "Saat kaç?"],
    "ar": ["افتح المفكرة.", "كم الساعة الآن؟"],
}


def main() -> None:
    cfg = load_config()["voice"]
    print(f"Loading model '{cfg['stt_model']}'...")
    stt = Transcriber(cfg["stt_model"], "auto")  # no vocabulary hint in this test
    wanted = tuple(PHRASES)

    for lang, phrases in PHRASES.items():
        for phrase in phrases:
            ans = input(f"\n[{lang}] Press Enter, then say: {phrase}   (s skip, q quit) ").strip().lower()
            if ans == "q":
                return
            if ans == "s":
                continue
            audio, reason = record_utterance(
                Endpointer(speech_db=cfg["speech_threshold_dbfs"]))
            if audio.size == 0:
                print(f"  heard nothing ({reason})")
                continue

            t0 = time.monotonic()
            auto = stt.transcribe_detailed(audio, None)
            t1 = time.monotonic()
            forced = stt.transcribe_detailed(audio, lang)
            t2 = time.monotonic()

            print(f"  AUTO   -> detected '{auto.language}' ({auto.probability:.2f}), "
                  f"{t1 - t0:.1f} s: {auto.text!r}")
            if auto.all_probs:
                ours = {k: round(v, 2) for k, v in auto.all_probs.items() if k in wanted}
                print(f"            among our 4 languages: {ours}")
            print(f"  FORCED -> '{lang}', {t2 - t1:.1f} s: {forced.text!r}")


if __name__ == "__main__":
    main()