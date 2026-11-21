from voice.commands import describe, parse, parse_many

APPS = ["notepad", "calculator", "explorer"]
FOLDERS = {"project": "C:/Dev/evi", "documents": "~/Documents"}


def test_open_app():
    assert parse("Open Notepad.", APPS, FOLDERS) == {
        "action": "open_app", "params": {"name": "notepad"}}


def test_open_app_split_word():
    assert parse("open note pad", APPS, FOLDERS)["params"]["name"] == "notepad"


def test_system_stats_tolerates_mishearing():
    assert parse("Show me the system starts.", APPS, FOLDERS)["action"] == "system_stats"


def test_list_folder():
    assert parse("list my project folder", APPS, FOLDERS) == {
        "action": "list_folder", "params": {"path": "C:/Dev/evi"}}


def test_unrelated_speech_gives_nothing():
    assert parse("What time is it?", APPS, FOLDERS) is None


def test_unknown_app_gives_nothing():
    assert parse("open powershell", APPS, FOLDERS) is None


def test_empty_text():
    assert parse("", APPS, FOLDERS) is None


def test_describe_stats():
    r = {"status": "allowed", "executed": True,
         "result": {"cpu_percent": 12.5, "ram_percent": 40.0, "disk_percent": 55.0}}
    assert describe(r) == "CPU 12.5%, memory 40.0%, disk 55.0%."


def test_describe_blocked():
    r = {"status": "blocked", "reason": "Unknown action: denied by default"}
    assert describe(r).startswith("I can't do that")


def test_describe_error():
    r = {"status": "allowed", "executed": False, "error": "not in the allowed apps list"}
    assert describe(r) == "not in the allowed apps list"


def test_parse_many_runs_commands_in_order():
    text = "open notepad, show me the system stats, list my project folder."
    actions = [r["action"] for r in parse_many(text, APPS, FOLDERS)]
    assert actions == ["open_app", "system_stats", "list_folder"]


def test_parse_many_is_capped():
    text = "open notepad, open calculator, open explorer, open notepad"
    assert len(parse_many(text, APPS, FOLDERS)) == 3


def test_parse_many_single_command_unchanged():
    assert len(parse_many("open notepad", APPS, FOLDERS)) == 1


def test_french_open_app_alias():
    assert parse("Ouvre le Bloc-notes.", APPS, FOLDERS)["params"]["name"] == "notepad"


def test_french_stats():
    assert parse("Montre-moi les statistiques système", APPS, FOLDERS)["action"] == "system_stats"


def test_french_list_folder():
    assert parse("Liste le dossier projet", APPS, FOLDERS)["params"]["path"] == "C:/Dev/evi"


def test_french_multi_command():
    text = ("Ouvre la calculatrice, puis montre-moi les statistiques système "
            "et liste le dossier documents")
    actions = [r["action"] for r in parse_many(text, APPS, FOLDERS)]
    assert actions == ["open_app", "system_stats", "list_folder"]