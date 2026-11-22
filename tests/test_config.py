from core.config import load_config


def test_config_file_loads_and_has_required_sections():
    cfg = load_config()  # raises if the TOML has a duplicate key or other error
    assert {"hub", "tools", "voice"} <= set(cfg)
    voice = cfg["voice"]
    for key in ("stt_model", "language", "wake_word_model", "wake_threshold",
                "speech_threshold_dbfs"):
        assert key in voice, f"missing [voice] setting: {key}"