"""Compare speech-to-text models on YOUR voice, so you choose with numbers.

  python -m voice.stt_compare --models small small.en distil-medium.en
  python -m voice.stt_compare --reuse --models medium.en     # same recordings, another model
  python -m voice.stt_compare --reuse --models small --no-hint
  python -m voice.stt_compare --reuse --models small --hint-words halal haram Turkey Istanbul

Other languages (English recordings are kept as they are). In use: en, fr, tr; Arabic is set aside.
  python -m voice.stt_compare --languages fr tr --models small     # records, then scores
  python -m voice.stt_compare --reuse --languages en fr tr --models small medium large-v3-turbo
  python -m voice.stt_compare --reuse --languages en fr tr --detect --models small

Without --detect each recording is transcribed in its own language (the best case).
With --detect Whisper must guess the language itself, choosing only from en, fr, tr:
this is how the assistant would work, and the summary shows how often it guessed right.

First run for a language: its sentences are shown one at a time. Press Enter, then say
the sentence. Recordings are saved in data/stt_samples, so every model hears the same audio.
Models are downloaded automatically the first time they are used.
Each language gets the vocabulary hint from its own pack (config/languages/<code>.toml).
"""
import argparse
import re
import statistics
import sys
import time
import unicodedata
import wave

import numpy as np

from core.config import DATA_DIR, load_config

SAMPLE_DIR = DATA_DIR / "stt_samples"

SENTENCES = [
    "What is the capital of Turkey?",
    "Open notepad.",
    "How is my computer doing?",
    "List my documents folder.",
    "What is the capital of France?",
    "Tell me a short joke.",
    "What is the weather like in Istanbul?",
    "Open notepad and the calculator, then show me the system stats.",
    "Is this food halal?",
    "Thanks, that is all for now.",
]

# (sentence, English meaning). The meaning is printed too, in case the console
# cannot show the letters (Arabic often looks broken in PowerShell).
OTHER_SENTENCES = {
    "tr": [
        ("Türkiye'nin başkenti neresi?", "What is the capital of Turkey?"),
        ("Hesap makinesini aç.", "Open the calculator."),
        ("Bilgisayarım nasıl çalışıyor?", "How is my computer doing?"),
        ("Belgeler klasörünü listele.", "List the documents folder."),
        ("Bu yemek helal mi?", "Is this food halal?"),
        ("Teşekkürler, şimdilik bu kadar.", "Thanks, that is all for now."),
    ],
    "fr": [
        ("Quelle est la capitale de la Turquie ?", "What is the capital of Turkey?"),
        ("Ouvre la calculatrice.", "Open the calculator."),
        ("Comment va mon ordinateur ?", "How is my computer doing?"),
        ("Affiche le dossier documents.", "Show the documents folder."),
        ("Est-ce que ce plat est halal ?", "Is this dish halal?"),
        ("Merci, c'est tout pour le moment.", "Thanks, that is all for now."),
    ],
    "ar": [
        ("ما هي عاصمة تركيا؟", "ma hiya asimat Turkiya? = What is the capital of Turkey?"),
        ("افتح الآلة الحاسبة.", "iftah al-ala al-hasiba = Open the calculator."),
        ("كيف حال حاسوبي؟", "kayfa hal hasubi? = How is my computer doing?"),
        ("اعرض مجلد المستندات.", "i'rid mujallad al-mustanadat = Show the documents folder."),
        ("هل هذا الطعام حلال؟", "hal hadha at-ta'am halal? = Is this food halal?"),
        ("شكرا، هذا كل شيء الآن.", "shukran, hadha kull shay' al-an = Thanks, that is all for now."),
    ],
}

LANGUAGES = ["en", "fr", "tr"]   # in use now; "ar" is kept above for later (owner's choice)


def sentences_for(lang: str) -> list[tuple[str, str]]:
    """(sentence, meaning) pairs for one language."""
    if lang == "en":
        return [(s, s) for s in SENTENCES]
    return OTHER_SENTENCES[lang]


def sample_path(lang: str, i: int):
    """English keeps its original file names, so old recordings still work."""
    return SAMPLE_DIR / (f"sample_{i:02d}.wav" if lang == "en" else f"{lang}_{i:02d}.wav")


# Arabic letters that are often written either way; both count as the same word.
ARABIC_FOLD = str.maketrans({"ى": "ي", "ة": "ه", "ـ": ""})


def normalize(text: str) -> list[str]:
    """Words only, so punctuation, capitals and accent marks do not count as errors.

    Accents are removed (é = e, Arabic short-vowel marks dropped) and apostrophes
    join words (Türkiye'nin = türkiyenin, c'est = cest)."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")   # drop accent marks
    text = text.translate(ARABIC_FOLD).casefold().replace("ı", "i")   # same as EVI's fold()
    text = text.replace("'", "").replace("’", "")
    return re.findall(r"[^\W_]+", text)


def word_errors(reference: str, heard: str) -> tuple[int, int]:
    """(word errors, reference word count): substitutions + insertions + deletions."""
    ref, hyp = normalize(reference), normalize(heard)
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i]
        for j, h in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h)))
        prev = cur
    return prev[-1], len(ref)


def build_hint(apps, extra_words=None, no_hint: bool = False, language: str = "en") -> str:
    """The vocabulary hint Whisper reads before each clip ('' means no hint).

    The base text comes from that language's pack, the same as voice/assistant.py
    uses, so results carry over."""
    from core.language import load_language
    if no_hint:
        return ""
    hint = load_language(language).stt_hint(apps)
    if extra_words:
        hint += " Words: " + ", ".join(extra_words) + "."
    return hint


def save_wav(path, audio: np.ndarray, rate: int = 16000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(audio.astype(np.int16).tobytes())


def load_wav(path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def record_samples(lang: str, device, speech_db: float) -> None:
    from voice.listen import Endpointer, record_utterance
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    pairs = sentences_for(lang)
    print(f"\n--- Recording language: {lang} ---")
    for i, (sentence, meaning) in enumerate(pairs, 1):
        extra = "" if meaning == sentence else f"\n          ({meaning})"
        input(f"\n[{lang} {i}/{len(pairs)}] Press Enter, then say:   {sentence}{extra}   ")
        time.sleep(0.3)
        audio, reason = record_utterance(
            Endpointer(speech_db=speech_db, silence_seconds=1.5, max_seconds=15.0,
                       start_timeout=6.0), device)
        if audio.size == 0:
            print(f"  nothing heard ({reason}); this sentence is skipped")
            continue
        save_wav(sample_path(lang, i), audio)
        print(f"  saved {audio.size / 16000:.1f} s")


def load_samples(languages) -> list[tuple[str, str, np.ndarray]]:
    """(language, sentence, audio) for every saved recording of these languages."""
    samples = []
    for lang in languages:
        for i, (sentence, _meaning) in enumerate(sentences_for(lang), 1):
            path = sample_path(lang, i)
            if path.exists():
                samples.append((lang, sentence, load_wav(path)))
    return samples


def evaluate(model: str, samples, prompts: dict[str, str], detect: bool, beam_size: int = 5) -> dict:
    from voice.stt import Transcriber
    stt = Transcriber(model, "auto", allowed_languages=LANGUAGES, prompts=prompts,
                      beam_size=beam_size)
    model = model if beam_size == 5 else f"{model} beam {beam_size}"
    stt.transcribe_detail(samples[0][2], samples[0][0])      # warm-up, not counted
    per_lang: dict[str, dict] = {}
    times = []
    print(f"\n== {model}" + ("   (language detected by Whisper)" if detect else ""))
    for lang, reference, audio in samples:
        t0 = time.monotonic()
        heard, got_lang, prob = stt.transcribe_detail(audio, None if detect else lang)
        times.append(time.monotonic() - t0)
        e, n = word_errors(reference, heard)
        s = per_lang.setdefault(lang, {"errors": 0, "words": 0, "right_lang": 0, "count": 0})
        s["errors"] += e
        s["words"] += n
        s["count"] += 1
        s["right_lang"] += got_lang == lang
        lang_note = ""
        if detect:
            lang_note = f"[{got_lang} {prob:.2f}{'' if got_lang == lang else ' WRONG'}] "
        print(f"  {lang} {'ok   ' if e == 0 else f'{e} err'} {lang_note}{heard!r}" +
              ("" if e == 0 else f"   (said: {reference!r})"))
    total_e = sum(s["errors"] for s in per_lang.values())
    total_n = sum(s["words"] for s in per_lang.values())
    return {"model": model, "wer": total_e / max(total_n, 1), "per_lang": per_lang,
            "median": statistics.median(times), "worst": max(times)}


def print_summary(results, detect: bool) -> None:
    print("\nSummary (lower word error is better; time is per sentence):")
    for r in sorted(results, key=lambda r: r["wer"]):
        langs = "  ".join(f"{lang} {s['errors'] / max(s['words'], 1) * 100:4.1f}%"
                          for lang, s in r["per_lang"].items())
        print(f"  {r['model']:<18} all {r['wer'] * 100:4.1f}%   ({langs})   "
              f"median {r['median']:.1f} s   worst {r['worst']:.1f} s")
        if detect:
            right = "  ".join(f"{lang} {s['right_lang']}/{s['count']}"
                              for lang, s in r["per_lang"].items())
            print(f"  {'':<18} language guessed right: {right}")


def main() -> None:
    try:                                     # so Turkish and Arabic letters can be printed
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--languages", nargs="+", default=["en"], choices=LANGUAGES,
                    help="which recordings to use (default: en)")
    ap.add_argument("--detect", action="store_true",
                    help="let Whisper guess the language (choosing from en, fr, tr)")
    ap.add_argument("--reuse", action="store_true", help="use the saved recordings")
    ap.add_argument("--beam-sizes", nargs="+", type=int, default=[5],
                    help="Whisper beam sizes to compare (5 is today's; 1 is fastest)")
    ap.add_argument("--device", type=int, default=None, help="input device number")
    hints = ap.add_mutually_exclusive_group()
    hints.add_argument("--no-hint", action="store_true", help="give Whisper no vocabulary hint")
    hints.add_argument("--hint-words", nargs="+", default=None,
                       help="extra words appended to the hint, e.g. halal Istanbul")
    args = ap.parse_args()

    cfg = load_config()
    voice = cfg["voice"]
    if not args.reuse:
        for lang in args.languages:
            record_samples(lang, args.device, voice["speech_threshold_dbfs"])
    samples = load_samples(args.languages)
    missing = [lang for lang in args.languages if not any(s[0] == lang for s in samples)]
    if missing:
        print(f"No recordings for: {', '.join(missing)}. Run once without --reuse for them.")
    if not samples:
        return

    apps = list(cfg["tools"]["open_app"]["allowed"].keys())
    # each language gets the hint from its own pack (config/languages/<code>.toml)
    prompts = {lang: build_hint(apps, args.hint_words, args.no_hint, lang) for lang in args.languages}
    prompts = {lang: hint for lang, hint in prompts.items() if hint}
    for lang in args.languages:
        print(f"Hint {lang}: {prompts[lang]!r}" if lang in prompts else f"Hint {lang}: none")
    results = []
    for model in args.models:
        for beam in args.beam_sizes:
            try:
                results.append(evaluate(model, samples, prompts, args.detect, beam))
            except Exception as e:
                print(f"\n== {model} beam {beam}\n  skipped: {e}")
    print_summary(results, args.detect)


if __name__ == "__main__":
    main()
