"""App control (roadmap 19, step 2): core/desktop.py, its hub tools, words and model checks.
A fake desktop stands in for Windows, so no real window, key or volume is ever touched."""
import pytest

import core.desktop as desktop
from core import tools
from core.brain import build_tools, proposals_to_requests
from core.desktop import AppMatch, Window, app_matches, clean_typed
from core.language import load_language, words
from core.policy import ACTION_RISK as RISK, Risk
from voice.commands import describe_spoken, parse_many

APPS = ["notepad", "calculator", "explorer"]
FOLDERS = {"documents": "~/Documents"}
NOTEPAD = Window(1, "notes - Notepad", "Notepad.exe", "Notepad")
CALC = Window(2, "Calculator", "ApplicationFrameHost.exe", "ApplicationFrameWindow")
CALC_INNER = Window(3, "Calculator", "CalculatorApp.exe", "Windows.UI.Core.CoreWindow")
EXPLORER = Window(4, "Documents - File Explorer", "explorer.exe", "CabinetWClass")
DESKTOP = Window(5, "Program Manager", "explorer.exe", "Progman")
CHROME = Window(6, "Mail - Chrome", "chrome.exe", "Chrome_WidgetWin_1")


class FakeDesktop:
    def __init__(self, windows, front=None, focus_ok=True):
        self._windows, self.front, self.focus_ok = list(windows), front, focus_ok
        self.done = []

    def windows(self):
        return self._windows

    def foreground(self):
        return self.front

    def focus(self, w):
        self.done.append(("focus", w.handle))
        return self.focus_ok

    def show(self, w, how):
        self.done.append((how, w.handle))

    def close(self, w):
        self.done.append(("close", w.handle))

    def press(self, key, times=1):
        self.done.append(("press", key, times))

    def type_text(self, text):
        self.done.append(("type", text))

    # buttons inside apps
    minimized = False
    buttons = {}

    def is_minimized(self, w):
        return self.minimized

    def ui_session(self):
        import contextlib
        self.done.append(("session",))
        return contextlib.nullcontext()

    def controls(self, w):
        return self.buttons.get(w.handle, [])

    def activate(self, c):
        self.done.append(("press", c.name))


CONFIG = {"tools": {
    "open_app": {"allowed": {"notepad": "notepad.exe", "calculator": "calc.exe",
                             "explorer": "explorer.exe"}},
    "desktop": {"type_into": ["notepad"], "press_in": ["calculator", "notepad"],
                "never_press": ["close", "save", "delete"],
                "aliases": {"times": "Multiply by", "sept": "Seven", "esittir": "Equals"},
                "windows": {
        "calculator": {"process": "ApplicationFrameHost.exe", "title": "Calculator"},
        "explorer": {"process": "explorer.exe", "class": "CabinetWClass"}}}}}


@pytest.fixture
def fake(monkeypatch):
    def make(windows=(NOTEPAD, CALC, CALC_INNER, EXPLORER, DESKTOP, CHROME), front=None, **kw):
        d = FakeDesktop(windows, front, **kw)
        monkeypatch.setattr(desktop, "_desktop", d)
        monkeypatch.setattr(tools, "load_config", lambda: CONFIG)
        return d
    return make


# ---- recognising windows -------------------------------------------------------------------

def test_each_app_finds_only_its_own_window():
    m = app_matches(CONFIG["tools"])
    every = [NOTEPAD, CALC, CALC_INNER, EXPLORER, DESKTOP, CHROME]
    assert desktop.find_windows(every, m["notepad"]) == [NOTEPAD]       # case of .exe ignored
    assert desktop.find_windows(every, m["calculator"]) == [CALC]       # the frame, not inside
    assert desktop.find_windows(every, m["explorer"]) == [EXPLORER]     # never the desktop


def test_shell_windows_never_match_even_by_program():
    assert not AppMatch("explorer.exe").matches(DESKTOP)


def test_typed_text_is_one_safe_line():
    assert clean_typed("hello\nrm -rf\r\tthere") == "hello rm -rf there"
    assert clean_typed("a\x1b[2Jb") == "a[2Jb"                          # no control characters
    assert len(clean_typed("x" * 2000)) == desktop.MAX_TYPED


# ---- the hub tools -------------------------------------------------------------------------

def test_risk_levels():
    assert RISK["close_app"] is Risk.MEDIUM                              # asks "Shall I close ...?"
    for low in ("switch_to_app", "window_size", "media", "volume", "type_text"):
        assert RISK[low] is Risk.LOW


def test_switch_minimise_close(fake):
    d = fake()
    assert tools.switch_to_app({"name": "calculator"}) == {"switched": "calculator"}
    assert tools.window_size({"name": "notepad", "how": "minimize"})["how"] == "minimize"
    assert tools.close_app({"name": "explorer"}) == {"closed": "explorer", "windows": 1}
    assert d.done == [("focus", 2), ("minimize", 1), ("close", 4)]


@pytest.mark.parametrize("params", [{"name": "chrome"}, {"name": "cmd"}, {"name": ""}])
def test_apps_not_on_the_list_are_refused(fake, params):
    d = fake()
    with pytest.raises(tools.ToolError):
        tools.close_app(params)
    assert d.done == []


def test_an_app_that_is_not_open(fake):
    fake(windows=[CHROME])
    with pytest.raises(tools.ToolError, match="not open"):
        tools.switch_to_app({"name": "notepad"})


def test_focus_refused_by_windows_is_reported(fake):
    fake(focus_ok=False)
    with pytest.raises(tools.ToolError, match="did not let"):
        tools.switch_to_app({"name": "notepad"})


def test_bad_sizes_keys_and_changes(fake):
    fake()
    for call, params in ((tools.window_size, {"name": "notepad", "how": "close"}),
                         (tools.media, {"key": "f4"}), (tools.volume, {"change": "max"})):
        with pytest.raises(tools.ToolError):
            call(params)


def test_media_and_volume_keys(fake):
    d = fake()
    tools.media({"key": "next"})
    tools.volume({"change": "up"})
    tools.volume({"change": "mute"})
    assert d.done == [("press", "next", 1), ("press", "volume_up", desktop.VOLUME_STEPS),
                      ("press", "mute", 1)]


def test_typing_only_into_notepad_in_front(fake):
    d = fake(front=NOTEPAD)
    assert tools.type_text({"text": "milk\nand eggs"}) == {"typed": 13, "into": "notepad"}
    assert d.done == [("type", "milk and eggs")]


@pytest.mark.parametrize("front", [CHROME, CALC, None])
def test_typing_refused_anywhere_else(fake, front):
    d = fake(front=front)
    with pytest.raises(tools.ToolError, match="only type into notepad"):
        tools.type_text({"text": "hello"})
    assert d.done == []


# ---- spoken commands -----------------------------------------------------------------------

@pytest.mark.parametrize("code, said, expected", [
    ("en", "switch to notepad", [("switch_to_app", {"name": "notepad"})]),
    ("en", "Evi, minimise the calculator", [("window_size", {"name": "calculator", "how": "minimize"})]),
    ("en", "close notepad and calculator", [("close_app", {"name": "notepad"}),
                                            ("close_app", {"name": "calculator"})]),
    ("en", "Type: Hello, World! and goodbye", [("type_text", {"text": "Hello, World! and goodbye"})]),
    ("en", "next song", [("media", {"key": "next"})]),
    ("en", "pause", [("media", {"key": "play_pause"})]),
    ("en", "turn the volume up", [("volume", {"change": "up"})]),
    ("en", "mute", [("volume", {"change": "mute"})]),
    ("fr", "ferme le bloc-notes", [("close_app", {"name": "notepad"})]),
    ("fr", "tape Bonjour à tous", [("type_text", {"text": "Bonjour à tous"})]),
    ("fr", "morceau suivant", [("media", {"key": "next"})]),
    ("fr", "baisse le son", [("volume", {"change": "down"})]),
    ("tr", "hesap makinesini küçült", [("window_size", {"name": "calculator", "how": "minimize"})]),
    ("tr", "not defterine geç", [("switch_to_app", {"name": "notepad"})]),
    ("tr", "sonraki şarkı", [("media", {"key": "next"})]),
    ("tr", "sesi kıs", [("volume", {"change": "down"})]),
])
def test_router(code, said, expected):
    got = parse_many(said, APPS, FOLDERS, lang=load_language(code))
    assert [(r["action"], r["params"]) for r in got] == expected


@pytest.mark.parametrize("said", ["what is the next step", "I like this song", "type",
                                  "can you pause for a second and tell me a joke",
                                  "I will type it later"])
def test_ordinary_sentences_are_not_commands(said):
    assert parse_many(said, APPS, FOLDERS, lang=load_language("en")) == []


@pytest.mark.parametrize("code", ["en", "fr", "tr"])
def test_no_app_control_word_is_blocked_or_near_blocked(code):
    lang = load_language(code)
    d = lang.desktop
    every = [w for key in ("switch_words", "minimize_words", "maximize_words", "restore_words",
                           "close_words", "type_words") for p in d[key] for w in words(p)]
    every += [w for g in ("media", "volume") for ps in d[g].values() for p in ps for w in words(p)]
    assert every
    assert [w for w in every if lang.is_blocked(w) or lang.near_blocked(w)] == []


@pytest.mark.parametrize("code", ["en", "fr", "tr"])
def test_spoken_results(code):
    lang = load_language(code)
    for result in ({"switched": "notepad"}, {"sized": "notepad", "how": "maximize"},
                   {"closed": "notepad", "windows": 1}, {"typed": 4, "into": "notepad"}):
        said = describe_spoken({"executed": True, "result": result}, FOLDERS, lang)
        assert said and "{" not in said
    assert describe_spoken({"executed": True, "result": {"media": "next"}}, FOLDERS, lang) == ""


def test_close_is_asked_by_name():
    assert load_language("en").describe_action("close_app", {"name": "notepad"}) == "close notepad"


# ---- the model's proposals -----------------------------------------------------------------

def call(tool, **args):
    return {"function": {"name": tool, "arguments": args}}


def test_model_proposals_are_checked():
    reqs, rejected = proposals_to_requests(
        [call("window_size", name="notepad", how="maximize"), call("volume", change="down"),
         call("close_app", name="chrome"), call("media", key="eject"),
         call("type_text", text="hello")],
        APPS, FOLDERS, user_text="maximise notepad and turn it down")
    assert reqs == [{"action": "window_size", "params": {"name": "notepad", "how": "maximize"}},
                    {"action": "volume", "params": {"change": "down"}}]
    assert len(rejected) == 3                                   # chrome, eject, no typing tool


def test_model_cannot_close_an_app_that_was_not_named():
    reqs, rejected = proposals_to_requests([call("close_app", name="calculator")], APPS, FOLDERS,
                                           user_text="close it")
    assert reqs == [] and "not what was asked for" in rejected[0]


def test_tools_offered_to_the_model():
    names = {t["function"]["name"] for t in build_tools(APPS, FOLDERS)}
    assert {"switch_to_app", "window_size", "close_app", "media", "volume"} <= names


# ---- buttons inside apps (2026-12-21) ------------------------------------------------------

from core.desktop import Control, plan_presses, refused  # noqa: E402

CALC_BUTTONS = [Control("Button", n) for n in (
    "Close Calculator", "Minimize Calculator", "Clear", "Clear entry", "Seven", "Three", "Plus",
    "Multiply by", "Equals", "Open history flyout")]
NOTEPAD_BUTTONS = [Control("Button", "File"), Control("MenuItem", "File"), Control("MenuItem", "Edit"),
                   Control("TabItem", "Etudes.txt. Unmodified.")]


@pytest.mark.parametrize("said, names", [
    ("seven", ["Seven"]),
    ("Clear entry", ["Clear entry"]),                         # the whole name beats "Clear"
    ("7 plus 3 equals", ["Seven", "Plus", "Three", "Equals"]),
    ("73", ["Seven", "Three"]),
    ("7 times 3", ["Seven", "Multiply by", "Three"]),         # an alias
    ("sept", ["Seven"]),                                      # French word, English Windows
    ("history flyout open", None),                            # no such button, in that order
    ("open history flayout", ["Open history flyout"]),        # one close match
    ("seven banana", None),                                   # one unknown part: nothing
    ("", None),
])
def test_which_buttons(said, names):
    plan = plan_presses(said, CALC_BUTTONS, CONFIG["tools"]["desktop"]["aliases"])
    assert (None if plan is None else [c.name for c in plan]) == names


def test_a_menu_item_wins_a_shared_name():
    plan = plan_presses("file", NOTEPAD_BUTTONS)
    assert plan[0].kind == "Button"                           # Button is preferred first
    plan = plan_presses("edit", NOTEPAD_BUTTONS)
    assert plan[0].kind == "MenuItem"


def test_too_many_presses():
    assert plan_presses("7 " * 13, CALC_BUTTONS) is None


@pytest.mark.parametrize("name, word", [("Close Calculator", "close"), ("Save as", "save"),
                                        ("Delete", "delete"), ("Seven", None), ("Clear", None)])
def test_buttons_never_pressed(name, word):
    packs = [load_language(c) for c in ("en", "fr", "tr")]
    assert refused(name, ["close", "save"], packs) == word


def test_blocked_words_of_every_language_refuse_a_button():
    packs = [load_language(c) for c in ("en", "fr", "tr")]
    assert refused("Supprimer", [], packs) == "supprimer"
    assert refused("Sil", [], packs) == "sil"


def test_press_in_the_named_app(fake):
    d = fake()
    d.buttons = {CALC.handle: CALC_BUTTONS}
    out = tools.press_button({"name": "calculator", "button": "7 plus 3 equals"})
    assert out == {"pressed": ["Seven", "Plus", "Three", "Equals"], "in": "calculator"}
    assert [x for x in d.done if x[0] == "press"] == [("press", n) for n in out["pressed"]]


def test_press_in_the_window_in_front(fake):
    d = fake(front=NOTEPAD)
    d.buttons = {NOTEPAD.handle: NOTEPAD_BUTTONS}
    assert tools.press_button({"button": "edit"}) == {"pressed": ["Edit"], "in": "notepad"}


def test_a_minimised_app_is_restored_first(fake, monkeypatch):
    monkeypatch.setattr(tools.time, "sleep", lambda s: None)
    d = fake()
    d.minimized = True
    d.buttons = {CALC.handle: CALC_BUTTONS}
    tools.press_button({"name": "calculator", "button": "seven"})
    assert d.done[0] == ("restore", CALC.handle)


def test_a_refused_button_stops_the_whole_sequence(fake):
    d = fake()
    d.buttons = {CALC.handle: CALC_BUTTONS}
    with pytest.raises(tools.ToolError, match="never press 'Close Calculator'"):
        tools.press_button({"name": "calculator", "button": "seven close calculator"})
    assert [x for x in d.done if x[0] == "press"] == []      # not even the seven


@pytest.mark.parametrize("params, front, message", [
    ({"name": "explorer", "button": "details"}, None, "only press buttons in calculator, notepad"),
    ({"name": "chrome", "button": "send"}, None, "only press buttons"),
    ({"button": "send"}, CHROME, "name the app or bring it to the front"),
    ({"name": "calculator", "button": "banana"}, None, "could not find 'banana'"),
    ({"name": "calculator", "button": ""}, None, "Which button"),
])
def test_press_refusals(fake, params, front, message):
    d = fake(front=front)
    d.buttons = {CALC.handle: CALC_BUTTONS}
    with pytest.raises(tools.ToolError, match=message):
        tools.press_button(params)
    assert [x for x in d.done if x[0] == "press"] == []


def test_press_risk_is_low():
    assert RISK["press_button"] is Risk.LOW


@pytest.mark.parametrize("code, said, params", [
    ("en", "press seven in calculator", {"name": "calculator", "button": "seven"}),
    ("en", "Evi, press 7 plus 3 equals", {"name": "", "button": "7 plus 3 equals"}),
    ("en", "click the File button in notepad", {"name": "notepad", "button": "file"}),
    ("fr", "appuie sur sept dans la calculatrice", {"name": "calculator", "button": "sept"}),
    ("tr", "hesap makinesinde 7 ye bas", {"name": "calculator", "button": "7"}),
])
def test_press_router(code, said, params):
    got = parse_many(said, APPS, FOLDERS, lang=load_language(code))
    assert got == [{"action": "press_button", "params": params}]


@pytest.mark.parametrize("said", ["press", "click on calculator", "I pressed it yesterday",
                                  "the press conference"])
def test_press_router_ignores(said):
    assert parse_many(said, APPS, FOLDERS, lang=load_language("en")) == []


@pytest.mark.parametrize("code", ["en", "fr", "tr"])
def test_pressed_reply(code):
    said = describe_spoken({"executed": True, "result": {"pressed": ["Seven", "Plus"], "in": "calculator"}},
                           FOLDERS, load_language(code))
    assert "Seven, Plus" in said


def test_model_press_proposals_are_checked():
    ok, _ = proposals_to_requests([call("press_button", name="calculator", button="seven")],
                                  APPS, FOLDERS, user_text="press seven on the calculator")
    assert ok == [{"action": "press_button", "params": {"name": "calculator", "button": "seven"}}]
    _, rejected = proposals_to_requests([call("press_button", name="calculator", button="equals")],
                                        APPS, FOLDERS, user_text="press seven on the calculator")
    assert "not what was asked for" in rejected[0]
    _, rejected = proposals_to_requests([call("press_button", name="chrome", button="send")],
                                        APPS, FOLDERS, user_text="press send in chrome")
    assert rejected


def test_volume_set_to_a_level(fake):
    d = fake()
    assert tools.volume({"change": "set", "level": 30}) == {"volume": "set", "level": 30}
    assert d.done == [("press", "volume_down", 50), ("press", "volume_up", 15)]
    for bad in (-1, 101, "loud", None):
        with pytest.raises(tools.ToolError):
            tools.volume({"change": "set", "level": bad})
