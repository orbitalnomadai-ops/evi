import numpy as np

from voice.mic_check import analyze, verdict

RATE = 16000


def make(quiet_amp, speech_amp):
    t = np.arange(RATE * 3) / RATE
    quiet = np.zeros(RATE * 2) + quiet_amp
    speech = speech_amp * np.sin(2 * np.pi * 220 * t)
    return (np.concatenate([quiet, speech]) * 32767).astype(np.int16)


def test_clear_voice_gives_high_snr():
    m = analyze(make(0.0005, 0.1), RATE, 2)
    assert m["snr_db"] > 30
    assert "Good" in verdict(m)[-1]


def test_clipping_is_detected():
    m = analyze(make(0.0005, 1.0), RATE, 2)
    assert m["peak_dbfs"] > -1
    assert any("Clipping" in n for n in verdict(m))


def test_noisy_room_warns():
    m = analyze(make(0.05, 0.08), RATE, 2)
    assert m["snr_db"] < 15
    assert any("poor wake-word" in n for n in verdict(m))