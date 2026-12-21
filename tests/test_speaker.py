"""Speaker verification (roadmap 13): the voiceprint, the settings, and where a turn uses it.
No real model: a fake embedder turns 'audio' into a vector."""
import numpy as np
import pytest

from core.language import load_language
from tests.test_brakes_turn import APPS, FakeHub, ask, make, sent
from voice import speaker
from voice.turn import handle_text

EN = load_language("en")
OWNER = np.array([1.0, 0.0, 0.0])


def fake_embed(audio):
    """The first three samples are the 'voice'; enough sound is checked separately."""
    return np.asarray(audio[:3], dtype=np.float64)


def sound(direction, seconds=1.0):
    audio = np.zeros(int(16000 * seconds), dtype=np.float32)
    audio[:3] = direction
    return audio


def checker(owner: bool):
    """voice_ok for a turn: the owner's voice or a stranger's, and a count of uses."""
    used = []

    def voice_ok():
        used.append(1)
        return (True, 0.8) if owner else (False, 0.31)
    return voice_ok, used


# ---- the check itself ------------------------------------------------------------------------

def test_owner_accepted_stranger_refused():
    check = speaker.VoiceCheck(fake_embed, OWNER, threshold=0.53)
    assert check.check(sound([0.9, 0.1, 0.0]))[0]
    accepted, score = check.check(sound([0.2, 0.9, 0.3]))
    assert not accepted and score < 0.53


def test_too_little_sound_is_refused():
    check = speaker.VoiceCheck(fake_embed, OWNER)
    assert check.check(sound([1.0, 0.0, 0.0], seconds=0.1)) == (False, 0.0)
    assert check.check(None) == (False, 0.0)


def test_int16_audio_is_accepted():
    check = speaker.VoiceCheck(fake_embed, OWNER)
    audio = np.zeros(16000, dtype=np.int16)
    audio[:3] = [30000, 0, 0]
    assert check.check(audio)[0]


def test_voiceprint_saved_and_tied_to_its_model(tmp_path):
    path = tmp_path / "voiceprint.json"
    speaker.save_voiceprint(np.array([3.0, 4.0, 0.0]), "data/m/resnet.onnx", 10, path)
    assert np.allclose(speaker.load_voiceprint("other/dir/resnet.onnx", path), [0.6, 0.8, 0.0])
    with pytest.raises(ValueError, match="enrol again"):
        speaker.load_voiceprint("campplus.onnx", path)
    with pytest.raises(ValueError, match="no voiceprint"):
        speaker.load_voiceprint("resnet.onnx", tmp_path / "missing.json")


def test_settings_off_or_not_ready():
    assert speaker.from_config({"speaker_check": False})[0] is None
    check, why = speaker.from_config({"speaker_check": True, "speaker_model": "nowhere/x.onnx"})
    assert check is None and "model missing" in why


def test_settings_ready(tmp_path, monkeypatch):
    model = tmp_path / "resnet.onnx"
    model.write_bytes(b"x")
    monkeypatch.setattr(speaker, "load_voiceprint", lambda m: np.array(OWNER))   # no real file
    check, why = speaker.from_config({"speaker_check": True, "speaker_model": str(model),
                                      "speaker_threshold": 0.6}, embedder=lambda p: fake_embed)
    assert why == "" and check.threshold == 0.6 and check.check(sound([1, 0, 0]))[0]


# ---- in a turn -------------------------------------------------------------------------------

def run(text, session, voice_ok=None, typed=False, brain=None):
    return handle_text(text, APPS, {}, 3, sent([]), brain, EN, session=session, typed=typed,
                       voice_ok=voice_ok)


def test_the_owners_yes_runs_the_action():
    session, _ = make()
    ask(session)
    voice_ok, used = checker(owner=True)
    result = run("yes", session, voice_ok)
    assert used == [1] and ("confirm", "p1", True, None) in session.hub.calls
    assert result.source == "confirm"


def test_a_strangers_yes_runs_nothing_and_the_question_waits():
    session, _ = make()
    ask(session)
    voice_ok, _ = checker(owner=False)
    result = run("yes", session, voice_ok)
    assert result.source == "voice" and "did not recognise your voice" in result.spoken
    assert session.hub.calls == [] and session.current() == "confirm"
    owner_ok, _ = checker(owner=True)
    run("yes", session, owner_ok)                     # the owner then says yes: it runs
    assert ("confirm", "p1", True, None) in session.hub.calls


def test_no_is_never_voice_checked():
    session, _ = make()
    ask(session)
    voice_ok, used = checker(owner=False)
    run("no", session, voice_ok)
    assert used == [] and ("confirm", "p1", False, None) in session.hub.calls


def test_a_typed_yes_is_not_voice_checked():
    session, _ = make()
    ask(session)
    voice_ok, used = checker(owner=False)
    run("yes", session, voice_ok, typed=True)
    assert used == [] and ("confirm", "p1", True, None) in session.hub.calls


def test_a_strangers_resume_keeps_evi_stopped():
    session, _ = make()
    voice_ok, _ = checker(owner=False)
    result = run("Evi, resume", session, voice_ok)
    assert "stay stopped" in result.spoken and session.hub.calls == []
    owner_ok, _ = checker(owner=True)
    run("Evi, resume", session, owner_ok)
    assert session.hub.calls == [("resume", None)]


def test_anyone_may_stop():
    session, _ = make()
    voice_ok, used = checker(owner=False)
    result = run("Evi, stop", session, voice_ok)
    assert used == [] and session.hub.calls == [("stop",)] and result.hub_stopped


def test_other_commands_are_not_voice_checked():
    session, _ = make()
    voice_ok, used = checker(owner=False)
    result = run("open notepad", session, voice_ok)
    assert used == [] and result.source == "router"


class OfferingBrain:
    offering = True

    def __init__(self):
        self.asked = []

    def respond(self, text, *a, **k):
        self.asked.append(text)
        raise RuntimeError("not reached in these tests")


def test_a_strangers_yes_does_not_go_online():
    brain = OfferingBrain()
    session, _ = make()
    voice_ok, _ = checker(owner=False)
    result = run("yes", session, voice_ok, brain=brain)
    assert result.source == "voice" and brain.asked == [] and brain.offering


def test_without_a_check_everything_works_as_before():
    session, _ = make()
    ask(session)
    run("yes", session, None)
    assert ("confirm", "p1", True, None) in session.hub.calls
