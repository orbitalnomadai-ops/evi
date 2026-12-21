"""Speaker verification: is it the owner's voice? (roadmap 13; owner chose ResNet34 2026-12-21)

Used only where a stranger could do harm by talking: the "yes" to EVI's questions ("Shall I
close Calculator?", "Shall I try online?") and "Evi, resume". Not for other commands, and never
for "Evi, stop" (anyone may stop EVI). Typed text in the bar is not checked (it has no voice).

    python -m voice.speaker enrol          # make the voiceprint from your recordings
    python -m voice.speaker test           # score every recording against it

Measured (voice/speaker_check.py, 2026-12-21): WeSpeaker ResNet34 with 10 mixed enrolment
phrases: the owner's lowest score 0.58, a real guest's highest 0.48; 61 ms per check. The
voiceprint (data/voiceprint.json, 256 numbers) never leaves the laptop and is git-ignored.
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np

from core.config import ROOT, load_config
from voice import speaker_check as sc

VOICEPRINT_FILE = ROOT / "data" / "voiceprint.json"
DEFAULT_MODEL = "data/speaker_models/" + sc.MODELS["resnet34"]
DEFAULT_THRESHOLD = 0.53


def to_float(audio: np.ndarray) -> np.ndarray:
    audio = np.asarray(audio)
    if audio.dtype == np.int16:
        return audio.astype(np.float32) / 32768.0
    return audio.astype(np.float32)


class VoiceCheck:
    """embed: audio (float32, 16 kHz) -> vector; voiceprint: the owner's unit vector."""

    def __init__(self, embed, voiceprint: np.ndarray, threshold: float = DEFAULT_THRESHOLD):
        self._embed = embed
        self.voiceprint = sc.unit(voiceprint)
        self.threshold = threshold

    def score(self, audio: np.ndarray) -> float:
        return float(sc.unit(self._embed(to_float(audio))) @ self.voiceprint)

    def check(self, audio: np.ndarray) -> tuple[bool, float]:
        """(accepted, score). Too little sound to judge (under 0.3 s) is refused."""
        if audio is None or len(audio) < 0.3 * sc.RATE:
            return False, 0.0
        s = self.score(audio)
        return s >= self.threshold, s


def save_voiceprint(vector: np.ndarray, model: str, clips: int, path: Path = VOICEPRINT_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"model": Path(model).name, "clips": clips, "made": time.strftime(
        "%Y-%m-%d %H:%M"), "vector": [round(float(x), 6) for x in sc.unit(vector)]}), encoding="utf-8")


def load_voiceprint(model: str, path: Path = VOICEPRINT_FILE) -> np.ndarray:
    """The saved voiceprint. Raises ValueError if it is missing or was made with another model."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError("no voiceprint yet: run python -m voice.speaker enrol") from e
    if data.get("model") != Path(model).name:
        raise ValueError(f"the voiceprint was made with {data.get('model')}, not "
                         f"{Path(model).name}: run python -m voice.speaker enrol again")
    return np.array(data["vector"], dtype=np.float64)


def from_config(voice_cfg: dict, embedder=None) -> tuple[VoiceCheck | None, str]:
    """(VoiceCheck, "") when switched on and ready, else (None, why not)."""
    if not voice_cfg.get("speaker_check", False):
        return None, "switched off ([voice] speaker_check)"
    model = voice_cfg.get("speaker_model", DEFAULT_MODEL)
    path = Path(model) if Path(model).is_absolute() else ROOT / model
    if not path.exists():
        return None, f"model missing ({model}): python -m voice.speaker_check download --models resnet34"
    try:
        voiceprint = load_voiceprint(model)
        embed = (embedder or sc.sherpa_embedder)(path)
    except ValueError as e:
        return None, str(e)
    except Exception as e:                       # sherpa-onnx missing or broken
        return None, f"could not load the voice model: {e}"
    return VoiceCheck(embed, voiceprint, float(voice_cfg.get("speaker_threshold",
                                                             DEFAULT_THRESHOLD))), ""


def enrol_clips() -> list[sc.Clip]:
    enrol, _ = sc.enrol_split(sc.find_clips())
    return [c for c in enrol if c.path.parent.name == "owner"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("command", choices=["enrol", "test"])
    args = ap.parse_args()
    voice = load_config()["voice"]
    model = voice.get("speaker_model", DEFAULT_MODEL)
    embed = sc.sherpa_embedder(ROOT / model)
    if args.command == "enrol":
        clips = enrol_clips()
        if not clips:
            print("No recordings yet: python -m voice.speaker_check record --person owner")
            return
        vectors = [sc.unit(embed(sc.load_wav(c.path))) for c in clips]
        save_voiceprint(np.mean(vectors, axis=0), model, len(clips))
        print(f"Voiceprint made from {len(clips)} recordings ({', '.join(c.path.stem for c in clips)}),"
              f" saved in {VOICEPRINT_FILE.relative_to(ROOT)}.")
        return
    check = VoiceCheck(embed, load_voiceprint(model), float(voice.get("speaker_threshold",
                                                                      DEFAULT_THRESHOLD)))
    for c in sc.find_clips():
        if c.person.startswith("piper_"):
            continue
        ok, s = check.check(sc.load_wav(c.path))
        print(f"  {c.person:8} {c.path.stem:10} {s:.2f}  {'accepted' if ok else 'refused'}")


if __name__ == "__main__":
    main()
