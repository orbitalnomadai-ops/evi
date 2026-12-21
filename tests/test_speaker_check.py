"""Speaker-verification measuring tool: the maths and the file layout, with a fake voice model."""
from pathlib import Path

import numpy as np
import pytest

from voice import speaker_check as sc


def clip(person, lang="en", short=False, name="x"):
    return sc.Clip(person, lang, short, Path(f"{name}.wav"))


def test_rates_and_equal_error():
    genuine, impostor = [0.9, 0.8, 0.7, 0.4], [0.1, 0.2, 0.3, 0.5]
    assert sc.rates(genuine, impostor, 0.45) == (25.0, 25.0)
    t, eer = sc.equal_error(genuine, impostor)
    assert eer == 25.0 and 0.3 < t <= 0.5


def test_safe_threshold_refuses_every_stranger():
    t, refused = sc.safe_threshold([0.9, 0.8, 0.5], [0.2, 0.6])
    assert sc.rates([0.9], [0.2, 0.6], t)[1] == 0.0
    assert refused == pytest.approx(100 / 3)


def test_enrolment_uses_the_owners_first_english_sentences():
    clips = [clip("owner", name=f"en{i}") for i in range(7)] + \
            [clip("owner", "fr"), clip("owner", short=True), clip("guest")]
    enrol, test = sc.enrol_split(clips)
    assert [c.path.stem for c in enrol] == ["en0", "en1", "en2", "en3", "en4"]
    assert len(test) == 5 and all(c not in enrol for c in test)


def test_score_with_a_fake_model_separates_two_voices():
    rng = np.random.default_rng(1)
    owner_dir, other_dir = rng.normal(size=8), rng.normal(size=8)
    clips = []
    for i in range(8):
        clips.append(sc.Clip("owner", "en", i >= 6, Path(f"o{i}.wav"),
                             owner_dir + 0.1 * rng.normal(size=8)))
        clips.append(sc.Clip("piper_x", "en", False, Path(f"p{i}.wav"),
                             other_dir + 0.1 * rng.normal(size=8)))
    result = sc.score(lambda audio: audio, clips)          # the "audio" is the vector itself
    assert result["enrolled"] == 5
    owner = [s for c, s in result["rows"] if c.person == "owner"]
    other = [s for c, s in result["rows"] if c.person != "owner"]
    assert min(owner) > max(other)
    text = "\n".join(sc.summary(result))
    assert "equal error 0.0%" in text and "short (yes, no, resume)" in text


def test_enrolment_mixes_languages_when_the_owner_recorded_them():
    owner = [sc.Clip("owner", lang, False, Path(f"owner/{lang}_{i:02d}.wav"))
             for lang in ("en", "fr", "tr") for i in range(1, 11)]
    enrol, test = sc.enrol_split(owner + [clip("guest")])
    assert sorted(c.path.stem for c in enrol) == ["en_01", "en_04", "en_09", "fr_01", "fr_04",
                                                  "fr_09", "tr_01", "tr_04", "tr_09"]
    assert len(test) == 22                   # 30 owner + 1 guest - 9 enrolled


def test_no_enrolment_is_a_clear_error():
    with pytest.raises(ValueError):
        sc.score(lambda a: a, [clip("guest")])


def test_files_are_found_by_person_and_language(tmp_path):
    speaker, stt = tmp_path / "speaker", tmp_path / "stt"
    sc.save_wav(speaker / "owner" / "en_01.wav", np.zeros(1600))     # "Yes." -> short
    sc.save_wav(speaker / "owner" / "en_07.wav", np.zeros(1600))     # "What time is it?"
    sc.save_wav(speaker / "guest1" / "fr_02.wav", np.zeros(1600))
    sc.save_wav(stt / "sample_01.wav", np.zeros(1600))
    sc.save_wav(stt / "tr_03.wav", np.zeros(1600))
    found = {(c.person, c.path.stem, c.language, c.short) for c in sc.find_clips(speaker, stt)}
    assert found == {("owner", "en_01", "en", True), ("owner", "en_07", "en", False),
                     ("guest1", "fr_02", "fr", True), ("owner", "sample_01", "en", False),
                     ("owner", "tr_03", "tr", False)}


def test_load_wav_resamples_to_16_khz(tmp_path):
    sc.save_wav(tmp_path / "a.wav", np.full(22050, 1000), rate=22050)
    audio = sc.load_wav(tmp_path / "a.wav")
    assert audio.dtype == np.float32 and abs(len(audio) - 16000) <= 1


def test_every_phrase_list_has_short_ones_first():
    for lang, phrases in sc.PHRASES.items():
        assert sc.is_short(lang, 0) and sc.is_short(lang, 3), lang
