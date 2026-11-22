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