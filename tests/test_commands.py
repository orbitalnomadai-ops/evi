from voice.commands import describe, parse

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