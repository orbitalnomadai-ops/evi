

def test_loudest_dbfs_finds_the_loud_part():
    import numpy as np
    from voice.listen import FRAME, loudest_dbfs
    quiet = np.zeros(FRAME * 5, dtype=np.int16)
    loud = np.full(FRAME, 3277, dtype=np.int16)                 # one tenth of full scale: -20 dBFS
    assert abs(loudest_dbfs(np.concatenate([quiet, loud, quiet])) - (-20.0)) < 0.1
    assert loudest_dbfs(np.zeros(0, dtype=np.int16)) < -150      # empty recording: silence


def test_noise_floor_needs_a_second_then_follows_the_room():
    from voice.listen import NoiseFloor
    noise = NoiseFloor()
    assert noise.threshold(-35.0) == -35.0                      # nothing heard yet: config value
    for _ in range(5):
        noise.add(-97.0)                                        # stream start-up silence: skipped
    assert noise.level() is None
    for _ in range(20):
        noise.add(-55.0)                                        # quiet room
    assert noise.threshold(-35.0) == -35.0                      # -45 is below -35: unchanged
    for _ in range(400):
        noise.add(-30.0)                                        # fan: 30 s window fills with -30
    assert abs(noise.threshold(-35.0) - (-20.0)) < 1e-9          # -30 + 10 margin


def test_threshold_is_capped():
    from voice.listen import NoiseFloor
    noise = NoiseFloor()
    for _ in range(50):
        noise.add(-15.0)
    assert noise.threshold(-35.0) == -20.0


def test_a_short_beep_does_not_start_a_recording():
    from voice.listen import Endpointer
    ep = Endpointer(start_frames=3, start_timeout=1.0)          # 1 s = 12 frames
    levels = [-50, -50, -14, -14] + [-50] * 10                  # the late 2-frame beep
    reasons = [ep.feed(x) for x in levels]
    assert not ep.started and "no_speech" in reasons


def test_speech_starts_after_three_loud_frames():
    from voice.listen import Endpointer
    ep = Endpointer(start_frames=3)
    for x in (-50, -20, -20):
        ep.feed(x)
    assert not ep.started                                       # only 2 loud frames so far
    ep.feed(-20)
    assert ep.started                                           # the third one in a row


def test_noise_above_the_old_threshold_no_longer_counts_as_speech():
    from voice.listen import Endpointer, NoiseFloor
    noise = NoiseFloor()
    for _ in range(100):
        noise.add(-31.0)                                        # heard while waiting for "Evi"
    ep = Endpointer(speech_db=-35.0, start_timeout=8.0, start_frames=3, noise=noise)
    reasons = [ep.feed(-30.0 if i % 3 else -37.0) for i in range(100)]
    assert not ep.started and "no_speech" in reasons


def test_beep_tone_is_short_and_soft_at_the_edges():
    from voice.assistant import beep_tone
    tone = beep_tone(660, 80)
    assert tone.size == 1280 and abs(int(tone[0])) < 50 and abs(int(tone[-1])) < 400
