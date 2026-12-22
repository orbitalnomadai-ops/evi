"""Notes, lists and new documents (2026-12-22): written only in EVI's folder, never overwritten,
never deleted, in the owner's own words. A temporary folder stands in for Documents/EVI."""
from datetime import datetime

import pytest

from core import notes
from core.language import load_language
from core.notes import NoteError
from voice.turn import handle_text
from voice.write_turn import parse

EN, FR, TR = load_language("en"), load_language("fr"), load_language("tr")


@pytest.fixture
def base(tmp_path):
    return notes.folder(str(tmp_path / "EVI"))


# ---- the store -------------------------------------------------------------------------------

def test_notes_are_dated_lines_newest_first(base):
    notes.add_note("first", base, datetime(2026, 12, 22, 9, 0))
    notes.add_note("second", base, datetime(2026, 12, 22, 9, 5))
    assert "- 2026-12-22 09:00  first" in (base / "Notes.md").read_text(encoding="utf-8")
    assert notes.read_notes(base)["notes"] == ["second", "first"]


def test_lists_add_read_and_tick(base):
    notes.list_add("shopping", "milk", base)
    notes.list_add("shopping", "eggs", base)
    assert notes.list_add("Shopping", "Milk", base) == {"list": "Shopping list", "already": "Milk"}
    assert notes.list_read("shopping", base)["items"] == ["milk", "eggs"]
    assert notes.list_check("shopping", "egg", base) == {"list": "Shopping list", "checked": "eggs"}
    assert notes.list_read("shopping", base)["items"] == ["milk"]
    text = (base / "Lists" / "Shopping list.md").read_text(encoding="utf-8")
    assert "- [x] eggs" in text                          # ticked, never deleted
    assert notes.list_check("shopping", "bread", base)["not_found"] == "bread"


def test_documents_are_never_overwritten(base):
    first = notes.create_document("letter to landlord", "word", base)
    second = notes.create_document("letter to landlord", "word", base)
    assert first["created"] == "Letter to landlord.docx"
    assert second["created"] == "Letter to landlord (2).docx"
    for kind, suffix in (("excel", ".xlsx"), ("powerpoint", ".pptx"), ("text", ".txt")):
        assert notes.create_document("Plan", kind, base)["created"] == "Plan" + suffix


def test_adding_text_to_a_document(base):
    import docx
    notes.create_document("letter to landlord", "word", base)
    r = notes.add_to_document("", "", base, spoken="letter to landlord the heating is broken.")
    assert r["added_to"] == "Letter to landlord.docx" and r["text"] == "the heating is broken"
    paragraphs = [p.text for p in docx.Document(str(base / "Letter to landlord.docx")).paragraphs]
    assert paragraphs[-1] == "the heating is broken"
    notes.create_document("diary", "text", base)
    notes.add_to_document("diary", "A good day.", base)
    assert (base / "Diary.txt").read_text(encoding="utf-8").endswith("A good day.\n")


@pytest.mark.parametrize("name", ["../outside", "C:/Windows/evil", "a\\b", "", "...", "x:y"])
def test_names_cannot_leave_the_folder(base, name):
    with pytest.raises(NoteError):
        notes.create_document(name, "word", base)
    with pytest.raises(NoteError):
        notes.list_add(name, "milk", base)


def test_documents_outside_the_folder_are_never_changed(base, tmp_path):
    (tmp_path / "Secret.txt").write_text("x", encoding="utf-8")
    with pytest.raises(NoteError):
        notes.add_to_document("secret", "more", base)
    assert (tmp_path / "Secret.txt").read_text(encoding="utf-8") == "x"


def test_limits(base):
    with pytest.raises(NoteError, match="too long"):
        notes.add_note("x" * 1001, base)
    with pytest.raises(NoteError, match="nothing"):
        notes.add_note("   ", base)
    with pytest.raises(NoteError):
        notes.create_document("Plan", "exe", base)


# ---- what was said ---------------------------------------------------------------------------

@pytest.mark.parametrize("said, lang, expected", [
    ("Evi, note that the plumber comes on Friday.", EN,
     {"action": "note", "text": "the plumber comes on Friday"}),
    ("read my notes", EN, {"action": "read_notes"}),
    ("Add some milk to my shopping list.", EN, {"action": "list_add", "item": "milk",
                                                "list": "shopping", "list_file": "shopping"}),
    ("What's on my shopping list?", EN, {"action": "list_read", "list": "shopping",
                                         "list_file": "shopping"}),
    ("tick milk off my shopping list", EN, {"action": "list_check", "item": "milk",
                                            "list": "shopping", "list_file": "shopping"}),
    ("Create a Word document called Letter to landlord.", EN,
     {"action": "create", "kind": "word", "name": "Letter to landlord"}),
    ("make a new spreadsheet called Budget 2027", EN,
     {"action": "create", "kind": "excel", "name": "Budget 2027"}),
    ("Ajoute du lait à ma liste de courses.", FR, {"action": "list_add", "item": "lait",
                                                   "list": "courses", "list_file": "shopping"}),
    ("Crée un document Word appelé Lettre au propriétaire.", FR,
     {"action": "create", "kind": "word", "name": "Lettre au propriétaire"}),
    ("Yarın Ahmet'i ara diye not al.", TR, {"action": "note", "text": "Yarın Ahmet'i ara"}),
    ("Alışveriş listesinde ne var?", TR, {"action": "list_read", "list": "Alışveriş",
                                          "list_file": "shopping"}),
    ("Kira adında bir Word belgesi oluştur.", TR, {"action": "create", "name": "Kira",
                                                   "kind": "word"}),
])
def test_parse(said, lang, expected):
    assert parse(said, lang) == expected


def test_other_sentences_are_not_writing():
    for said in ("open notepad", "what time is it", "find my CV", "add 2 and 3"):
        assert parse(said, EN) is None, said


def test_no_writing_word_is_itself_blocked():
    from core.brain import blocked_word, near_blocked_word
    from core.language import words
    for lang in (EN, FR, TR):
        for key, value in lang.writing.items():
            phrases = value if isinstance(value, list) else \
                [n for names in value.values() for n in names]
            for phrase in phrases:
                said = " ".join(w for w in words(phrase.replace("{", " ").replace("}", " "))
                                if w not in ("text", "item", "list", "name", "kind", "spoken"))
                assert not blocked_word(said, lang) and not near_blocked_word(said, lang), \
                    (lang.code, key, phrase)


# ---- in a turn, through a fake hub that runs the real store on the temporary folder ----------

class Hub:
    def __init__(self, base):
        self.base, self.sent = base, []

    def __call__(self, request):
        from core import tools
        self.sent.append(request["action"])
        tools._writing_folder = lambda: self.base       # the real tool code, temporary folder
        try:
            return {"status": "allowed", "executed": True,
                    "result": tools.TOOLS[request["action"]](request["params"])}
        except tools.ToolError as e:
            return {"status": "allowed", "executed": False, "error": str(e)}


@pytest.fixture
def hub(base, monkeypatch):
    from core import tools
    monkeypatch.setattr(tools, "_writing_folder", lambda: base)
    return Hub(base)


def turn(said, hub, lang=EN):
    return handle_text(said, ["notepad"], {}, 3, hub, None, lang)


def test_spoken_notes_and_lists(hub):
    assert turn("note that the plumber comes on Friday", hub).spoken == \
        "Noted: the plumber comes on Friday"
    assert turn("read my notes", hub).spoken == "Your last notes: the plumber comes on Friday."
    assert turn("add milk to my shopping list", hub).spoken == "Added milk to your shopping list."
    assert turn("ajoute des oeufs à ma liste de courses", hub, FR).spoken == \
        "J'ai ajouté oeufs à votre liste de courses."
    assert turn("what's on my shopping list", hub).spoken == \
        "Your shopping list has 2 items: milk, oeufs."
    assert turn("tick milk off my shopping list", hub).spoken == \
        "Ticked milk off your shopping list."


def test_spoken_new_document_and_dictation(hub):
    r = turn("create a Word document called letter to landlord", hub)
    assert r.spoken == "I made Letter to landlord.docx, in the EVI folder in Documents."
    assert r.source == "writing"
    r = turn("add to my letter to landlord the heating is broken", hub)
    assert r.spoken == "Added to Letter to landlord.docx."


def test_a_blocked_word_writes_nothing(hub, base):
    turn("note that I must delete the old photos", hub)
    turn("add send the parcel to my to do list", hub)
    assert hub.sent == [] and not (base / "Notes.md").exists()


def test_a_problem_is_said(hub):
    r = turn("add to my diary it was a good day", hub)
    assert r.spoken.startswith("I could not do that:")
