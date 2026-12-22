"""Files (roadmap 19, owner approved 2026-12-22): find, open and read files in allowed folders.

These run in the hub, after the permission gate, like every tool. Rules:
  - Only inside [tools.list_folder] allowed_roots (resolved, so ".." and shortcuts cannot escape).
  - Never: hidden or system files, folders such as .git, .venv, AppData, node_modules, EVI's own
    data/ folder (hub token, PIN hash, voiceprint), or names that look like secrets
    (token, secret, password, credential, .env, keys).
  - open_file: documents and media only. Programs, scripts, shortcuts and macro files are never
    opened, because opening them would run them.
  - read_file: text, code, Word, PDF, Excel and PowerPoint, at most MAX_BYTES, text cut at
    MAX_CHARS. What is read is data: voice.turn never lets a tool run in a turn that read a file.
"""
from __future__ import annotations

import os
import stat
import time
from pathlib import Path

from core.language import words

MAX_BYTES = 20 * 1024 * 1024        # 20 MB
MAX_CHARS = 20_000                  # what one read returns (about 3,000 words)
MAX_RESULTS = 10
MAX_SCANNED = 30_000                # entries looked at per search, so a search stays quick

OPEN_TYPES = frozenset("""
.txt .md .rtf .pdf .doc .docx .odt .xls .xlsx .csv .ods .ppt .pptx .odp .epub .srt
.jpg .jpeg .png .gif .bmp .webp .heic .tif .tiff
.mp3 .wav .m4a .flac .ogg .aac .wma .mp4 .mkv .avi .mov .wmv .webm
""".split())
TEXT_TYPES = frozenset("""
.txt .md .csv .log .json .ini .cfg .toml .yaml .yml .xml .srt .py .js .ts .html .css .sql .rst
""".split())
OFFICE_TYPES = frozenset({".docx", ".pdf", ".xlsx", ".pptx"})
READ_TYPES = TEXT_TYPES | OFFICE_TYPES

SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "appdata",
                       ".idea", ".vscode", "site-packages", "$recycle.bin"})
SECRET_WORDS = ("token", "secret", "password", "passwd", "credential", "private key", "apikey",
                "api key")
SECRET_TYPES = frozenset({".env", ".key", ".pem", ".pfx", ".p12", ".kdbx"})


class FileError(Exception):
    """Refused or failed in an expected way; safe to show and say."""


def roots(raw: list[str]) -> list[Path]:
    return [Path(r).expanduser().resolve() for r in raw]


def project_data(root_list: list[Path]) -> list[Path]:
    """EVI's own data/ folders (token, PIN, voiceprint): never searched, opened or read."""
    here = Path(__file__).resolve().parent.parent
    return [here / "data"] + [r / "data" for r in root_list if (r / "core" / "tools.py").exists()]


def _hidden(path: Path) -> bool:
    if path.name.startswith("."):
        return True
    try:
        attrs = getattr(path.stat(), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)) if attrs else False


def looks_secret(path: Path) -> bool:
    name = " ".join(words(path.stem.replace("_", " ").replace("-", " ")))
    return path.suffix.lower() in SECRET_TYPES or path.name.lower() == ".env" \
        or any(w in f" {name} " or w.replace(" ", "") in name.replace(" ", "")
               for w in SECRET_WORDS)


def check(raw: str, root_list: list[Path], types: frozenset) -> Path:
    """The real path of a file EVI may use, or FileError saying why not."""
    if not raw:
        raise FileError("no file given")
    try:
        path = Path(str(raw)).expanduser().resolve()
    except (OSError, RuntimeError) as e:
        raise FileError("invalid path") from e
    root = next((r for r in root_list if path.is_relative_to(r)), None)
    if root is None:
        raise FileError("that file is outside the allowed folders")
    if any(path.is_relative_to(d) for d in project_data(root_list)):
        raise FileError("EVI's own data folder is private")
    parts = {p.lower() for p in path.relative_to(root).parts[:-1]}    # folders below the root
    if parts & SKIP_DIRS:
        raise FileError("that folder is not searched")
    if not path.is_file():
        raise FileError("no such file")
    if _hidden(path) or looks_secret(path):
        raise FileError("that file looks private (hidden, a key, a token or a password)")
    if path.suffix.lower() not in types:
        raise FileError(f"{path.suffix or 'files without a type'} files are not allowed here")
    return path


# ---- find --------------------------------------------------------------------------------------

def name_matches(wanted: list[str], name_words: list[str]) -> bool:
    """Every spoken word matches a word of the name: the start of it ("rep" for "report"), or
    the name word with an ending added ("raporu" for "rapor", "reports" for "report")."""
    def one(w: str) -> bool:      # an ending of at most 4 letters: "haritasini" for "harita"
        return any(n.startswith(w) or (len(n) >= 3 and w.startswith(n) and len(w) - len(n) <= 4)
                   for n in name_words) or (len(w) >= 4 and w in "".join(name_words))
    return all(one(w) for w in wanted)


def find(query: str, root_list: list[Path], limit: int = MAX_RESULTS,
         within: str = "") -> list[dict]:
    """Files whose name matches every word of the query (accents and case ignored), exact names
    first, then newest. Only types EVI may open or read. within: one allowed folder."""
    wanted = [w for w in words(query) if w]
    if not wanted:
        raise FileError("say part of the file's name")
    if within:
        place = Path(within).expanduser().resolve()
        if not any(place.is_relative_to(r) for r in root_list) or not place.is_dir():
            raise FileError("that folder is outside the allowed folders")
        root_list = [place]
    private = project_data(root_list)
    found, scanned = [], 0
    for root in root_list:
        for folder, dirs, files in os.walk(root):
            here = Path(folder)
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")
                       and not any((here / d).resolve() == p for p in private)]
            for name in files:
                scanned += 1
                if scanned > MAX_SCANNED:
                    break
                path = here / name
                if path.suffix.lower() not in (OPEN_TYPES | READ_TYPES):
                    continue
                name_words = words(path.stem)
                said = " ".join(name_words)
                if name_matches(wanted, name_words) and not looks_secret(path) \
                        and not _hidden(path):
                    try:
                        info = path.stat()
                    except OSError:
                        continue
                    found.append({"name": path.name, "path": str(path),
                                  "folder": here.name, "modified": info.st_mtime,
                                  "size": info.st_size, "exact": said == " ".join(wanted)})
            if scanned > MAX_SCANNED:
                break
    found.sort(key=lambda f: (not f["exact"], -f["modified"]))
    seen, out = set(), []
    for f in found:                      # the same path under two roots once
        if f["path"] not in seen:
            seen.add(f["path"])
            out.append(f)
    return out[:limit]


# ---- search inside documents (2026-12-22) -------------------------------------------------------
# Windows already keeps a search index of what documents say (PDF, Word, PowerPoint, Excel, text)
# for the user's folders: measured 0.1 to 0.6 s a question, against 170 s to read all 1,316
# documents. EVI asks that index and checks every hit with check(). Folders Windows does not
# index (C:\Dev\evi) are read directly, text files only. Nothing is stored by EVI.

SEARCH_WORDS = 6
DIRECT_MAX_FILES = 3_000
DIRECT_MAX_BYTES = 2 * 1024 * 1024
DIRECT_TYPES = frozenset({".md", ".txt", ".csv"}) & TEXT_TYPES   # documents, not code
_indexed: dict[Path, bool] = {}


def search_words(query: str) -> list[str]:
    """Letters and digits only (nothing else reaches the Windows query), at most 6 words."""
    import re
    out = [w for w in re.findall(r"[^\W_]+", str(query)) if len(w) >= 2]
    return out[:SEARCH_WORDS]


def _windows_search(sql: str) -> list[Path]:
    import urllib.parse
    try:
        import pythoncom
        import win32com.client
    except ImportError as e:
        raise FileError("pywin32 is not installed") from e
    pythoncom.CoInitialize()
    try:
        conn = win32com.client.Dispatch("ADODB.Connection")
        conn.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        try:
            records, _ = conn.Execute(sql)
            out = []
            while not records.EOF:
                url = str(records.Fields.Item(0).Value)
                if url.lower().startswith("file:"):              # never mail or other stores
                    out.append(Path(urllib.parse.unquote(url[5:])))
                records.MoveNext()
            return out
        finally:
            conn.Close()
    except FileError:
        raise
    except Exception as e:
        raise FileError("Windows search did not answer") from e
    finally:
        pythoncom.CoUninitialize()


def _is_indexed(root: Path) -> bool:
    if root not in _indexed:
        try:
            _indexed[root] = bool(_windows_search(
                f"SELECT TOP 1 System.ItemUrl FROM SystemIndex WHERE SCOPE='file:{root.as_posix()}'"))
        except FileError:
            _indexed[root] = False
    return _indexed[root]


def _direct(wanted: list[str], root: Path, root_list: list[Path]) -> list[Path]:
    """Text files under a folder Windows does not index whose words include every wanted word."""
    folded = [" ".join(words(w)) for w in wanted]
    private = project_data(root_list)
    out, seen = [], 0
    for folder, dirs, names in os.walk(root):
        here = Path(folder)
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")
                   and not any((here / d).resolve() == p for p in private)]
        for name in names:
            path = here / name
            if path.suffix.lower() not in DIRECT_TYPES:
                continue
            seen += 1
            if seen > DIRECT_MAX_FILES:
                return out
            try:
                if path.stat().st_size > DIRECT_MAX_BYTES:
                    continue
                said = set(words(path.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue
            if all(any(w == s or s.startswith(w) for s in said) for w in folded):
                out.append(path)
    return out


def search_text(query: str, root_list: list[Path], limit: int = MAX_RESULTS) -> list[dict]:
    """Documents inside the allowed folders whose text holds every word of the query."""
    wanted = search_words(query)
    if not wanted:
        raise FileError("say a word the document contains")
    indexed = [r for r in root_list if _is_indexed(r)]
    paths: list[Path] = []
    for r in root_list:                  # a few hits in unindexed folders first (at most half)
        if r not in indexed:
            paths += _direct(wanted, r, root_list)
    paths = paths[:max(1, limit // 2)]
    if indexed:
        scopes = " OR ".join(f"SCOPE='file:{r.as_posix()}'" for r in indexed)
        terms = " AND ".join(f'"{w}"' for w in wanted)
        paths += _windows_search(
            f"SELECT TOP 200 System.ItemUrl FROM SystemIndex WHERE ({scopes}) "
            f"AND CONTAINS(*, '{terms}') ORDER BY System.Search.Rank DESC")
    found, seen = [], set()
    for raw in paths:
        try:
            path = check(str(raw), root_list, READ_TYPES)
            info = path.stat()
        except (FileError, OSError):
            continue
        if str(path) in seen:
            continue
        seen.add(str(path))
        found.append({"name": path.name, "path": str(path), "folder": path.parent.name,
                      "modified": info.st_mtime, "size": info.st_size, "exact": False})
        if len(found) >= limit:
            break
    return found


# ---- open --------------------------------------------------------------------------------------

def open_file(raw: str, root_list: list[Path], starter=None) -> dict:
    path = check(raw, root_list, OPEN_TYPES)
    try:
        (starter or os.startfile)(str(path))   # the file's own app (Word, VLC, ...)
    except OSError as e:
        raise FileError(f"Windows could not open it: {e}") from e
    return {"opened_file": path.name, "path": str(path)}


# ---- read --------------------------------------------------------------------------------------

def read_file(raw: str, root_list: list[Path]) -> dict:
    path = check(raw, root_list, READ_TYPES)
    if path.stat().st_size > MAX_BYTES:
        raise FileError(f"it is larger than {MAX_BYTES // (1024 * 1024)} MB")
    t0 = time.monotonic()
    text = extract(path)
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    cut = len(text) > MAX_CHARS
    text = text[:MAX_CHARS]
    return {"read_file": path.name, "path": str(path), "text": text, "truncated": cut,
            "words": len(text.split()), "seconds": round(time.monotonic() - t0, 2)}


def extract(path: Path) -> str:
    kind = path.suffix.lower()
    if kind in TEXT_TYPES:
        raw = path.read_bytes()
        for encoding in ("utf-8-sig", "utf-16", "cp1252"):
            try:
                if encoding == "utf-16" and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                    continue
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")
    try:
        if kind == ".docx":
            import docx
            document = docx.Document(str(path))
            parts = [p.text for p in document.paragraphs]
            for table in document.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
            return "\n".join(parts)
        if kind == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                raise FileError("the PDF is password-protected")
            pages, size = [], 0
            for i, page in enumerate(reader.pages, 1):
                text = page.extract_text() or ""
                pages.append(f"[page {i}]\n{text}")
                size += len(text)
                if size > MAX_CHARS:
                    break
            joined = "\n".join(pages)
            if not joined.replace("[page", "").strip(" \n]0123456789"):
                raise FileError("the PDF has no text layer (a scan); reading scans comes later")
            return joined
        if kind == ".xlsx":
            import openpyxl
            book = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
            parts, size = [], 0
            for sheet in book.worksheets:
                parts.append(f"[sheet {sheet.title}]")
                for row in sheet.iter_rows(values_only=True):
                    cells = ["" if v is None else str(v) for v in row]
                    if any(cells):
                        line = " | ".join(cells).rstrip(" |")
                        parts.append(line)
                        size += len(line)
                    if size > MAX_CHARS:
                        break
            book.close()
            return "\n".join(parts)
        if kind == ".pptx":
            import pptx
            deck = pptx.Presentation(str(path))
            parts = []
            for i, slide in enumerate(deck.slides, 1):
                parts.append(f"[slide {i}]")
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                        parts.append(shape.text_frame.text)
            return "\n".join(parts)
    except ImportError as e:
        package = {".docx": "python-docx", ".pdf": "pypdf", ".xlsx": "openpyxl",
                   ".pptx": "python-pptx"}[kind]
        raise FileError(f"reading {kind} files needs the {package} package") from e
    except FileError:
        raise
    except Exception as e:            # a damaged or unusual file
        raise FileError(f"could not read it: {type(e).__name__}") from e
    raise FileError(f"{kind} files cannot be read")
