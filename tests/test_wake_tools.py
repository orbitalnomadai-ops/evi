from voice.wake_eval import count_events, detection_rate, format_report
from voice.wake_model import resolve_wake_model, wake_label



def test_builtin_name_is_left_alone():
    assert resolve_wake_model("hey_jarvis") == "hey_jarvis"


def test_relative_model_path_is_resolved_from_project_folder():
    out = resolve_wake_model("data/wake/hey_evi.onnx").replace("\\", "/")
    assert out.endswith("/data/wake/hey_evi.onnx") and out != "data/wake/hey_evi.onnx"


def test_labels_are_readable():
    assert wake_label("hey_jarvis") == "hey jarvis"
    assert wake_label("data/wake/hey_evi.onnx") == "hey evi"


def test_detection_rate_counts_scores_at_or_above_threshold():
    assert detection_rate([0.9, 0.5, 0.4, 0.1], 0.5) == 0.5
    assert detection_rate([], 0.5) == 0.0


def test_events_respect_cooldown_and_threshold():
    frames = [(1.0, 0.9), (1.5, 0.9), (2.9, 0.4), (3.2, 0.8), (10.0, 0.6)]
    assert count_events(frames, 0.5) == 3      # 1.0, 3.2, 10.0 (1.5 is inside the cooldown)
    assert count_events(frames, 0.85) == 1


def test_report_shows_every_threshold_and_zero_event_bound():
    text = format_report([0.9, 0.7, 0.2], [], 600.0)
    for th in ("0.3", "0.5", "0.8"):
        assert f"threshold {th}" in text
    assert "2/3" in text                       # at 0.5: 0.9 and 0.7 reached it
    assert "below 18 per hour" in text         # 3 / (600 s = 1/6 h)

def test_speech_filter_drops_wake_scores_without_speech():
    from voice.wake_eval import best_with_filter, gate
    pairs = [(0.9, 0.1), (0.6, 0.8)]           # (wake score, speech score)
    assert best_with_filter(pairs, 0.0) == 0.9  # filter off: everything counts
    assert best_with_filter(pairs, 0.5) == 0.6  # 0.9 had no speech behind it
    assert best_with_filter(pairs, 0.9) == 0.0
    frames = [(1.0, 0.9, 0.05), (20.0, 0.8, 0.7)]
    assert gate(frames, 0.0) == [(1.0, 0.9), (20.0, 0.8)]
    assert gate(frames, 0.5) == [(20.0, 0.8)]


def test_filter_report_has_one_section_per_setting():
    from voice.wake_eval import format_filter_report
    text = format_filter_report([[(0.9, 0.1)], [(0.8, 0.9)]], [(5.0, 0.9, 0.0)], 600.0)
    assert "Speech filter OFF" in text and "wake_vad_threshold = 0.5" in text
    off, f03, f05, f07 = text.split("===")[2::2]
    assert "threshold 0.7: 2/2" in off and "threshold 0.7: 1/2" in f05
    assert "threshold 0.7: 1 (" in off and "threshold 0.7: 0 (" in f05
