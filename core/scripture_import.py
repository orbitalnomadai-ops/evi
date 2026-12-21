"""Download the texts EVI quotes, from the sources the owner chose (2026-12-21).

  python -m core.scripture_import                 everything: Quran and hadith, en fr tr
  python -m core.scripture_import --only quran    or --only hadith
  python -m core.scripture_import --limit 20      a quick try: 20 suras / 20 hadiths
  python -m core.scripture_import --check         is a newer translation version out?

Quran: QuranEnc.com translations ([scripture] in evi.toml: English Saheeh International, French
Noor International, Turkish Rowwad). Hadith: HadeethEnc.com, kept ONLY when its Arabic grade is
"صحيح" (sahih) and its Arabic attribution is exactly Bukhari, Muslim or "agreed upon" (both);
everything else is skipped and counted, so the owner can see what was left out.
Both sites allow re-publishing unchanged text naming the source and version; EVI stores the text
unchanged in data/religion/ (git-ignored) and names source and version in every quote.
Downloads are cached in data/religion/cache/, so a stopped run continues where it was.
"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from core.config import load_config
from core.scripture import LIBRARY_DIR, parse_file

QURANENC = "https://quranenc.com/api/v1"
HADEETHENC = "https://hadeethenc.com/api/v1"
LANGUAGES = ("en", "fr", "tr")
DEFAULT_QURAN = {"en": "english_saheeh", "fr": "french_montada", "tr": "turkish_rwwad"}
SURAS = 114
PAUSE = 0.6                       # seconds between requests: polite to free services

# HadeethEnc's Arabic fields are the same in every language, so they decide what is kept.
SAHIH = "صحيح"
ATTRIBUTIONS = {"رواه البخاري": "bukhari", "رواه مسلم": "muslim",
                "متفق عليه": "agreed", "رواه البخاري ومسلم": "agreed"}


def classify(hadith: dict) -> str | None:
    """'bukhari', 'muslim' or 'agreed' for a sahih hadith narrated only by them; else None."""
    if (hadith.get("grade_ar") or "").strip() != SAHIH:
        return None
    return ATTRIBUTIONS.get((hadith.get("attribution_ar") or "").strip())


class Fetcher:
    def __init__(self, cache: Path, client=None, pause: float = PAUSE, log=print):
        import httpx
        self.cache, self.pause, self.log = cache, pause, log
        self.client = client or httpx.Client(timeout=30, headers={"User-Agent": "EVI-personal-assistant"})

    def get(self, url: str, cache_name: str | None = None):
        path = self.cache / cache_name if cache_name else None
        if path and path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        for attempt in range(6):
            r = self.client.get(url)
            time.sleep(self.pause)
            if r.status_code == 429 or r.status_code >= 500:
                wait = float(r.headers.get("retry-after") or 20 * (attempt + 1))
                self.log(f"  (server busy, waiting {wait:.0f} s)")
                time.sleep(wait)
                continue
            r.raise_for_status()
            data = r.json()
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return data
        raise RuntimeError(f"{url} kept failing; run again later (finished parts are kept)")


def write_jsonl(path: Path, head: dict, rows: list[dict]) -> int:
    lines = [json.dumps(head, ensure_ascii=False)] + [json.dumps(r, ensure_ascii=False) for r in rows]
    parse_file(lines, path.name)                 # same checks EVI uses when loading
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)
    return len(rows)


def translation_info(fetch: Fetcher, lang: str, key: str) -> dict:
    found = [t for t in fetch.get(f"{QURANENC}/translations/list/{lang}")["translations"]
             if t["key"] == key]
    if not found:
        raise ValueError(f"QuranEnc has no translation {key!r} for {lang}")
    return found[0]


def import_quran(fetch: Fetcher, lang: str, key: str, folder: Path, limit: int | None = None) -> int:
    info = translation_info(fetch, lang, key)
    rows = []
    for sura in range(1, (limit or SURAS) + 1):
        data = fetch.get(f"{QURANENC}/translation/sura/{key}/{sura}",
                         f"quranenc/{key}-{info['version']}/{sura}.json")
        rows += [{"ref": f"{v['sura']}:{v['aya']}", "text": v["translation"]} for v in data["result"]]
    head = {"collection": "quran", "language": lang, "translation": info["title"].split(" - ")[-1],
            "source": "QuranEnc.com", "version": info["version"], "key": key}
    n = write_jsonl(folder / f"quran.{lang}.jsonl", head, rows)
    fetch.log(f"  Quran ({lang}, {key} {info['version']}): {n} verses")
    return n


def hadith_ids(fetch: Fetcher, limit: int | None = None) -> list[str]:
    ids = []
    for root in fetch.get(f"{HADEETHENC}/categories/roots/?language=en"):
        page = 1
        while True:
            data = fetch.get(f"{HADEETHENC}/hadeeths/list/?language=en&category_id={root['id']}"
                             f"&page={page}&per_page=100")
            ids += [h["id"] for h in data["data"] if h["id"] not in ids]
            if limit and len(ids) >= limit:
                return ids[:limit]
            if page >= int(data["meta"]["last_page"]):
                break
            page += 1
    return ids


def import_hadith(fetch: Fetcher, folder: Path, languages=LANGUAGES, limit: int | None = None) -> Counter:
    ids = hadith_ids(fetch, limit)
    fetch.log(f"  HadeethEnc: {len(ids)} hadiths listed; reading each (this takes a while)")
    kept: dict[str, list] = {}                    # id -> collection
    skipped = Counter()
    for n, hid in enumerate(ids, 1):
        en = fetch.get(f"{HADEETHENC}/hadeeths/one/?language=en&id={hid}", f"hadeethenc/en/{hid}.json")
        collection = classify(en)
        if collection is None:
            skipped[f"{en.get('attribution_ar', '?')} / {en.get('grade_ar', '?')}"] += 1
        else:
            kept[hid] = (collection, en.get("translations", []))
        if n % 100 == 0:
            fetch.log(f"    {n}/{len(ids)} read, {len(kept)} kept")
    counts = Counter()
    today = time.strftime("%Y-%m-%d")
    for lang in languages:
        files: dict[str, list] = {}
        for hid, (collection, available) in kept.items():
            if lang not in available:
                continue
            h = fetch.get(f"{HADEETHENC}/hadeeths/one/?language={lang}&id={hid}",
                          f"hadeethenc/{lang}/{hid}.json")
            files.setdefault(collection, []).append({"ref": f"HadeethEnc {hid}", "text": h["hadeeth"]})
        for collection, rows in files.items():
            head = {"collection": collection, "language": lang, "translation": "HadeethEnc translation",
                    "source": "HadeethEnc.com", "version": f"downloaded {today}"}
            counts[f"{collection}.{lang}"] = write_jsonl(folder / f"{collection}.{lang}.jsonl", head, rows)
    fetch.log(f"  kept: {dict(counts)}")
    fetch.log(f"  skipped {sum(skipped.values())} (not Bukhari/Muslim only, or not sahih). Most common:")
    for what, k in skipped.most_common(8):
        fetch.log(f"    {k:4d}  {what}")
    return counts


def check_versions(fetch: Fetcher, choice: dict, folder: Path) -> None:
    for lang, key in choice.items():
        latest = translation_info(fetch, lang, key)["version"]
        path = folder / f"quran.{lang}.jsonl"
        have = json.loads(path.read_text(encoding="utf-8").splitlines()[0])["version"] if path.exists() else "none"
        print(f"  {key}: you have {have}, latest {latest}" + ("" if have == latest else "  <- run the import"))


def main() -> None:
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", choices=["quran", "hadith"])
    ap.add_argument("--limit", type=int, help="a quick try with only this many suras / hadiths")
    ap.add_argument("--check", action="store_true", help="only check for newer translation versions")
    args = ap.parse_args()
    choice = {**DEFAULT_QURAN, **load_config().get("scripture", {}).get("quran", {})}
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    fetch = Fetcher(LIBRARY_DIR / "cache")
    if args.check:
        check_versions(fetch, choice, LIBRARY_DIR)
        return
    if args.only in (None, "quran"):
        for lang in LANGUAGES:
            import_quran(fetch, lang, choice[lang], LIBRARY_DIR, args.limit)
    if args.only in (None, "hadith"):
        import_hadith(fetch, LIBRARY_DIR, LANGUAGES, args.limit)
    print("Done. Texts are in data/religion/ (not in git). Restart EVI to use them.")


if __name__ == "__main__":
    main()
