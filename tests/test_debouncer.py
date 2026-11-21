from voice.wakeword_check import Debouncer


def test_below_threshold_is_ignored():
    d = Debouncer(threshold=0.5, cooldown=2.0)
    assert d.check(0.49, now=0.0) is False


def test_cooldown_blocks_repeat_triggers():
    d = Debouncer(threshold=0.5, cooldown=2.0)
    assert d.check(0.9, now=10.0) is True
    assert d.check(0.9, now=10.5) is False   # same utterance
    assert d.check(0.9, now=12.1) is True    # a new, later utterance


def test_first_detection_at_time_zero_works():
    d = Debouncer()
    assert d.check(0.8, now=0.0) is True