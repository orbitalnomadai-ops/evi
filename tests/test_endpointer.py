from voice.listen import Endpointer

LOUD, QUIET = -20.0, -60.0


def feed_all(ep, levels):
    return [ep.feed(level) for level in levels]


def test_ends_after_silence_following_speech():
    ep = Endpointer()                      # 10 quiet frames = 0.8 s
    results = feed_all(ep, [LOUD] * 5 + [QUIET] * 10)
    assert results[:-1] == [None] * 14
    assert results[-1] == "done"


def test_short_pause_inside_a_sentence_does_not_end_it():
    ep = Endpointer()
    results = feed_all(ep, [LOUD] * 5 + [QUIET] * 3 + [LOUD] * 2 + [QUIET] * 9)
    assert all(r is None for r in results)


def test_no_speech_times_out():
    ep = Endpointer()                      # start timeout 4 s = 50 frames
    results = feed_all(ep, [QUIET] * 50)
    assert results[:-1] == [None] * 49
    assert results[-1] == "no_speech"


def test_maximum_length_is_enforced():
    ep = Endpointer()                      # 8 s = 100 frames
    results = feed_all(ep, [LOUD] * 100)
    assert results[-1] == "max_length"