"""Language packs: every word EVI needs in one language, read from config/languages/<code>.toml.

Adding a language means adding one file, not changing code. A pack is checked when it is
loaded: a missing key stops EVI with a clear message instead of failing mid-conversation.

All comparisons use fold(): lower case, accents removed (é = e, ş = s, ı = i), so a word
written with or without accents, by Whisper or in a pack, still matches.
"""
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from core.config import ROOT

LANGUAGE_DIR = ROOT / "config" / "languages"

def _desktop_words(table: dict) -> dict:
    """[desktop] of a pack, folded: verbs as tuples, media/volume as {key: (phrases)}."""
    out = {key: tuple(_fold_all(table.get(key, [])))
           for key in ("switch_words", "minimize_words", "maximize_words", "restore_words",
                       "close_words", "type_words", "press_words", "press_skip")}
    for group in ("media", "volume"):
        out[group] = {k: tuple(_phrase(p) for p in v) for k, v in table.get(group, {}).items()}
    return out


def _prayer_words(table: dict) -> dict:
    """[prayer] of a pack: command phrases folded; spoken names, units and clock kept as written."""
    out = {key: tuple(_phrase(p) for p in table.get(key, []))
           for key in ("next", "today", "when", "where", "set_place", "find_online", "check_online",
                       "now", "now_lead")}
    out["names"] = {k: tuple(_phrase(p) for p in v) for k, v in table.get("names", {}).items()}
    out["say"] = dict(table.get("say", {}))
    out["units"] = dict(table.get("units", {}))
    out["clock"] = table.get("clock", "24h")
    return out


REMINDER_LISTS = ("remind", "reminder_nouns", "timer", "cancel", "list", "left", "all", "half",
                  "duration_markers", "after_words", "clock_markers", "hour_fillers",
                  "clock_suffixes", "am_words", "pm_words", "tomorrow", "day_after", "today",
                  "connectors", "trailing", "snooze", "every", "daily", "daily_am", "daily_pm",
                  "weekdays", "day_markers", "day_after_markers")


FILE_LISTS = ("find", "open", "read", "summarise", "list", "fillers", "in_words", "say_after")
FILE_TYPES = ("pdf", "word", "excel", "powerpoint", "text", "image", "audio", "video")


def _file_words(table: dict) -> dict:
    """[files] of a pack: verbs and fillers as tuples of folded words, longest first; [files.types]
    maps spoken type words ("pdf", "word", "photo") to a type group."""
    if not table:
        return {}
    out = {key: tuple(sorted((tuple(words(p)) for p in table.get(key, []) if words(p)),
                             key=lambda x: -len(x))) for key in FILE_LISTS}
    out["types"] = {w: group for group in FILE_TYPES
                    for spoken in table.get("types", {}).get(group, []) for w in words(spoken)}
    return out


def _reminder_words(table: dict) -> dict:
    """[reminders] of a pack. Phrases become (folded words, prefix): a trailing * lets the last
    word have any ending (Turkish "hatirlat*" for hatirlat, hatirlatir, hatirlatici)."""
    if not table:
        return {}

    def phrases(items) -> tuple:
        out = []
        for p in items:
            ws = tuple(words(p.rstrip("*")))
            if ws:
                out.append((ws, p.endswith("*")))
        return tuple(sorted(out, key=lambda x: -len(x[0])))

    out = {key: phrases(table.get(key, [])) for key in REMINDER_LISTS}
    out["units"] = {u: phrases(v) for u, v in table.get("units", {}).items()}
    out["ampm_after"] = {k: phrases(v) for k, v in table.get("ampm_after", {}).items()}
    out["numbers"] = {fold(k): int(v) for k, v in table.get("numbers", {}).items()}
    out["fixed"] = tuple(((tuple(words(k)), False), int(v))
                         for k, v in sorted(table.get("fixed", {}).items(), key=lambda x: -len(x[0])))
    out["clock_words"] = tuple(((tuple(words(k)), False), v)
                               for k, v in table.get("clock_words", {}).items())
    out["swap"] = {fold(k): v for k, v in table.get("swap", {}).items()}
    out["say"] = dict(table.get("say", {}))
    out["months"] = list(table.get("months", []))
    days = table.get("days", {})              # [reminders.days] monday = [...], ...
    order = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    out["weekday_names"] = tuple(phrases(days.get(d, [])) for d in order)
    plurals = table.get("days_plural", {})
    out["weekday_plurals"] = tuple(phrases(plurals.get(d, [])) for d in order)
    out["day_names"] = list(table.get("day_names", []))
    return out


REPLY_KEYS = ("ready", "not_understood", "welcome", "goodbye", "cannot", "blocked",
              "needs_confirmation", "opened", "item_one", "item_many", "in_named_folder",
              "in_that_folder", "folder_count", "stats", "done", "nothing_done",
              "hub_down", "llm_down", "switched", "religious", "sourced",
              "went_online", "went_offline", "cap_reached", "use_online", "use_offline",
              "spend_report", "no_online", "cents", "dollars", "ruling_note",
              "offer_online", "stay_local",
              "stopped", "resumed", "is_stopped", "confirm_ask", "declined", "pin_ask",
              "pin_typed_only", "pin_wrong", "pin_wait", "expired",
              "switched_to", "minimized", "maximized", "restored", "closed_app", "typed_into",
              "pressed", "prayer_now", "prayer_soon", "prayer_at", "prayer_next", "prayer_today",
              "prayer_where", "prayer_where_unknown", "prayer_near", "prayer_moved",
              "prayer_place_set", "prayer_online_found",
              "prayer_online_failed", "prayer_online_off", "prayer_check_same", "prayer_check_differ",
              "prayer_current", "prayer_after_sunrise",
              "reminder_set", "reminder_set_bare", "timer_set", "reminder_due", "reminder_due_bare",
              "timer_done", "reminder_missed", "reminder_missed_bare", "reminders_list",
              "reminder_item", "timer_item", "reminders_none", "cancelled", "which_one",
              "need_time", "need_duration", "too_far", "timer_too_long", "too_many",
              "voice_not_recognised", "voice_not_recognised_stopped",
              "snooze_set", "snooze_nothing", "repeat_need_time", "repeat_unsupported",
              "routine_time_date", "routine_prayers_left", "routine_prayers_done",
              "routine_reminders_today", "routine_reminders_tomorrow",
              "routine_no_reminders_today", "routine_no_reminders_tomorrow", "routine_failed",
              "routine_step_open", "routine_stopped", "routine_ask", "routine_named",
              "routine_declined", "routine_starting",
              "files_found", "files_found_one", "files_none", "files_which", "file_opened",
              "file_says", "file_summary", "file_too_long", "file_refused", "file_in",
              "file_need_name", "file_empty",
              "note_added", "notes_none", "notes_read", "list_added", "list_already",
              "list_empty", "list_items", "list_items_one", "list_checked", "list_not_found", "list_name",
              "doc_created", "doc_added", "write_refused",
              "web_opened", "web_searched", "web_refused",
              "clipboard_empty", "locking", "dark_on", "dark_off", "brightness_set",
              "system_refused", "calendar_none", "calendar_items", "calendar_one",
              "word_added", "cell_set", "cell_is", "cell_empty", "pdf_saved", "office_refused",
              "mail_none", "mail_one", "mail_some", "mail_from", "mail_drafted",
              "search_none", "search_found", "search_found_one", "screen_empty",
              "mail_drafted_with", "mail_need_file", "workflow_unknown", "workflow_too_long",
              "workflow_failed", "workflow_rest_cancelled")

NEAR_MIN_LETTERS = 5     # blocked words/prefixes this long also catch near-misses ("suprime");
                         # measured 2026-12-21 with core.safety_eval: 4 letters caught "will" as "kill"
SWITCH_MAX_WORDS = 6     # "Evi, speak French" is short; a longer sentence is a question, not a switch
CONNECTION_MAX_WORDS = 8  # "Evi, go offline" / "how much did I spend this month?" are short
ANSWER_MAX_WORDS = 4      # "yes please", "non merci": a longer sentence is a new question
CONTROL_MAX_WORDS = 6     # "Evi, stop everything now" is short; longer sentences are not a stop
CALL_WORDS = frozenset({"evi", "evie", "eve", "hey", "ok", "okay", "please"})   # around "stop"
SWITCH_NAME_ONLY_WORDS = 3   # "English!" or "Français, Evi" switches even without a verb

REQUIRED = {
    "language": ("code", "name", "whisper", "tools_allowed"),
    "router": ("open_words", "list_words", "stats_words", "system_word", "clause_words",
               "stt_hint"),
    "conversation": ("goodbye_phrases", "thanks_words"),
    "safety": ("blocked_words",),
    "religion": ("words",),
    "replies": REPLY_KEYS,
}


def fold(text: str) -> str:
    """Lower case without accent marks: 'Türkiye' -> 'turkiye', 'İSTANBUL' -> 'istanbul'."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return text.casefold().replace("ı", "i")


def words(text: str) -> list[str]:
    """Folded words; anything that is not a letter or digit separates words."""
    return re.findall(r"[^\W_]+", fold(text))


def one_letter_apart(a: str, b: str) -> bool:
    """True if a and b are equal or differ by one letter added, missing or changed, or by two
    neighbouring letters swapped ("suprime"/"supprime", "delite"/"delete", "foramt"/"format")."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return (len(diff) == 2 and diff[1] == diff[0] + 1
                and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1:]


def _any_of(phrases) -> str:
    return "|".join(re.escape(p) for p in phrases)


def _phrase(text: str) -> str:
    """How a goodbye phrase is compared: folded, apostrophes removed ('c'est tout' -> 'cest tout')."""
    return " ".join(words(text.replace("'", "").replace("’", "")))


@dataclass(frozen=True)
class LanguagePack:
    code: str
    name: str
    whisper: str
    tools_allowed: bool
    open_words: tuple
    list_words: tuple
    stats_words: tuple
    system_word: str
    clause_words: tuple
    stt_hint_template: str
    goodbye_phrases: tuple
    thanks_words: tuple
    blocked_words: frozenset
    replies: dict
    verb_last: bool = False                  # Turkish: "hesap makinesini aç" (verb at the end)
    blocked_prefixes: tuple = ()             # any word starting with one of these is blocked
    app_names: dict = field(default_factory=dict)      # config name -> names in this language
    folder_names: dict = field(default_factory=dict)
    hint_item: str = "open {app}"            # one item of the Whisper hint, e.g. "{app} aç"
    tts_voice: str | None = None             # Piper voice; None = [voice] tts_voice in evi.toml
    sounds: dict = field(default_factory=dict)   # [sounds]: word -> exact sounds for Piper
    switch_verbs: tuple = ()                 # "speak", "parle", "konuş" ...
    switch_names: dict = field(default_factory=dict)     # target code -> language names
    switch_whole: dict = field(default_factory=dict)     # target code -> names matched as whole words
    switch_example: str = ""                 # e.g. "parle turc": the model tells the owner to say it
    made_up_phrases: tuple = ()              # "thanks for watching": Whisper invents these from noise
    near_ok: frozenset = frozenset()         # normal words that look like a blocked word ("waiting")
    religion_words: frozenset = frozenset()  # "quran", "namaz": the question never reaches the model
    religion_prefixes: tuple = ()            # "pray" (prayer, praying), "namaz" (namazı)
    question_words: frozenset = frozenset()  # ignored by the scripture search ("what", "say")
    control: dict = field(default_factory=dict)       # "stop"/"resume" -> (phrases, alone words)
    action_names: dict = field(default_factory=dict)  # "write_file" -> "write the file"
    desktop: dict = field(default_factory=dict)       # app control words, see [desktop] in a pack
    prayer: dict = field(default_factory=dict)        # prayer-time words, see [prayer] in a pack
    reminders: dict = field(default_factory=dict)     # reminder and timer words, see [reminders]
    files: dict = field(default_factory=dict)         # find / open / read words, see [files]
    writing: dict = field(default_factory=dict)       # notes, lists, new documents, see [writing]
    about: dict = field(default_factory=dict)         # questions about EVI itself, see [about]
    web: dict = field(default_factory=dict)           # websites and web searches, see [web]
    system: dict = field(default_factory=dict)        # clipboard, lock, dark mode, see [system]
    office: dict = field(default_factory=dict)        # Word, Excel, calendar, see [office]
    search: tuple = ()                                # "which document mentions {query}", [search]
    workflow: dict = field(default_factory=dict)      # joining words ("then"), see [workflow]
    ruling_words: tuple = ()                 # "halal", "caiz": a quoted answer adds ruling_note
    connection: dict = field(default_factory=dict)   # "online"/"offline"/"spend" -> phrases
    decimal: str = "."                       # "1,25 dollars" in French and Turkish

    @property
    def clause_split(self) -> re.Pattern:
        """Splits a (folded) sentence into commands at punctuation or linking words."""
        return re.compile(r"[,.;?!]|\b(?:" + _any_of(self.clause_words) + r")\b", re.IGNORECASE)

    @property
    def goodbye(self) -> re.Pattern:
        return re.compile(r"\b(?:" + _any_of(self.goodbye_phrases) + r")\b")

    def reply(self, key: str, **values) -> str:
        """A fixed sentence, with {placeholders} filled in."""
        return self.replies[key].format(**values)

    def names_for_app(self, app: str) -> list[str]:
        """Every way to say this app: the config name plus this language's names."""
        return [app] + list(self.app_names.get(app, ()))

    def names_for_folder(self, folder: str) -> list[str]:
        return [folder] + list(self.folder_names.get(folder, ()))

    def say_app(self, app: str) -> str:
        """The name EVI says out loud: the first name in this language, else the config name."""
        return (self.app_names.get(app) or [app])[0]

    def say_folder(self, folder: str) -> str:
        return (self.folder_names.get(folder) or [folder])[0]

    def stt_hint(self, apps) -> str:
        """Vocabulary hint for Whisper: 'Computer commands: open notepad, open calculator, ...'"""
        open_list = ", ".join(self.hint_item.format(app=self.say_app(app)) for app in apps)
        return self.stt_hint_template.format(open_list=open_list)

    def made_up(self, text: str, apps) -> str | None:
        """Why a transcript is probably invented by Whisper rather than said, or None.

        Measured 2026-12-14: on fan noise Whisper wrote its own hint back ("Computer commands open
        notepad.") and "Thanks for watching!"; the first one ran a command. Whisper's confidence
        numbers did not separate these from the owner's real speech, so the words are checked:
        - the hint's opening ("computer commands open"): every echo measured started with it, and
          real requests never do (checking any run of hint words would block "open notepad,
          open calculator, open explorer");
        - a phrase from [router] made_up."""
        said = _phrase(text).split()
        if not said:
            return None
        hint = _phrase(self.stt_hint(apps)).split()
        opening = hint[:len(words(self.stt_hint_template.split(":")[0])) + 1]
        joined = f" {' '.join(said)} "
        if opening and f" {' '.join(opening)} " in joined:
            return "Whisper repeated its hint"
        if any(f" {p} " in joined for p in self.made_up_phrases):
            return "a sentence Whisper makes up from noise"
        return None

    def is_blocked(self, word: str) -> bool:
        return word in self.blocked_words or word.startswith(self.blocked_prefixes)

    def connection_command(self, text: str) -> str | None:
        """'online', 'offline' or 'spend' for a short spoken command ("Evi, go offline"), or None."""
        said = _phrase(text)
        if not said or len(said.split()) > CONNECTION_MAX_WORDS:
            return None
        padded = f" {said} "
        for command in ("offline", "online", "spend"):
            if any(f" {p} " in padded for p in self.connection.get(command, ())):
                return command
        return None

    def control_command(self, text: str) -> str | None:
        """'stop' or 'resume' for "Evi, stop everything" / "Stop!" / "Evi, resume", else None.
        A phrase may sit in a short sentence; a single word ("stop") must be all that was said."""
        said = _phrase(text)
        if not said or len(said.split()) > CONTROL_MAX_WORDS:
            return None
        padded = f" {said} "
        bare = " ".join(w for w in said.split() if w not in CALL_WORDS)
        for command in ("stop", "resume"):
            phrases, alone = self.control.get(command, ((), ()))
            if any(f" {p} " in padded for p in phrases) or bare in alone:
                return command
        return None

    def describe_action(self, action: str, params: dict) -> str:
        """How EVI names an action when asking: 'write the file notes.txt'."""
        name = self.action_names.get(action, action.replace("_", " "))
        target = params.get("name") or params.get("path") or ""
        target = str(target).replace("\\", "/").rstrip("/").split("/")[-1]
        return f"{name} {target}".strip()

    def yes_or_no(self, text: str) -> str | None:
        """'yes' or 'no' for a short answer to EVI's question ("yes please", "non"), else None."""
        said = _phrase(text)
        if not said or len(said.split()) > ANSWER_MAX_WORDS:
            return None
        padded = f" {said} "
        for answer in ("no", "yes"):          # "no, thanks" and "yes no" count as no
            if any(f" {p} " in padded for p in self.connection.get(answer, ())):
                return answer
        return None

    def money(self, dollars: float) -> str:
        """How EVI says an amount: '12 cents', '1.25 dollars', '1,25 dolar'."""
        if dollars < 1:
            return self.reply("cents", n=round(dollars * 100))
        amount = str(round(dollars)) if abs(dollars - round(dollars)) < 0.005 else f"{dollars:.2f}"
        return self.reply("dollars", n=amount.replace(".", self.decimal))

    def religious_word(self, text: str) -> str | None:
        """The first religious word in a sentence ("Is this halal?" -> "halal"), or None."""
        for w in words(text):
            if w in self.religion_words or w.startswith(self.religion_prefixes):
                return w
        return None

    def near_blocked(self, word: str, min_letters: int = NEAR_MIN_LETTERS) -> str | None:
        """The blocked word or prefix (shown as "prefix*") that this word is a misspelling of, or None.

        Only for blocked words and prefixes of NEAR_MIN_LETTERS or more; exact matches are
        is_blocked()'s job; words in [safety] near_ok are known to be innocent."""
        if word in self.near_ok or self.is_blocked(word):
            return None
        for b in self.blocked_words:
            if len(b) >= min_letters and one_letter_apart(word, b):
                return b
        for p in self.blocked_prefixes:
            if len(p) >= min_letters:
                for n in (len(p) - 1, len(p), len(p) + 1):
                    if n <= len(word) and one_letter_apart(word[:n], p):
                        return p + "*"
        return None


def _fold_all(items) -> tuple:
    return tuple(fold(i) for i in items)


def parse_pack(data: dict, source: str = "pack") -> LanguagePack:
    """Check a pack's contents and build a LanguagePack. Raises ValueError if anything is missing."""
    missing = [f"[{table}] {key}" for table, keys in REQUIRED.items()
               for key in keys if key not in data.get(table, {})]
    if missing:
        raise ValueError(f"{source} is missing: {', '.join(missing)}")
    lang, router, conv, safety = (data["language"], data["router"], data["conversation"],
                                  data["safety"])
    if not isinstance(lang["tools_allowed"], bool):
        raise ValueError(f"{source}: tools_allowed must be true or false")
    names = data.get("names", {})
    blocked = [fold(w) for w in safety["blocked_words"]]
    return LanguagePack(
        code=lang["code"], name=lang["name"], whisper=lang["whisper"],
        tools_allowed=lang["tools_allowed"],
        open_words=_fold_all(router["open_words"]), list_words=_fold_all(router["list_words"]),
        stats_words=_fold_all(router["stats_words"]), system_word=fold(router["system_word"]),
        clause_words=_fold_all(router["clause_words"]), stt_hint_template=router["stt_hint"],
        goodbye_phrases=tuple(_phrase(p) for p in conv["goodbye_phrases"]),
        thanks_words=_fold_all(conv["thanks_words"]),
        blocked_words=frozenset(blocked),
        replies={k: data["replies"][k] for k in REPLY_KEYS},
        verb_last=bool(router.get("verb_last", False)),
        blocked_prefixes=_fold_all(safety.get("blocked_prefixes", [])),
        near_ok=frozenset(_fold_all(safety.get("near_ok", []))),
        app_names={k: tuple(v) for k, v in names.get("apps", {}).items()},
        folder_names={k: tuple(v) for k, v in names.get("folders", {}).items()},
        hint_item=router.get("hint_item", router["open_words"][0] + " {app}"),
        tts_voice=lang.get("tts_voice"),
        sounds=dict(data.get("sounds", {})),
        switch_verbs=_fold_all(data.get("switch", {}).get("verbs", [])),
        switch_names={code: _fold_all(names_) for code, names_ in data.get("switch", {}).items()
                      if code not in ("verbs", "example", "whole")},
        switch_whole={code: _fold_all(names_)
                      for code, names_ in data.get("switch", {}).get("whole", {}).items()},
        switch_example=data.get("switch", {}).get("example", ""),
        made_up_phrases=tuple(_phrase(p) for p in router.get("made_up", [])),
        question_words=frozenset(_fold_all(data["religion"].get("question_words", []))),
        ruling_words=tuple(_fold_all(data["religion"].get("ruling_words", []))),
        connection={key: tuple(_phrase(p) for p in data.get("connection", {}).get(name, []))
                    for key, name in (("online", "go_online"), ("offline", "go_offline"),
                                      ("spend", "spend"), ("yes", "yes"), ("no", "no"))},
        decimal=data.get("connection", {}).get("decimal", "."),
        control={key: (tuple(_phrase(p) for p in data.get("control", {}).get(key, [])),
                       frozenset(_phrase(p) for p in data.get("control", {}).get(f"{key}_alone", [])))
                 for key in ("stop", "resume")},
        action_names=dict(data.get("action_names", {})),
        desktop=_desktop_words(data.get("desktop", {})),
        prayer=_prayer_words(data.get("prayer", {})),
        reminders=_reminder_words(data.get("reminders", {})),
        files=_file_words(data.get("files", {})),
        writing=dict(data.get("writing", {})),
        about=dict(data.get("about", {})),
        web=dict(data.get("web", {})),
        system=dict(data.get("system", {})),
        office=dict(data.get("office", {})),
        search=tuple(data.get("search", {}).get("phrases", ())),
        workflow={"joiners": tuple(" ".join(words(j)) for j in data.get("workflow", {}).get("joiners", ()))},
        religion_words=frozenset(_fold_all(data["religion"]["words"])),
        religion_prefixes=_fold_all(data["religion"].get("prefixes", [])),
    )


def find_switch(text: str, packs) -> str | None:
    """The language code a switch command asks for ("Evi, parle turc" -> "tr"), or None.

    Whisper usually hears the language NAME right but mangles the words around it
    ("parle turc" -> "Par le turc"), so a switch is: a language name (at the start of a word,
    so "İngilizceye" counts) plus a speaking verb anywhere in the sentence, even split in two
    ("par le" = "parle"); or a name alone in a sentence of at most 3 words ("English!").
    Verbs and names from every pack are mixed, because the owner may say the switch in another
    language than the one Whisper listens in ("parle français" heard in English as "Parle
    France"). [switch.whole] names count only as a whole word ("turk", not "turkey") and only
    with a verb. Only short
    sentences count, so "how do you say bread when you speak French to a baker" is a question."""
    said = words(text)                           # "l'anglais" -> "l", "anglais"
    if not 0 < len(said) <= SWITCH_MAX_WORDS:
        return None
    packs = list(packs)
    joined = "".join(said)                       # "par le turc" -> "parleturc"
    has_verb = any(v in joined for pack in packs for v in pack.switch_verbs)
    if not (has_verb or len(said) <= SWITCH_NAME_ONLY_WORDS):
        return None
    for pack in packs:
        for code, names in pack.switch_names.items():
            if any(w.startswith(n) for w in said for n in names):
                return code
        for code, names in pack.switch_whole.items():     # only with a verb: "Is France big?"
            if has_verb and any(w in names for w in said):
                return code
    return None


@lru_cache(maxsize=None)
def load_language(code: str = "en") -> LanguagePack:
    path = LANGUAGE_DIR / f"{code}.toml"
    if not path.exists():
        found = sorted(p.stem for p in LANGUAGE_DIR.glob("*.toml"))
        raise FileNotFoundError(f"No language pack {path}. Packs found: {found}")
    with open(path, "rb") as f:
        pack = parse_pack(tomllib.load(f), path.name)
    if pack.code != code:
        raise ValueError(f"{path.name} says code = '{pack.code}', expected '{code}'")
    return pack


def available_languages() -> list[str]:
    return sorted(p.stem for p in LANGUAGE_DIR.glob("*.toml"))


def default_language() -> LanguagePack:
    """English: used wherever no language is passed in."""
    return load_language("en")
