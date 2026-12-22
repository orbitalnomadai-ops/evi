"""Notes, lists and new documents (2026-12-22, roadmap 20 step 2).

Everything EVI writes goes into ONE folder, `[tools.writing] folder` (default ~/Documents/EVI):

    Notes.md                    "note that the plumber comes on Friday"   (one line per note, dated)
    Lists/Shopping list.md      "add milk to my shopping list"            (- [ ] milk / - [x] milk)
    Letter to landlord.docx     "create a Word document called letter to landlord"

Rules: names are plain words (no folders, no dots, at most 40 characters); EVI never overwrites
a file (a second "Letter" becomes "Letter (2)"); it only adds lines, ticks list items and adds
text to documents it can find in this folder; it never deletes anything. The words written are
the owner's own, never the model's.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

MAX_NAME = 40
MAX_TEXT = 1000            # one note, list item or dictated piece
MAX_ITEMS = 200            # a list
MAX_FILE_BYTES = 1_000_000 # Notes.md and a list stay small and fast to read
KINDS = {"word": ".docx", "excel": ".xlsx", "powerpoint": ".pptx", "text": ".txt"}
APPEND_TYPES = {".docx", ".txt", ".md"}
NAME_CHARS = re.compile(r"[^\w '\-]", re.UNICODE)


class NoteError(Exception):
    """Something EVI cannot write; the message is said to the owner."""


def folder(raw: str = "~/Documents/EVI") -> Path:
    path = Path(raw).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def clean_name(name: str) -> str:
    """'letter to landlord' -> 'Letter to landlord'. Refuses paths, dots and empty names."""
    name = " ".join(str(name).split())
    if not name or "/" in name or "\\" in name or ".." in name or ":" in name:
        raise NoteError("say a plain name, without folders")
    name = NAME_CHARS.sub("", name).strip(" '-")[:MAX_NAME].strip()
    if not name:
        raise NoteError("say a plain name")
    return name[0].upper() + name[1:]


def clean_text(text: str) -> str:
    text = " ".join(str(text).split())
    if not text:
        raise NoteError("there was nothing to write")
    if len(text) > MAX_TEXT:
        raise NoteError(f"that is too long (at most {MAX_TEXT} characters at a time)")
    return text


def _inside(base: Path, path: Path) -> Path:
    path = path.resolve()
    if not path.is_relative_to(base):
        raise NoteError("that is outside EVI's folder")
    return path


def _append_line(path: Path, line: str) -> None:
    if path.exists() and path.stat().st_size > MAX_FILE_BYTES:
        raise NoteError(f"{path.name} is full (over 1 MB)")
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---- notes -----------------------------------------------------------------------------------

def add_note(text: str, base: Path, now: datetime | None = None) -> dict:
    text = clean_text(text)
    now = now or datetime.now()
    path = _inside(base, base / "Notes.md")
    if not path.exists():
        path.write_text("# Notes\n\n", encoding="utf-8")
    _append_line(path, f"- {now:%Y-%m-%d %H:%M}  {text}")
    return {"noted": text, "path": str(path)}


def read_notes(base: Path, count: int = 5) -> dict:
    path = base / "Notes.md"
    lines = [l[2:] for l in path.read_text(encoding="utf-8").splitlines()
             if l.startswith("- ")] if path.exists() else []
    notes = [re.sub(r"^\d{4}-\d\d-\d\d \d\d:\d\d\s+", "", l) for l in lines]
    count = max(1, min(int(count or 5), 20))
    return {"notes": notes[-count:][::-1], "total": len(notes)}    # newest first


# ---- lists -----------------------------------------------------------------------------------

def _list_path(base: Path, name: str) -> Path:
    name = clean_name(re.sub(r"\s+list$", "", clean_name(name), flags=re.IGNORECASE))
    lists = base / "Lists"
    lists.mkdir(exist_ok=True)
    return _inside(base, lists / f"{name} list.md")


def _items(path: Path) -> list[tuple[bool, str]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"- \[( |x)\] (.+)", line)
        if m:
            out.append((m.group(1) == "x", m.group(2)))
    return out


def _same(a: str, b: str) -> bool:
    """'Eggs' and 'egg', 'Milk' and 'milk' are the same item (case, accents, a plural s)."""
    from core.language import words
    def key(t):
        return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words(t)]
    return bool(key(a)) and key(a) == key(b)


def list_add(name: str, item: str, base: Path) -> dict:
    path, item = _list_path(base, name), clean_text(item)
    items = _items(path)
    if any(not done and _same(text, item) for done, text in items):
        return {"list": path.stem, "already": item}
    if len(items) >= MAX_ITEMS:
        raise NoteError(f"the {path.stem} is full ({MAX_ITEMS} items)")
    if not path.exists():
        path.write_text(f"# {path.stem}\n\n", encoding="utf-8")
    _append_line(path, f"- [ ] {item}")
    return {"list": path.stem, "added": item}


def list_read(name: str, base: Path) -> dict:
    path = _list_path(base, name)
    if not path.exists():
        return {"list": path.stem, "items": [], "exists": False}
    return {"list": path.stem, "items": [t for done, t in _items(path) if not done], "exists": True}


def list_check(name: str, item: str, base: Path) -> dict:
    """Tick an item off (it stays in the file as '- [x] ...': nothing is deleted)."""
    path, item = _list_path(base, name), clean_text(item)
    if not path.exists():
        raise NoteError(f"there is no {path.stem}")
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"- \[ \] (.+)", line)
        if m and _same(m.group(1), item):
            lines[i] = f"- [x] {m.group(1)}"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return {"list": path.stem, "checked": m.group(1)}
    return {"list": path.stem, "not_found": item}


# ---- documents -------------------------------------------------------------------------------

def _free(path: Path) -> Path:
    """Never overwrite: 'Letter.docx' exists -> 'Letter (2).docx'."""
    n = 2
    candidate = path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def create_document(name: str, kind: str, base: Path) -> dict:
    if kind not in KINDS:
        raise NoteError("I can make Word, Excel, PowerPoint or text documents")
    name = clean_name(name)
    path = _free(_inside(base, base / f"{name}{KINDS[kind]}"))
    try:
        if kind == "word":
            import docx
            doc = docx.Document()
            doc.add_heading(name, level=1)
            doc.save(path)
        elif kind == "excel":
            import openpyxl
            wb = openpyxl.Workbook()
            wb.active.title = name[:31]
            wb.save(path)
        elif kind == "powerpoint":
            import pptx
            deck = pptx.Presentation()
            slide = deck.slides.add_slide(deck.slide_layouts[0])
            slide.shapes.title.text = name
            deck.save(path)
        else:
            path.write_text(name + "\n\n", encoding="utf-8")
    except ImportError as e:
        raise NoteError(f"the package for {kind} files is not installed ({e.name})") from e
    return {"created": path.name, "path": str(path)}


def find_document(name: str, base: Path) -> Path:
    """A document in EVI's folder whose name matches the spoken words (Word or text)."""
    from core.files import name_matches
    from core.language import words
    wanted = words(name)
    if not wanted:
        raise NoteError("say which document")
    found = [p for p in base.iterdir() if p.is_file() and p.suffix.lower() in APPEND_TYPES
             and p.name != "Notes.md" and name_matches(wanted, words(p.stem))]
    exact = [p for p in found if words(p.stem) == wanted]
    if len(exact) == 1 or len(found) == 1:
        return (exact or found)[0]
    if not found:
        raise NoteError(f"there is no Word or text document called {name} in EVI's folder")
    newest = max(found, key=lambda p: p.stat().st_mtime)
    return newest


def split_spoken(spoken: str, base: Path) -> tuple[str, str]:
    """'letter to landlord the heating is broken' -> ('Letter to landlord', 'the heating is
    broken'): the longest document name in EVI's folder that the words start with."""
    from core.language import words
    said = [(m, w) for m in re.finditer(r"[^\W_]+", spoken) for w in words(m.group())]
    best = None
    for p in base.iterdir():
        if not p.is_file() or p.suffix.lower() not in APPEND_TYPES or p.name == "Notes.md":
            continue
        stem = [w for w in words(re.sub(r"\(\d+\)$", "", p.stem)) if w]
        n = len(stem)
        if n and len(said) > n and [w for _, w in said[:n]] == stem \
                and (best is None or n > best[0]):
            best = (n, p.stem)
    if best is None:
        raise NoteError("I found no Word or text document in EVI's folder with that name")
    n, stem = best
    return stem, spoken[said[n][0].start():].strip(" ,.;:")


def add_to_document(name: str, text: str, base: Path, spoken: str = "") -> dict:
    if not name and spoken:
        name, text = split_spoken(spoken, base)
    path, text = _inside(base, find_document(name, base)), clean_text(text)
    if path.stat().st_size > 20_000_000:
        raise NoteError(f"{path.name} is too big")
    if path.suffix.lower() == ".docx":
        import docx
        doc = docx.Document(str(path))
        doc.add_paragraph(text)
        doc.save(str(path))
    else:
        _append_line(path, text)
    return {"added_to": path.name, "text": text, "path": str(path)}
