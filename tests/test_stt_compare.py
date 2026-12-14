import numpy as np

from voice.stt_compare import (LANGUAGES, OTHER_SENTENCES, SENTENCES, build_hint, load_wav,
                               normalize, sample_path, save_wav, sentences_for, word_errors)


def test_build_hint_default_no_hint_and_extra_words():
    base = build_hint(["notepad", "calculator"])
    assert base == ("Computer commands: open notepad, open calculator, system stats, "
                    "list project folder, list documents folder.")
    assert build_hint(["notepad"], no_hint=True) == ""
    assert build_hint(["notepad", "calculator"], ["halal", "Istanbul"]) == base + " Words: halal, Istanbul."


def test_normalize_ignores_case_and_punctuation():
    assert normalize("What's the Capital, of Turkey?") == ["whats", "the", "capital", "of", "turkey"]
    assert normalize("") == [] and normalize(None) == []


def test_normalize_turkish_french_arabic():
    assert normalize("Türkiye'nin başkenti neresi?") == ["turkiyenin", "baskenti", "neresi"]
    assert normalize("İSTANBUL") == ["istanbul"]
    assert normalize("Quelle est la capitale ?") == ["quelle", "est", "la", "capitale"]
    assert normalize("Merci, c’est tout.") == ["merci", "cest", "tout"]
    # short-vowel marks and alef/ya/ta-marbuta spellings do not count as errors
    assert normalize("هَلْ هذا الطعام حلال؟") == normalize("هل هذا الطعام حلال")
    assert normalize("أَحْمَد") == normalize("احمد")
    assert normalize("عاصمة") == normalize("عاصمه")
    assert len(normalize("ما هي عاصمة تركيا؟")) == 4


def test_word_errors_counts_substitutions_insertions_deletions():
    assert word_errors("what is the capital of turkey", "What is the capital of Turkey?") == (0, 6)
    assert word_errors("what is the capital of turkey", "what is the captain of turkey") == (1, 6)
    assert word_errors("open notepad", "open the notepad") == (1, 2)       # inserted word
    assert word_errors("open notepad please", "open notepad") == (1, 3)    # missing word
    assert word_errors("open notepad", "") == (2, 2)
    assert word_errors("", "hello") == (1, 0)
    assert word_errors("Hesap makinesini aç.", "hesap makinesini ac") == (0, 3)


def test_sentences_are_present_and_unique():
    assert len(SENTENCES) == len(set(SENTENCES)) >= 8
    assert LANGUAGES == ["en", "fr", "tr"]                 # Arabic set aside for now
    assert all(lang == "en" or lang in OTHER_SENTENCES for lang in LANGUAGES)
    for lang, pairs in OTHER_SENTENCES.items():
        texts = [s for s, _ in pairs]
        assert len(texts) == len(set(texts)) >= 5, lang
        assert all(meaning for _, meaning in pairs), lang
    assert sentences_for("en")[0] == (SENTENCES[0], SENTENCES[0])


def test_sample_paths_keep_old_english_names():
    assert sample_path("en", 3).name == "sample_03.wav"
    assert sample_path("tr", 3).name == "tr_03.wav"


def test_wav_round_trip(tmp_path):
    audio = (np.arange(1600) % 200 - 100).astype(np.int16)
    save_wav(tmp_path / "a.wav", audio)
    assert np.array_equal(load_wav(tmp_path / "a.wav"), audio)
