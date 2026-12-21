"""Speaker verification, measured before anything is chosen (roadmap 13; owner asked 2026-12-21).

Question: can a small offline voice model tell the owner's voice from other voices, even for
a short "yes" or "Evi, resume", in English, French and Turkish? Nothing in EVI uses this yet.

    python -m voice.speaker_check record --person owner            # your voice (en, fr, tr)
    python -m voice.speaker_check record --person guest1 --languages en   # someone else
    python -m voice.speaker_check piper                             # stand-in voices (offline)
    python -m voice.speaker_check download                          # the candidate models (online, once)
    python -m voice.speaker_check measure                           # the numbers

Recordings go to data/speaker/<person>/<language>_<nn>.wav (git-ignored). The owner's older
recordings in data/stt_samples/ count as well. Enrolment ("this is my voice") uses 10 of the
owner's phrases, short and long, in every language (ENROL_PHRASES); every other owner clip must be
accepted and every clip of anyone else refused. The models run with sherpa-onnx (CPU, no PyTorch).
"""
import argparse
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from core.config import ROOT, load_config

SPEAKER_DIR = ROOT / "data" / "speaker"
MODEL_DIR = ROOT / "data" / "speaker_models"
STT_DIR = ROOT / "data" / "stt_samples"
RATE = 16000
ENROL_CLIPS = 5
# Enrolment from short and long phrases in every language (measured 2026-12-21 with one real
# guest: ResNet34's gap between the owner's lowest score and the closest other voice was 0.03
# with 5 English sentences, 0.09 with these 10). Numbers are the phrase files (en_01 = "Yes.").
ENROL_PHRASES = {"en": (1, 4, 9, 11), "fr": (1, 4, 9), "tr": (1, 4, 9)}
MODEL_URL = "https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/main/{name}"
# Small English-trained candidates (VoxCeleb: thousands of speakers, many languages).
MODELS = {
    "resnet34": "wespeaker_en_voxceleb_resnet34_LM.onnx",              # 26.5 MB
    "campplus": "wespeaker_en_voxceleb_CAM++_LM.onnx",                  # 29.3 MB
    "eres2net": "3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx",   # 26.5 MB
    "titanet": "nemo_en_titanet_small.onnx",                           # 40.3 MB
}

# Short ones first: a "yes" is what verification must judge, and it is the hardest.
PHRASES = {
    "en": ["Yes.", "No.", "Yes please.", "Evi, resume.", "Okay, do it.",
           "Open notepad.", "What time is it?", "Close the calculator.",
           "Remind me in five minutes to drink water.", "What is the weather like today?",
           "Switch to the calculator and press seven.", "Tell me a short joke about computers."],
    "fr": ["Oui.", "Non.", "Oui, s'il te plaît.", "Evi, reprends.", "D'accord, vas-y.",
           "Ouvre le bloc-notes.", "Quelle heure est-il ?", "Ferme la calculatrice.",
           "Rappelle-moi dans cinq minutes de boire de l'eau.",
           "Quel temps fait-il aujourd'hui ?"],
    "tr": ["Evet.", "Hayır.", "Evet, lütfen.", "Evi, devam et.", "Tamam, yap.",
           "Not defterini aç.", "Saat kaç?", "Hesap makinesini kapat.",
           "Bana beş dakika sonra su içmeyi hatırlat.", "Bugün hava nasıl?"],
}
SHORT_WORDS = 3                     # a phrase of up to 3 words counts as "short"


@dataclass
class Clip:
    person: str                     # "owner", "guest1", "piper_en_US-ryan-high"
    language: str
    short: bool
    path: Path
    audio: np.ndarray | None = None  # float32 in -1..1, 16 kHz


# ---- files -----------------------------------------------------------------------------------

def save_wav(path: Path, audio: np.ndarray, rate: int = RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.asarray(audio).astype(np.int16).tobytes())


def load_wav(path: Path) -> np.ndarray:
    """16 kHz float32 in -1..1 (other rates are resampled)."""
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
    data /= 32768.0
    if rate != RATE:
        from scipy.signal import resample_poly
        g = np.gcd(rate, RATE)
        data = resample_poly(data, RATE // g, rate // g).astype(np.float32)
    return data


def phrase_index(path: Path) -> int:
    try:
        return int(path.stem.split("_")[-1]) - 1
    except ValueError:
        return -1


def is_short(language: str, index: int) -> bool:
    phrases = PHRASES.get(language, [])
    return 0 <= index < len(phrases) and len(phrases[index].split()) <= SHORT_WORDS


def find_clips(speaker_dir: Path = SPEAKER_DIR, stt_dir: Path = STT_DIR) -> list[Clip]:
    """Every recording: data/speaker/<person>/<lang>_<nn>.wav, plus the owner's older ones in
    data/stt_samples/ (sample_nn = English, fr_nn, tr_nn; all full sentences)."""
    clips = []
    if speaker_dir.is_dir():
        for person_dir in sorted(p for p in speaker_dir.iterdir() if p.is_dir()):
            for path in sorted(person_dir.glob("*.wav")):
                lang = path.stem.split("_")[0]
                clips.append(Clip(person_dir.name, lang, is_short(lang, phrase_index(path)), path))
    if stt_dir.is_dir():
        for path in sorted(stt_dir.glob("*.wav")):
            lang = "en" if path.stem.startswith("sample") else path.stem.split("_")[0]
            clips.append(Clip("owner", lang, False, path))
    return clips


# ---- the numbers -----------------------------------------------------------------------------

def unit(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    n = np.linalg.norm(v)
    return v / n if n else v


def enrol_split(clips: list[Clip], n: int = ENROL_CLIPS) -> tuple[list[Clip], list[Clip]]:
    """The owner's ENROL_PHRASES recordings enrol (short and long, every language); without
    them, the owner's first n English full sentences. Everything else is tested."""
    enrol = [c for c in clips if c.person == "owner" and c.path.parent.name == "owner"
             and phrase_index(c.path) + 1 in ENROL_PHRASES.get(c.language, ())]
    if not enrol:
        owner_en = [c for c in clips if c.person == "owner" and c.language == "en" and not c.short]
        enrol = owner_en[:n]
    ids = {id(c) for c in enrol}
    return enrol, [c for c in clips if id(c) not in ids]


def rates(genuine: list[float], impostor: list[float], threshold: float) -> tuple[float, float]:
    """(owner refused %, others accepted %) at this threshold (accepted = score >= threshold)."""
    fr = 100.0 * sum(s < threshold for s in genuine) / len(genuine) if genuine else 0.0
    fa = 100.0 * sum(s >= threshold for s in impostor) / len(impostor) if impostor else 0.0
    return fr, fa


def equal_error(genuine: list[float], impostor: list[float]) -> tuple[float, float]:
    """(threshold, rate %) where owner-refused and others-accepted are closest to equal."""
    best = None
    for t in sorted(set(genuine) | set(impostor)) + [max(genuine + impostor) + 1e-6]:
        fr, fa = rates(genuine, impostor, t)
        if best is None or abs(fr - fa) < abs(best[1] - best[2]) \
                or (abs(fr - fa) == abs(best[1] - best[2]) and fr + fa < best[1] + best[2]):
            best = (t, fr, fa)
    return best[0], (best[1] + best[2]) / 2


def safe_threshold(genuine: list[float], impostor: list[float]) -> tuple[float, float]:
    """The lowest threshold that refuses every other voice, and how often the owner is then
    refused (%). The owner-safe setting: no stranger gets in, the owner may need to repeat."""
    t = (max(impostor) + 1e-6) if impostor else 0.0
    return t, rates(genuine, impostor, t)[0]


def score(embed, clips: list[Clip]) -> dict:
    """embed(audio) -> vector. Scores every test clip against the owner's enrolled voice."""
    enrol, test = enrol_split(clips)
    if not enrol:
        raise ValueError("no enrolment clips: record the owner's English sentences first")
    started = time.perf_counter()
    vectors = [(c, unit(embed(c.audio))) for c in clips]
    per_clip = (time.perf_counter() - started) / max(1, len(clips))
    by_id = {id(c): v for c, v in vectors}
    voiceprint = unit(np.mean([by_id[id(c)] for c in enrol], axis=0))
    rows = [(c, float(by_id[id(c)] @ voiceprint)) for c in test]
    return {"rows": rows, "seconds_per_clip": per_clip, "enrolled": len(enrol)}


def summary(result: dict) -> list[str]:
    rows = result["rows"]
    genuine = [s for c, s in rows if c.person == "owner"]
    impostor = [s for c, s in rows if c.person != "owner"]
    lines = [f"  {len(genuine)} owner clips, {len(impostor)} other clips; "
             f"{1000 * result['seconds_per_clip']:.0f} ms per clip"]
    if not genuine or not impostor:
        return lines + ["  (need both owner and other clips to measure)"]
    t_eq, eer = equal_error(genuine, impostor)
    t_safe, refused = safe_threshold(genuine, impostor)
    lines.append(f"  equal error {eer:.1f}% at threshold {t_eq:.2f}")
    lines.append(f"  no stranger accepted from threshold {t_safe:.2f}: owner refused {refused:.0f}%")
    for label, keep in (("short (yes, no, resume)", lambda c: c.short),
                        ("full sentences", lambda c: not c.short),
                        ("English", lambda c: c.language == "en"),
                        ("French", lambda c: c.language == "fr"),
                        ("Turkish", lambda c: c.language == "tr")):
        g = [s for c, s in rows if c.person == "owner" and keep(c)]
        if not g:
            continue
        fr, _ = rates(g, impostor, t_eq)
        lines.append(f"    owner, {label:24} {len(g):3} clips: refused {fr:4.0f}% at {t_eq:.2f}, "
                     f"lowest score {min(g):.2f}")
    worst = sorted(((s, c) for c, s in rows if c.person != "owner"), key=lambda x: -x[0])[:3]
    lines.append("    closest other voices: " +
                 ", ".join(f"{c.person} {c.path.stem} {s:.2f}" for s, c in worst))
    return lines


# ---- models ----------------------------------------------------------------------------------

def sherpa_embedder(path: Path, threads: int = 2):
    import sherpa_onnx
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(path), num_threads=threads,
                                                         debug=False, provider="cpu")
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)

    def embed(audio: np.ndarray) -> np.ndarray:
        stream = extractor.create_stream()
        stream.accept_waveform(sample_rate=RATE, waveform=audio)
        stream.input_finished()
        return np.array(extractor.compute(stream))
    return embed


def download(names: list[str]) -> None:
    import httpx
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for key in names:
            target = MODEL_DIR / MODELS[key]
            if target.exists():
                print(f"  {key}: already here")
                continue
            print(f"  {key}: downloading {MODELS[key]} ...")
            r = client.get(MODEL_URL.format(name=MODELS[key]))
            r.raise_for_status()
            target.write_bytes(r.content)
            print(f"    {len(r.content) / 1e6:.1f} MB")


# ---- recording -------------------------------------------------------------------------------

def record(person: str, languages: list[str], device) -> None:
    from voice.listen import Endpointer, record_utterance
    speech_db = load_config()["voice"]["speech_threshold_dbfs"]
    print(f"Recording {person}. Speak normally, at your usual distance. Wait a moment after Enter.")
    for lang in languages:
        for i, phrase in enumerate(PHRASES[lang], 1):
            input(f"\n[{lang} {i}/{len(PHRASES[lang])}] Press Enter, then say:   {phrase}   ")
            time.sleep(0.3)
            audio, reason = record_utterance(
                Endpointer(speech_db=speech_db, silence_seconds=1.2, max_seconds=10.0,
                           start_timeout=6.0), device)
            if audio.size == 0:
                print(f"  nothing heard ({reason}); skipped")
                continue
            save_wav(SPEAKER_DIR / person / f"{lang}_{i:02d}.wav", audio)
            print(f"  saved {audio.size / RATE:.1f} s")


def piper_voices() -> None:
    """Stand-in 'other people': every installed Piper voice says the phrases of its language."""
    from voice.tts import Speaker
    voice_dir = ROOT / "data" / "voices"
    for model in sorted(voice_dir.glob("*.onnx")):
        lang = model.stem[:2]
        if lang not in PHRASES:
            continue
        speaker = Speaker(voice_dir, model.stem)
        for i, phrase in enumerate(PHRASES[lang], 1):
            audio, rate, _ = speaker.synthesize(phrase)
            data = np.asarray(audio, dtype=np.float32)
            if rate != RATE:
                from scipy.signal import resample_poly
                g = np.gcd(rate, RATE)
                data = resample_poly(data, RATE // g, rate // g)
            save_wav(SPEAKER_DIR / f"piper_{model.stem}" / f"{lang}_{i:02d}.wav", data)
        print(f"  {model.stem}: {len(PHRASES[lang])} clips")


def measure(names: list[str]) -> None:
    clips = find_clips()
    for c in clips:
        c.audio = load_wav(c.path)
    people = sorted({c.person for c in clips})
    print(f"{len(clips)} clips from: {', '.join(people)}")
    for key in names:
        path = MODEL_DIR / MODELS[key]
        if not path.exists():
            print(f"\n{key}: not downloaded (python -m voice.speaker_check download)")
            continue
        print(f"\n{key} ({MODELS[key]})")
        for line in summary(score(sherpa_embedder(path), clips)):
            print(line)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("command", choices=["record", "piper", "download", "measure"])
    ap.add_argument("--person", default="owner")
    ap.add_argument("--languages", nargs="+", default=["en", "fr", "tr"])
    ap.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    ap.add_argument("--device", type=int, default=None)
    args = ap.parse_args()
    if args.command == "record":
        record(args.person, args.languages, args.device)
    elif args.command == "piper":
        piper_voices()
    elif args.command == "download":
        download(args.models)
    else:
        measure(args.models)


if __name__ == "__main__":
    main()
