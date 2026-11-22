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