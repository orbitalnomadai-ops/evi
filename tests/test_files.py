"""Files (2026-12-22): find, open and read in allowed folders, and the spoken commands.
A temporary folder stands in for Documents; nothing on the real disk is opened."""
from pathlib import Path

import pytest

from core import files
from core.files import FileError
from core.language import load_language
from voice.file_turn import file_turn, parse
from voice.turn import handle_text

EN, FR, TR = load_language("en"), load_language("fr"), load_language("tr")


@pytest.fixture(autouse=True)
def no_last_file():
    from voice import file_turn
    file_turn._last.update(file=None, at=0.0)


@pytest.fixture
def home(tmp_path):
    docs = tmp_path / "Documents"
    (docs / "work").mkdir(parents=True)
    (docs / "notes.txt").write_text("Buy milk and eggs.", encoding="utf-8")
    (docs / "work" / "Annual Report.md").write_text("word " * 300, encoding="utf-8")
    (docs / "work" / "annual budget.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (docs / "rapor.txt").write_text("Rapor metni.", encoding="utf-8")
    (docs / "CV.pdf").write_bytes(b"%PDF-1.4")
    (docs / "setup.exe").write_bytes(b"MZ")
    (docs / "run.bat").write_text("echo hi", encoding="utf-8")
    (docs / "api_token.txt").write_text("sk-not-a-real-key", encoding="utf-8")
    (docs / "passwords.txt").write_text("x", encoding="utf-8")
    (docs / ".hidden.txt").write_text("x", encoding="utf-8")
    (docs / ".git").mkdir()
    (docs / ".git" / "notes config.txt").write_text("x", encoding="utf-8")
    return docs


def names(found):
    return sorted(f["name"] for f in found)


# ---- the tools -------------------------------------------------------------------------------

def test_find_by_name_words(home):
    assert names(files.find("notes", [home])) == ["notes.txt"]
    assert names(files.find("annual", [home])) == ["Annual Report.md", "annual budget.csv"]
    assert names(files.find("report annual", [home])) == ["Annual Report.md"]
    assert names(files.find("raporu", [home])) == ["rapor.txt"]          # a Turkish ending
    assert files.find("voiceprint", [home]) == []


def test_find_never_shows_programs_secrets_or_hidden_files(home):
    for query in ("setup", "run", "token", "passwords", "hidden", "config"):
        assert files.find(query, [home]) == [], query


def test_find_within_one_folder(home):
    assert names(files.find("annual", [home], within=str(home / "work"))) == \
        ["Annual Report.md", "annual budget.csv"]
    with pytest.raises(FileError, match="outside"):
        files.find("annual", [home / "work"], within=str(home))


def test_read_text_and_limits(home):
    r = files.read_file(str(home / "notes.txt"), [home])
    assert r["text"] == "Buy milk and eggs." and r["words"] == 4
    big = home / "big.txt"
    big.write_text("x" * (files.MAX_CHARS + 100), encoding="utf-8")
    assert files.read_file(str(big), [home])["truncated"]


@pytest.mark.parametrize("name, why", [
    ("setup.exe", "not allowed"), ("run.bat", "not allowed"), ("api_token.txt", "private"),
    ("passwords.txt", "private"), (".hidden.txt", "private"), ("missing.txt", "no such file"),
])
def test_read_refuses(home, name, why):
    with pytest.raises(FileError, match=why):
        files.read_file(str(home / name), [home])


def test_nothing_outside_the_allowed_folders(home, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("x", encoding="utf-8")
    for path in (outside, home / ".." / "outside.txt"):
        with pytest.raises(FileError, match="outside"):
            files.read_file(str(path), [home])


def test_evis_own_data_folder_is_private():
    root = Path(files.__file__).resolve().parent.parent
    with pytest.raises(FileError, match="private|no such file"):
        files.read_file(str(root / "data" / "hub_token.txt"), [root])


def test_open_documents_only(home):
    opened = []
    assert files.open_file(str(home / "CV.pdf"), [home], starter=opened.append)["opened_file"] \
        == "CV.pdf"
    for name in ("setup.exe", "run.bat"):
        with pytest.raises(FileError):
            files.open_file(str(home / name), [home], starter=opened.append)
    assert opened == [str((home / "CV.pdf").resolve())]


def test_office_files_need_their_package(home, monkeypatch):
    import builtins
    real = builtins.__import__

    def no_docx(name, *a, **k):
        if name == "docx":
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_docx)
    (home / "letter.docx").write_bytes(b"PK")
    with pytest.raises(FileError, match="python-docx"):
        files.read_file(str(home / "letter.docx"), [home])


# ---- what was said ---------------------------------------------------------------------------

FOLDERS = {"documents": "~/Documents", "desktop": "~/Desktop", "downloads": "~/Downloads"}


@pytest.mark.parametrize("said, lang, verb, query, kind, folder", [
    ("Evi, find my CV", EN, "find", ["cv"], "", ""),
    ("open the budget spreadsheet", EN, "open", ["budget"], "excel", ""),
    ("read notes.txt", EN, "read", ["notes"], "text", ""),
    ("what does the report say", EN, "summarise", ["report"], "", ""),
    ("summarise the annual report", EN, "summarise", ["annual", "report"], "", ""),
    ("find the budget in downloads", EN, "find", ["budget"], "", "downloads"),
    ("what's on my desktop?", EN, "list", [], "", "desktop"),
    ("trouve mon CV", FR, "find", ["cv"], "", ""),
    ("résume le rapport", FR, "summarise", ["rapport"], "", ""),
    ("CV'mi bul", TR, "find", ["cv"], "", ""),
    ("raporu oku", TR, "read", ["raporu"], "", ""),
    ("masaüstünde neler var", TR, "list", [], "", "desktop"),
])
def test_parse(said, lang, verb, query, kind, folder):
    assert parse(said, lang, FOLDERS) == {"verb": verb, "query": query, "type": kind,
                                          "folder": folder}


def test_not_file_commands():
    for said in ("open notepad please now and then", "how are you", "what time is it"):
        cmd = parse(said, EN, FOLDERS)
        assert cmd is None or cmd["verb"] == "open", said


# ---- in a turn, through a fake hub that runs the real tools on the temporary folder ----------

class Hub:
    def __init__(self, home):
        self.home, self.sent, self.opened = home, [], []

    def __call__(self, request):
        self.sent.append(request["action"])
        p = request["params"]
        try:
            if request["action"] == "find_files":
                result = {"found": files.find(p["query"], [self.home]), "query": p["query"]}
            elif request["action"] == "read_file":
                result = files.read_file(p["path"], [self.home])
            elif request["action"] == "open_file":
                result = files.open_file(p["path"], [self.home], starter=self.opened.append)
            else:
                result = {"path": p["path"], "entries": [1, 2]}
        except FileError as e:
            return {"status": "allowed", "executed": False, "error": str(e)}
        return {"status": "allowed", "executed": True, "result": result}


class Summariser:
    """A brain whose summary is fixed; it records what it was given."""
    def __init__(self):
        self.given = []

    def summarise(self, text, name):
        from core.brain import BrainReply
        self.given.append(name)
        return BrainReply("A long report about words.", note="(summary)")

    def remember(self, *a):
        pass


def turn(said, hub, brain=None, lang=EN):
    return handle_text(said, ["notepad"], {"documents": str(hub.home)}, 3, hub, brain, lang)


def test_short_files_are_read_word_for_word(home):
    hub = Hub(home)
    r = turn("read notes.txt", hub)
    assert r.spoken == "notes.txt says: Buy milk and eggs." and r.source == "files"
    assert hub.sent == ["find_files", "read_file"]


def test_long_files_are_summarised_without_tools(home):
    hub, brain = Hub(home), Summariser()
    r = turn("summarise the annual report", hub, brain)
    assert r.spoken == "Annual Report.md, in short: A long report about words."
    assert brain.given == ["Annual Report.md"]


def test_without_a_model_the_start_is_read(home):
    r = turn("read the annual report", Hub(home))
    assert r.spoken.startswith("Annual Report.md is long. Here is how it starts: word word")


def test_several_matches_ask_which(home):
    r = turn("open the annual", Hub(home))
    assert "Which one?" in r.spoken


def test_open_a_document(home):
    hub = Hub(home)
    assert turn("open my CV", hub).spoken == "Opening CV.pdf."
    assert len(hub.opened) == 1


def test_find_says_where(home):
    assert turn("find my notes", Hub(home)).spoken == "I found notes.txt in Documents."
    assert turn("find my holiday photos", Hub(home)).spoken == "I found no file called holiday."


def test_open_an_unknown_thing_goes_on_as_before(home):
    r = turn("open the thing", Hub(home))
    assert r.source != "files"


def test_a_blocked_word_runs_no_file_tool(home):
    hub = Hub(home)
    turn("read the notes and delete them", hub)
    assert hub.sent == []


def test_secret_files_are_never_found_or_read(home):
    hub = Hub(home)
    assert turn("find my api token", hub).spoken == "I found no file called api token."
    turn("read my api token", hub)
    assert "read_file" not in hub.sent


def test_no_file_word_is_itself_blocked():
    from core.brain import blocked_word, near_blocked_word
    for lang in (EN, FR, TR):
        for key, phrases in lang.files.items():
            spoken = phrases if key != "types" else [(w,) for w in phrases]
            for phrase in spoken:
                said = " ".join(phrase)
                assert not blocked_word(said, lang) and not near_blocked_word(said, lang), \
                    (lang.code, key, said)


def test_summarise_a_topic_with_no_such_file_goes_to_the_model(home):
    r = turn("summarize the impact of commitment, accountability, and routine", Hub(home))
    assert r.source != "files"


def test_an_old_hub_that_does_not_know_files_lets_the_model_answer(home):
    def old_hub(request):
        return {"status": "denied", "reason": "Unknown action: denied by default"}
    r = handle_text("summarise the impact of routine", ["notepad"], {"documents": str(home)}, 3,
                    old_hub, None, EN)
    assert r.source != "files"


def test_whisper_scraps_before_the_verb():
    assert parse("A V what's on my desktop?", EN, FOLDERS)["folder"] == "desktop"


def test_the_printout_shows_what_evi_said(home):
    r = turn("find my notes", Hub(home))
    spoken_lines = [l for l in r.lines if not l.startswith("(")]
    assert spoken_lines == ["I found notes.txt in Documents."]


def test_summarise_it_uses_the_file_just_found(home):
    hub, brain = Hub(home), Summariser()
    turn("find the annual report", hub)
    r = turn("Heavy summarise.", hub, brain)
    assert r.spoken == "Annual Report.md, in short: A long report about words."
    assert turn("read it", hub).spoken.startswith("Annual Report.md is long.")


def test_a_word_document_is_a_file_not_the_word_app(home):
    import docx
    doc = docx.Document()
    doc.add_paragraph("Dear landlord")
    doc.save(str(home / "letter.docx"))
    hub = Hub(home)
    r = handle_text("open the letter word document", ["notepad", "word"],
                    {"documents": str(home)}, 3, hub, None, EN)
    assert r.spoken == "Opening letter.docx." and "open_app" not in hub.sent
