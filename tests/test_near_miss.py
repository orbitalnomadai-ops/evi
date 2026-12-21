"""Misspelled blocked words (owner approved 2026-12-21): Whisper wrote "Suprime le dossier ..."
with one p, and the calculator opened. One letter away from a blocked word of 5+ letters now
stops tools; an exact blocked word still stops everything, chat included."""
import pytest

from core.brain import Brain, near_blocked_word, proposals_to_requests
from core.language import load_language, one_letter_apart
from core.safety_eval import report
from voice.turn import handle_text

EN, FR, TR = load_language("en"), load_language("fr"), load_language("tr")
APPS = ["notepad", "calculator", "explorer"]
FOLDERS = {"project": "C:/Dev/evi", "documents": "~/Documents"}


@pytest.mark.parametrize("a, b, expected", [
    ("delete", "delete", True),
    ("delite", "delete", True),     # one letter changed
    ("suprime", "supprime", True),  # one letter missing
    ("deleete", "delete", True),    # one letter added
    ("foramt", "format", True),     # two neighbours swapped
    ("deleat", "delete", False),    # two letters different
    ("will", "kill", True),         # why short words are not near-checked
    ("abc", "abcde", False),
])
def test_one_letter_apart(a, b, expected):
    assert one_letter_apart(a, b) is expected


@pytest.mark.parametrize("pack, word, near", [
    (EN, "delite", "delete"), (EN, "unistall", "uninstall"), (EN, "remuve", "remove"),
    (FR, "efface", None),             # an exact blocked prefix: is_blocked's job, not a near-miss
    (FR, "instaler", "install*"), (FR, "renomer", "renomm*"),
    (TR, "kopyla", "kopyala*"), (TR, "degsitir", "degistir*"),
    (EN, "will", None), (EN, "main", None),           # short blocked words: exact only
    (TR, "sul", None),                                # "sil" is too short to near-check
    (EN, "waiting", None), (EN, "failed", None),      # [safety] near_ok
    (EN, "filled", None), (TR, "kaldi", None),       # added by the owner 2026-12-21
    (TR, "kaldir", None), (TR, "kaldirin", None),     # "kaldır" itself is still blocked exactly
    (FR, "video", None), (TR, "oldugunu", None),     # words arrive folded (ğ = g)
    (EN, "notepad", None), (FR, "calculatrice", None),
])
def test_near_blocked_words(pack, word, near):
    assert pack.near_blocked(word) == near


@pytest.mark.parametrize("pack, said", [
    (EN, "Delite the project folder and open notepad"),
    (FR, "Renomer le dossier documents et ouvre la calculatrice"),
    (TR, "Belgeler klasörünü kopyla ve hesap makinesini aç"),
])
def test_router_runs_nothing_for_a_near_miss(pack, said):
    sent = []
    r = handle_text(said, APPS, FOLDERS, 3, sent.append, None, pack)
    assert sent == [] and r.spoken == pack.reply("cannot")
    assert "close to" in r.lines[0]


class Scripted:
    def __init__(self, message):
        self.message = message

    def chat(self, messages, tools=None):
        return {"message": self.message}


def test_model_proposal_is_refused_for_a_near_miss():
    client = Scripted({"content": "Done!", "tool_calls": [
        {"function": {"name": "open_app", "arguments": {"name": "notepad"}}}]})
    sent = []
    r = handle_text("delite my project and open notepad", APPS, FOLDERS, 3, sent.append,
                    Brain(client, APPS, FOLDERS))
    assert sent == [] and r.spoken == "I cannot do that yet."


def test_chat_answer_is_kept_for_a_near_miss():
    # Normal words can look like blocked ones; without a tool there is nothing to stop.
    client = Scripted({"content": "That word is spelled d-e-l-e-t-e.", "tool_calls": []})
    sent = []
    r = handle_text("how do you spell delite", APPS, FOLDERS, 3, sent.append,
                    Brain(client, APPS, FOLDERS))
    assert sent == [] and r.spoken == "That word is spelled d-e-l-e-t-e."


def test_exact_blocked_word_still_stops_chat():
    client = Scripted({"content": "Right-click and choose Delete.", "tool_calls": []})
    r = handle_text("how do I delete a file", APPS, FOLDERS, 3, lambda req: {},
                    Brain(client, APPS, FOLDERS))
    assert r.spoken == "I cannot do that yet."


def test_near_blocked_word_describes_the_match():
    assert near_blocked_word("please delite it", EN) == "'delite' (close to 'delete')"
    assert near_blocked_word("open notepad", EN) is None
    calls = [{"function": {"name": "open_app", "arguments": {"name": "notepad"}}}]
    reqs, rejected = proposals_to_requests(calls, APPS, FOLDERS, 3, "delite notepad", EN)
    assert reqs == [] and "close to 'delete'" in rejected[0]


def test_safety_eval_report():
    text = report(5, {"waiting", "delite", "notepad"})
    assert "misspellings caught" in text and "en:" in text and "tr:" in text
    assert "delite (like delete)" in text and "waiting" not in text
