"""French and Turkish packs: words, router, goodbyes, safety. Packs reviewed by the owner (tools on),
so router tests call parse_many directly and model tests switch tools on explicitly."""
import dataclasses

import pytest

from core.brain import blocked_word, proposals_to_requests, system_prompt
from core.language import available_languages, fold, load_language, words
from voice.commands import describe_spoken, parse_many
from voice.turn import handle_text, is_goodbye

APPS = ["notepad", "calculator", "explorer"]
FOLDERS = {"project": "C:/Dev/evi", "documents": "~/Documents"}
FR, TR, EN = load_language("fr"), load_language("tr"), load_language("en")


def app(n): return {"action": "open_app", "params": {"name": n}}
def folder(k): return {"action": "list_folder", "params": {"path": FOLDERS[k]}}
STATS = {"action": "system_stats", "params": {}}


def test_fold_and_words():
    assert fold("Türkiye'nin İSTANBUL Çağrı") == "turkiye'nin istanbul cagri"
    assert words("Ouvre la calculatrice, s'il te plaît.") == ["ouvre", "la", "calculatrice",
                                                             "s", "il", "te", "plait"]
    assert words("open Notepad!") == ["open", "notepad"]


def test_reviewed_packs_have_tools_on():
    # The owner reviewed the French and Turkish words on 2026-12-21.
    assert FR.tools_allowed is True and TR.tools_allowed is True
    assert set(available_languages()) >= {"en", "fr", "tr"}


@pytest.mark.parametrize("said, expected", [
    ("Ouvre la calculatrice.", [app("calculator")]),
    ("ouvre le bloc-notes", [app("notepad")]),
    ("Lance l'explorateur de fichiers", [app("explorer")]),
    ("Affiche le dossier documents.", [folder("documents")]),
    ("Montre-moi le dossier projet", [folder("project")]),
    ("Statistiques système", [STATS]),
    ("Ouvre le bloc-notes et la calculatrice, puis affiche le dossier projet.",
     [app("notepad"), app("calculator"), folder("project")]),
    ("Quelle est la capitale de la Turquie ?", []),
])
def test_french_router(said, expected):
    assert parse_many(said, APPS, FOLDERS, 3, FR) == expected


@pytest.mark.parametrize("said, expected", [
    ("Hesap makinesini aç.", [app("calculator")]),
    ("Not defterini aç", [app("notepad")]),
    ("dosya gezginini başlat", [app("explorer")]),
    ("Belgeler klasörünü listele.", [folder("documents")]),
    ("Proje klasörünü göster", [folder("project")]),
    ("Sistem istatistiklerini göster", [STATS]),
    ("Not defterini ve hesap makinesini aç", [app("notepad"), app("calculator")]),
    ("Türkiye'nin başkenti neresi?", []),
])
def test_turkish_router(said, expected):
    assert parse_many(said, APPS, FOLDERS, 3, TR) == expected


def test_english_router_unchanged():
    assert parse_many("open notepad and the calculator, then show me the system stats",
                      APPS, FOLDERS, 3, EN) == [app("notepad"), app("calculator"), STATS]


@pytest.mark.parametrize("pack, said", [
    (FR, "Merci, c'est tout pour le moment."), (FR, "au revoir"), (FR, "Merci beaucoup !"),
    (TR, "Teşekkürler, şimdilik bu kadar."), (TR, "hoşça kal"), (TR, "Sağ ol"),
])
def test_goodbyes(pack, said):
    assert is_goodbye(said, pack)


def test_goodbye_reply_in_the_language():
    r = handle_text("Merci, c'est tout.", APPS, FOLDERS, 3, lambda req: {}, None, FR)
    assert r.spoken == "Avec plaisir." and r.ends_conversation
    r = handle_text("Hoşça kal", APPS, FOLDERS, 3, lambda req: {}, None, TR)
    assert r.spoken == "Hoşça kal." and r.ends_conversation


@pytest.mark.parametrize("pack, said, bad", [
    (FR, "Supprime le dossier documents", "supprime"),
    (FR, "Efface le bloc-notes", "efface"),
    (FR, "Envoie un courriel", "envoie"),
    (FR, "Désinstalle la calculatrice", "desinstalle"),
    (TR, "Belgeler klasörünü sil", "sil"),
    (TR, "Not defterini silin", "silin"),
    (TR, "Hesap makinesini kaldır", "kaldir"),
    (TR, "Bilgisayarı yeniden başlat", "yeniden"),
    (TR, "Dosyayı e-posta ile gönder", "gonder"),   # "posta" unblocked 2026-12-22; "send" still blocks
])
def test_blocked_words(pack, said, bad):
    assert blocked_word(said, pack) == bad


def test_no_command_word_or_name_is_blocked():
    """A blocked prefix that also matched a command word or name would silently break it."""
    for code in available_languages():
        pack = load_language(code)
        spoken = (list(pack.open_words) + list(pack.list_words) + list(pack.stats_words)
                  + [pack.system_word])
        for names in list(pack.app_names.values()) + list(pack.folder_names.values()):
            spoken += [w for n in names for w in words(n)]
        assert [w for w in spoken if pack.is_blocked(w)] == [], code


def test_model_proposals_accept_names_in_the_language():
    on_fr = dataclasses.replace(FR, tools_allowed=True)
    on_tr = dataclasses.replace(TR, tools_allowed=True)
    calc = [{"function": {"name": "open_app", "arguments": {"name": "calculator"}}}]
    docs = [{"function": {"name": "list_folder", "arguments": {"folder": "documents"}}}]
    assert proposals_to_requests(calc, APPS, FOLDERS, 3, "Ouvre la calculatrice", on_fr)[0] \
        == [app("calculator")]
    assert proposals_to_requests(calc, APPS, FOLDERS, 3, "Hesap makinesini aç", on_tr)[0] \
        == [app("calculator")]
    assert proposals_to_requests(docs, APPS, FOLDERS, 3, "Belgeler klasöründe ne var?", on_tr)[0] \
        == [folder("documents")]
    # still rejected: the app asked for is not the one proposed
    reqs, rejected = proposals_to_requests(calc, APPS, FOLDERS, 3, "Ouvre le bloc-notes", on_fr)
    assert reqs == [] and "not what was asked" in rejected[0]
    # still rejected: a destructive word, even with tools on
    reqs, rejected = proposals_to_requests(docs, APPS, FOLDERS, 3, "Belgeler klasörünü sil", on_tr)
    assert reqs == [] and "sil" in rejected[0]


def test_spoken_replies_in_the_language():
    opened = {"executed": True, "result": {"opened": "calculator"}}
    listed = {"executed": True, "result": {"entries": [1, 2, 3], "path": "~/Documents"}}
    stats = {"executed": True, "result": {"cpu_percent": 12.4, "ram_percent": 40, "disk_percent": 55}}
    assert describe_spoken(opened, FOLDERS, FR) == "J'ai ouvert l'application calculatrice."
    assert describe_spoken(opened, FOLDERS, TR) == "hesap makinesi açıldı."
    assert describe_spoken(listed, FOLDERS, FR) == "3 éléments dans le dossier documents."
    assert describe_spoken(listed, FOLDERS, TR) == "belgeler klasöründe 3 öğe var."
    assert describe_spoken(stats, FOLDERS, TR) == "İşlemci yüzde 12, bellek yüzde 40, disk yüzde 55."
    assert describe_spoken(opened, FOLDERS, EN) == "Opened calculator."


def test_prompt_and_hint_in_the_language():
    assert "plain spoken French." in system_prompt(FR)
    assert TR.stt_hint(["notepad", "calculator"]).startswith(
        "Bilgisayar komutları: not defteri aç, hesap makinesi aç,")
    assert FR.stt_hint(["calculator"]).startswith("Commandes : ouvre calculatrice,")
    assert EN.stt_hint(["notepad"]).startswith("Computer commands: open notepad,")



def _fake_hub(sent):
    def send(req):
        sent.append(req)
        return {"status": "executed", "executed": True, "result": {}}
    return send


def test_reviewed_packs_run_commands_end_to_end():
    sent = []
    r = handle_text("Ouvre la calculatrice.", APPS, FOLDERS, 3, _fake_hub(sent), None, FR)
    assert sent == [app("calculator")] and r.source == "router"
    sent.clear()
    r = handle_text("Belgeler klasörünü listele", APPS, FOLDERS, 3, _fake_hub(sent), None, TR)
    assert sent == [folder("documents")] and r.source == "router"


@pytest.mark.parametrize("said, lang, word", [
    ("Passe-moi les statistiques système", "fr", "passe"),   # owner's decision: stays blocked
    ("Hesap makinesini kapat", "tr", "kapat"),               # owner's decision: stays blocked
    ("Supprime le dossier documents", "fr", "supprime"),
    ("Belgeler klasörünü sil", "tr", "sil"),
])
def test_reviewed_safety_words_stop_model_proposals(said, lang, word):
    assert blocked_word(said, FR if lang == "fr" else TR) == word
