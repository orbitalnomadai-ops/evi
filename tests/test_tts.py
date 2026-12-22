import numpy as np

from voice.tts import chunks_to_int16


class FakeChunk:
    def __init__(self, samples, rate=22050):
        self.audio_int16_bytes = np.array(samples, dtype=np.int16).tobytes()
        self.sample_rate = rate


def test_chunks_are_joined_in_order():
    audio, rate = chunks_to_int16([FakeChunk([1, 2, 3]), FakeChunk([4, 5])])
    assert audio.tolist() == [1, 2, 3, 4, 5]
    assert audio.dtype == np.int16
    assert rate == 22050


def test_no_chunks_gives_empty_audio():
    audio, rate = chunks_to_int16([])
    assert audio.size == 0 and rate > 0


def test_works_with_a_generator():
    audio, _ = chunks_to_int16(FakeChunk([i]) for i in range(4))
    assert audio.tolist() == [0, 1, 2, 3]

def test_prayer_names_get_their_arabic_sounds_only_in_speech():
    from core.language import load_language
    from voice.tts import with_sounds
    en, fr, tr = (load_language(c) for c in ("en", "fr", "tr"))
    assert with_sounds("It is time for Fajr.", en.sounds) == "It is time for [[ fˈadʒɾ ]]."
    assert with_sounds("Next: Isha at 7 pm, then fajr.", en.sounds).count("[[") == 2
    assert with_sounds("Asrlar and Ishak stay as written.", en.sounds) == \
        "Asrlar and Ishak stay as written."
    assert "[[" in with_sounds("C'est l'heure de Dhohr.", fr.sounds)
    assert tr.sounds == {}           # Turkish says its own names (İmsak, Öğle, ...)
    for lang in (en, fr):
        for word in lang.sounds:      # every sound belongs to a prayer name the pack says
            assert word in {v.lower() for v in lang.prayer["say"].values()}, (lang.code, word)
