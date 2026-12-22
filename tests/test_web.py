"""Websites and web searches (2026-12-22): only listed sites, only https, the owner's words."""
import pytest

from core import tools
from core.language import load_language
from voice.turn import handle_text
from voice.web_turn import parse

EN, FR, TR = (load_language(c) for c in ("en", "fr", "tr"))
SITES = {"google", "youtube", "gmail", "maps", "wikipedia", "translate", "weather"}


@pytest.mark.parametrize("said, lang, expected", [
    ("Evi, open Gmail", EN, ("open_website", {"site": "gmail"})),
    ("go to youtube", EN, ("open_website", {"site": "youtube"})),
    ("search YouTube for Quran recitation", EN,
     ("web_search", {"engine": "youtube", "query": "Quran recitation"})),
    ("look up Ibn Battuta on Wikipedia", EN,
     ("web_search", {"engine": "wikipedia", "query": "Ibn Battuta"})),
    ("show me Istanbul on the map", EN, ("web_search", {"engine": "maps", "query": "Istanbul"})),
    ("search the web for cheap flights", EN,
     ("web_search", {"engine": "google", "query": "cheap flights"})),
    ("Ouvre YouTube", FR, ("open_website", {"site": "youtube"})),
    ("cherche la météo à Lyon sur Google", FR,
     ("web_search", {"engine": "google", "query": "la météo à Lyon"})),
    ("YouTube'u aç", TR, ("open_website", {"site": "youtube"})),
    ("Malatya haritada göster", TR, ("web_search", {"engine": "maps", "query": "Malatya"})),
])
def test_parse(said, lang, expected):
    r = parse(said, lang, SITES)
    assert (r["action"], r["params"]) == expected


def test_not_web():
    for said in ("open notepad", "open my CV", "search for my CV", "open facebook", "what time is it"):
        assert parse(said, EN, SITES) is None, said


def test_tools_only_listed_https_sites(monkeypatch):
    opened = []
    monkeypatch.setattr(tools, "_web", lambda table: {
        "sites": {"gmail": "https://mail.google.com", "bad": "http://example.com"},
        "search": {"google": "https://www.google.com/search?q={query}"}}[table])
    assert tools.open_website({"site": "gmail"}, opened.append) == {"website": "gmail"}
    for site in ("facebook", "bad", "https://evil.example"):
        with pytest.raises(tools.ToolError):
            tools.open_website({"site": site}, opened.append)
    tools.web_search({"engine": "google", "query": "a&b=c d"}, opened.append)
    assert opened == ["https://mail.google.com", "https://www.google.com/search?q=a%26b%3Dc+d"]
    with pytest.raises(tools.ToolError):
        tools.web_search({"engine": "bing", "query": "x"}, opened.append)


def test_in_a_turn_through_the_hub():
    sent = []

    def hub(request):
        sent.append(request)
        result = {"website": request["params"].get("site")} if request["action"] == "open_website" \
            else {"engine": request["params"]["engine"], "searched": request["params"]["query"]}
        return {"status": "allowed", "executed": True, "result": result}

    r = handle_text("search YouTube for Quran recitation", ["notepad"], {}, 3, hub, None, EN)
    assert r.spoken == "Searching Youtube for Quran recitation." and r.source == "web"
    r = handle_text("open gmail", ["notepad"], {}, 3, hub, None, EN)
    assert r.spoken == "Opening Gmail."
    sent.clear()
    handle_text("search the web for how to delete my account", ["notepad"], {}, 3, hub, None, EN)
    assert sent == []                                   # a blocked word: nothing runs


def test_no_site_or_web_word_is_blocked():
    from core.brain import blocked_word, near_blocked_word
    for lang in (EN, FR, TR):
        names = [n for ns in lang.web.get("names", {}).values() for n in ns] + sorted(SITES)
        for name in names:
            assert not blocked_word(name, lang) and not near_blocked_word(name, lang), \
                (lang.code, name)
