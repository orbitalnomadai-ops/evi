"""Searching inside documents (2026-12-22). Windows' index is faked; real files in tmp folders."""
import pytest

from core import files
from core.language import load_language
from core.policy import ACTION_RISK, Risk
from voice import file_turn
from voice.file_turn import parse_search
from voice.turn import handle_text

EN, FR, TR = (load_language(c) for c in ("en", "fr", "tr"))


@pytest.fixture(autouse=True)
def fresh():
    file_turn._last.update(file=None, at=0.0)
    files._indexed.clear()
    yield
    files._indexed.clear()


@pytest.mark.parametrize("said, lang, query", [
    ("Which document mentions the invoice?", EN, "invoice"),
    ("Evi, find documents that mention speaker verification", EN, "speaker verification"),
    ("search my documents for Ankara contract", EN, "Ankara contract"),
    ("Quel document parle de la facture ?", FR, "facture"),
    ("Hangi belgede fatura geçiyor?", TR, "fatura"),
    ("belgelerimde sözleşme ara", TR, "sözleşme"),
])
def test_parse(said, lang, query):
    assert parse_search(said, lang) == query


def test_name_search_is_not_a_content_search():
    for said in ("find my CV", "open the budget spreadsheet", "what is a document"):
        assert parse_search(said, EN) is None, said


def test_only_letters_and_digits_reach_windows():
    assert files.search_words("it's ; DROP ' \"x\" OR 1=1") == ["it", "DROP", "OR"]
    assert len(files.search_words("a b c d e f g h i j k l")) == 0
    assert files.search_words("one two three four five six seven eight") == \
        ["one", "two", "three", "four", "five", "six"]


def test_windows_hits_pass_the_file_rules(tmp_path, monkeypatch):
    docs = tmp_path / "Documents"
    docs.mkdir()
    good = docs / "Invoice March.docx"
    good.write_bytes(b"x")
    secret = docs / "password list.docx"
    secret.write_bytes(b"x")
    program = docs / "tool.exe"
    program.write_bytes(b"x")
    outside = tmp_path / "elsewhere.docx"
    outside.write_bytes(b"x")
    sent = []
    monkeypatch.setattr(files, "_is_indexed", lambda r: True)
    monkeypatch.setattr(files, "_windows_search",
                        lambda sql: sent.append(sql) or [good, secret, program, outside, docs / "gone.pdf"])
    found = files.search_text("invoice", [docs.resolve()])
    assert [f["name"] for f in found] == ["Invoice March.docx"]
    assert "CONTAINS(*, '\"invoice\"')" in sent[0] and "SCOPE='file:" in sent[0]


def test_unindexed_folder_is_read_directly(tmp_path, monkeypatch):
    root = tmp_path / "project"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "plan.md").write_text("The speaker verification works.", encoding="utf-8")
    (root / "docs" / "other.md").write_text("Nothing here.", encoding="utf-8")
    (root / "code.py").write_text("speaker verification", encoding="utf-8")     # code: skipped
    (root / ".venv").mkdir()
    (root / ".venv" / "x.md").write_text("speaker verification", encoding="utf-8")
    monkeypatch.setattr(files, "_is_indexed", lambda r: False)
    found = files.search_text("Speaker verification", [root.resolve()])
    assert [f["name"] for f in found] == ["plan.md"]


def test_empty_query_refused():
    with pytest.raises(files.FileError):
        files.search_text("a ?", [])


class Hub:
    def __init__(self, found):
        self.sent, self.found = [], found

    def __call__(self, request):
        self.sent.append(request)
        if request["action"] == "search_files":
            return {"status": "allowed", "executed": True, "result": {"found": self.found}}
        if request["action"] == "open_file":
            return {"status": "allowed", "executed": True, "result": {"opened_file": request["params"]}}
        raise AssertionError(request)


def doc(name):
    return {"name": name, "path": f"C:/Users/x/Documents/{name}", "folder": "Documents",
            "modified": 0, "size": 10, "exact": False}


def test_in_a_turn_then_open_it():
    hub = Hub([doc("Invoice March.docx"), doc("Budget.xlsx")])
    r = handle_text("which document mentions the invoice", ["notepad"], {}, 3, hub, None, EN)
    assert r.spoken.startswith("I found 2 documents that mention invoice.")
    assert hub.sent[0] == {"action": "search_files", "params": {"query": "invoice"}}
    r = handle_text("open it", ["notepad"], {}, 3, hub, None, EN)
    assert hub.sent[-1]["action"] == "open_file"
    assert "Invoice March" in hub.sent[-1]["params"]["path"]


def test_nothing_found():
    r = handle_text("which document mentions zebra", ["notepad"], {}, 3, Hub([]), None, EN)
    assert r.spoken == "I found no document that mentions zebra."


def test_low_risk_and_no_phrase_blocked():
    from core.brain import blocked_word, near_blocked_word
    from core.language import words
    assert ACTION_RISK["search_files"] == Risk.LOW
    for lang in (EN, FR, TR):
        for phrase in lang.search:
            said = " ".join(w for w in words(phrase) if w != "query")
            assert not blocked_word(said, lang) and not near_blocked_word(said, lang), (lang.code, phrase)
