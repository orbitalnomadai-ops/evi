from voice.stt import pick_language

PROBS = [("en", 0.10), ("de", 0.55), ("tr", 0.25), ("fr", 0.05), ("ar", 0.05)]


def test_pick_language_without_list_takes_the_most_likely():
    assert pick_language(PROBS) == ("de", 0.55)


def test_pick_language_only_picks_from_the_allowed_list():
    assert pick_language(PROBS, ["en", "tr", "fr", "ar"]) == ("tr", 0.25)


def test_pick_language_falls_back_to_the_first_allowed():
    assert pick_language([("de", 0.9)], ["en", "tr"]) == ("en", 0.0)
