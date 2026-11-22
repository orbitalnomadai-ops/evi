from voice.commands import describe, describe_spoken, parse, parse_many

APPS = ["notepad", "calculator", "explorer"]
FOLDERS = {"project": "C:/Dev/evi", "documents": "~/Documents"}


def actions(text, limit=3):
    return [(r["action"], r["params"]) for r in parse_many(text, APPS, FOLDERS, limit)]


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


def test_three_commands_in_one_sentence_run_in_order():
    text = "open notepad, show me the system stats, list my project folder."
    assert [a for a, _ in actions(text)] == ["open_app", "system_stats", "list_folder"]


def test_commands_are_capped():
    text = "open notepad, open calculator, open explorer, open notepad"
    assert len(actions(text)) == 3
    assert len(actions(text, limit=4)) == 4


def test_second_item_reuses_the_verb():
    assert actions("open notepad and calculator") == [
        ("open_app", {"name": "notepad"}), ("open_app", {"name": "calculator"})]


def test_long_natural_sentence():
    text = ("Hey, could you please open notepad for me, and then show me the "
            "system stats, and after that list my documents folder.")
    assert [a for a, _ in actions(text)] == ["open_app", "system_stats", "list_folder"]


def test_chatter_between_commands_is_ignored():
    assert [a for a, _ in actions("um, open notepad, okay, thanks, open calculator")] == [
        "open_app", "open_app"]


def test_verb_is_not_reused_after_unrelated_clause_with_unknown_app():
    assert actions("open notepad and powershell") == [("open_app", {"name": "notepad"})]


def test_single_command_unchanged():
    assert len(actions("open notepad")) == 1


def test_no_command_in_long_chat():
    assert actions("I was thinking about my day and what we should do tomorrow") == []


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


def test_spoken_stats_rounds_and_has_no_symbols():
    r = {"status": "allowed", "executed": True,
         "result": {"cpu_percent": 56.2, "ram_percent": 21.7, "disk_percent": 50.7}}
    assert describe_spoken(r) == "CPU 56 percent, memory 22 percent, disk 51 percent."


def test_spoken_folder_uses_the_friendly_name_not_the_path():
    r = {"status": "allowed", "executed": True,
         "result": {"path": "C:\\Users\\me\\Documents", "entries": [1] * 27}}
    assert describe_spoken(r, FOLDERS) == "27 items in the documents folder."


def test_spoken_folder_singular_and_unknown_path():
    r = {"status": "allowed", "executed": True,
         "result": {"path": "D:\\other", "entries": [1]}}
    assert describe_spoken(r, FOLDERS) == "1 item in that folder."


def test_spoken_project_folder():
    r = {"status": "allowed", "executed": True,
         "result": {"path": "C:\\Dev\\evi", "entries": [1] * 5}}
    assert describe_spoken(r, FOLDERS) == "5 items in the project folder."


def test_spoken_blocked_is_short():
    assert describe_spoken({"status": "blocked", "reason": "Unknown action"}) == "I can't do that."