"""Hear how EVI says the prayer names, and pick the best sound for each (2026-12-22).

    python -m voice.name_check --language en      # or fr, tr
    python -m voice.name_check --language fr --name maghrib

For each name it plays "It is time for <name>." several ways: 0 = Piper's own guess from the
spelling (before this change), 1 = the sound in the pack's [sounds] table (what EVI uses now),
2, 3 ... = other choices. Tell Claude the number you prefer per name, or copy that sound into
[sounds] in config/languages/<code>.toml yourself.
"""
from __future__ import annotations

import argparse
import time

from core.config import ROOT, load_config
from core.language import load_language

SENTENCE = {"en": "It is time for {name}.", "fr": "C'est l'heure de {name}.",
            "tr": "{name} vakti geldi."}
# Other sounds to compare (IPA). The first sound EVI uses comes from the pack.
CHOICES = {
    "en": {"fajr": ["fˈadʒəɾ", "fˈædʒɾ"], "dhuhr": ["ðˈʊhɾ", "zˈuhɾ", "dˈuhɾ"],
           "asr": ["ʕˈasˤɾ", "ˈɑːsəɾ"], "maghrib": ["mˈaʁɾib", "mˈaɡɾib"],
           "isha": ["ʕiʃˈaː", "ˈiːʃaː"]},
    "fr": {"fajr": ["fˈadʒəʁ", "fˈaʒʁ"], "dhohr": ["zˈɔʁ", "dˈɔʁ", "ðˈɔhʁ"],
           "asr": ["ʕˈasʁ", "ˈasəʁ"], "maghrib": ["mˈaɣʁib", "mˈaɡʁib"],
           "icha": ["ʕiʃˈaː", "iʃˈa"]},
    "tr": {},
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--language", default="en", choices=["en", "fr", "tr"])
    ap.add_argument("--name", help="only this prayer (as written in [sounds], e.g. maghrib)")
    args = ap.parse_args()
    from voice.assistant import load_speaker

    cfg = load_config()["voice"]
    lang = load_language(args.language)
    speaker = load_speaker(cfg, lang.tts_voice)
    if speaker is None:
        print("No voice could be loaded.")
        return
    print(f"Voice: {lang.tts_voice or cfg.get('tts_voice')}  (folder {ROOT / cfg.get('tts_voice_dir', 'data/voices')})\n")
    if args.language == "tr":
        print("Turkish uses the Turkish names (İmsak, Öğle, İkindi, Akşam, Yatsı); Piper's own guess:")
        names = list(lang.prayer["say"].values())
        for n in names:
            print(f"  {n}")
            speaker.play(*speaker.synthesize(SENTENCE["tr"].format(name=n))[:2])
            time.sleep(0.4)
        return
    for word, chosen in lang.sounds.items():
        if args.name and word != args.name.lower():
            continue
        shown = next((v for v in lang.prayer["say"].values() if v.lower() == word), word)
        print(shown)
        for i, sound in enumerate([None, chosen] + CHOICES[args.language].get(word, [])):
            text = SENTENCE[args.language].format(name=shown if sound is None else f"[[ {sound} ]]")
            label = "Piper's own guess (before)" if sound is None else sound + ("   <- now" if i == 1 else "")
            print(f"  {i}: {label}")
            speaker.play(*speaker.synthesize(text)[:2])
            time.sleep(0.5)
        print()


if __name__ == "__main__":
    main()
