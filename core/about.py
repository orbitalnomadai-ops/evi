"""EVI describes itself (2026-12-22): "what can you do?", "how do you keep me safe?", "where are
my notes?", "which apps can you open?", "are you online?" ...

The answers are fixed texts in each language pack ([about] questions, [about.say] answers),
filled in with EVI's real settings (the allowed apps and folders, whether a PIN is set, the
brain's mode). The model is never asked, so an answer about EVI cannot be made up, and no tool
runs in such a turn.
"""
from __future__ import annotations

from core.language import LanguagePack, words

MAX_WORDS = 14            # a longer sentence is a real request, not a question about EVI


def _phrases(lang: LanguagePack) -> list[tuple[tuple[str, ...], str]]:
    table = lang.about
    out = [(tuple(words(p)), topic) for topic, ps in table.items()
           if isinstance(ps, list) for p in ps if words(p)]
    return sorted(out, key=lambda x: -len(x[0]))


def topic(text: str, lang: LanguagePack) -> str | None:
    """The topic a question about EVI asks, or None."""
    said = words(text)
    if not said or len(said) > MAX_WORDS or not lang.about:
        return None
    for phrase, name in _phrases(lang):
        n = len(phrase)
        if any(tuple(said[i:i + n]) == phrase for i in range(len(said) - n + 1)):
            return name
    return None


def _join(items: list[str], lang: LanguagePack) -> str:
    and_word = lang.about.get("words", {}).get("and", "and")
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {and_word} " + items[-1]


def _say_folder(raw: str, w: dict) -> str:
    """'~/Documents/EVI' -> 'the EVI folder in Documents' (a path read aloud says 'slash')."""
    parts = [p for p in raw.replace("\\", "/").replace("~", "").split("/") if p]
    if len(parts) < 2:
        return parts[0] if parts else raw
    return w.get("folder_in", "the {name} folder in {parent}").format(name=parts[-1],
                                                                       parent=parts[-2])


def facts(cfg: dict, lang: LanguagePack, packs: dict | None = None, pin_set: bool | None = None,
          voiceprint: bool | None = None) -> dict[str, str]:
    """The settings an answer may mention, as words in this language."""
    from core import pin
    from core.config import DATA_DIR
    w = lang.about.get("words", {})
    voice = cfg.get("voice", {})
    llm = cfg.get("llm", {})
    tools = cfg.get("tools", {})
    apps = list(tools.get("open_app", {}).get("allowed", {}))
    folders = list(voice.get("folders", {}))
    pin_set = pin.has_pin() if pin_set is None else pin_set
    voiceprint = (DATA_DIR / "voiceprint.json").exists() if voiceprint is None else voiceprint
    check_on = bool(voice.get("speaker_check")) and voiceprint
    mode = llm.get("mode", "local")
    names = [w.get("names", {}).get(code, p.name) for code, p in (packs or {lang.code: lang}).items()]
    return {
        "apps": _join([lang.say_app(a) for a in apps], lang),
        "folders": _join([lang.say_folder(f) for f in folders], lang),
        "notes_folder": _say_folder(tools.get("writing", {}).get("folder", "~/Documents/EVI"), w),
        "pin": w.get("pin_set" if pin_set else "pin_unset", ""),
        "voice_check": w.get("voice_on" if check_on else "voice_off", ""),
        "mode": w.get(f"mode_{mode}", mode),
        "cap": f"{float(llm.get('monthly_cap_usd', 0)):g}",
        "local_model": llm.get("model", ""),
        "online_model": llm.get("online_model", ""),
        "languages": _join(names, lang),
        "stop_key": voice.get("stop_hotkey", "") or "-",
        "listen_key": voice.get("hotkey", "") or "-",
    }


def answer(text: str, lang: LanguagePack, cfg: dict, packs: dict | None = None,
           **known) -> tuple[str, str] | None:
    """(topic, spoken answer) for a question about EVI itself, or None."""
    name = topic(text, lang)
    if name is None:
        return None
    template = lang.about.get("say", {}).get(name)
    if not template:
        return None
    said = template.format(**facts(cfg, lang, packs, **known)).strip()
    return name, said[:1].upper() + said[1:]
