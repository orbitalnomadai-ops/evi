"""Word, Excel and the Outlook calendar through Office itself (2026-12-22, pywin32, roadmap 20).

    calendar(day, days)          appointments, read only (Outlook classic)
    word_text() / word_add(text) the open Word document: read it (data) or add a paragraph
    excel_get(cell) / excel_set  a cell of the open Excel sheet (values only, never formulas)
    save_pdf()                   the open Word document or Excel workbook as a new PDF beside it

Word and Excel are used only when already open: EVI never starts them in the background and
never touches a document you have not opened. Nothing is deleted or sent; a PDF never
overwrites a file ("Report (2).pdf"). Mail stays out: "mail", "email" and "send" are blocked words.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

CELL = re.compile(r"^[A-Z]{1,3}[1-9]\d{0,6}$")
MAX_TEXT = 1000
MAX_APPOINTMENTS = 20


class OfficeError(Exception):
    """Said to the owner."""


@contextmanager
def _com():
    try:
        import pythoncom
    except ImportError as e:
        raise OfficeError("pywin32 is not installed") from e
    pythoncom.CoInitialize()          # the hub runs each tool in a worker thread
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


def _running(prog: str, name: str):
    import win32com.client
    try:
        return win32com.client.GetActiveObject(prog)
    except Exception as e:
        raise OfficeError(f"{name} is not open; open it first") from e


def calendar(start: date | None = None, days: int = 1) -> list[dict]:
    """Appointments from `start` for `days` days, earliest first."""
    import win32com.client
    start = start or date.today()
    end = start + timedelta(days=max(1, min(int(days), 14)))
    with _com():
        try:
            outlook = win32com.client.Dispatch("Outlook.Application")
            items = outlook.GetNamespace("MAPI").GetDefaultFolder(9).Items   # 9 = calendar
        except Exception as e:
            raise OfficeError("Outlook's calendar could not be read") from e
        items.IncludeRecurrences = True
        items.Sort("[Start]")
        found = items.Restrict(f"[Start] >= '{start:%m/%d/%Y} 12:00 AM' AND "
                               f"[Start] < '{end:%m/%d/%Y} 12:00 AM'")
        out = []
        for item in found:
            begin = datetime.fromtimestamp(item.Start.timestamp())
            out.append({"start": begin.strftime("%Y-%m-%d %H:%M"), "all_day": bool(item.AllDayEvent),
                        "subject": str(item.Subject or "")[:120],
                        "location": str(item.Location or "")[:80]})
            if len(out) >= MAX_APPOINTMENTS:
                break
        return out


def word_text() -> dict:
    with _com():
        word = _running("Word.Application", "Word")
        if word.Documents.Count == 0:
            raise OfficeError("no Word document is open")
        doc = word.ActiveDocument
        return {"name": str(doc.Name), "text": str(doc.Content.Text)[:20_000]}


def word_add(text: str) -> dict:
    text = " ".join(str(text).split())
    if not text or len(text) > MAX_TEXT:
        raise OfficeError("say what to add (at most 1,000 characters)")
    with _com():
        word = _running("Word.Application", "Word")
        if word.Documents.Count == 0:
            raise OfficeError("no Word document is open")
        doc = word.ActiveDocument
        doc.Content.InsertParagraphAfter()
        doc.Content.InsertAfter(text)
        return {"name": str(doc.Name), "added": text}


def _cell(cell: str) -> str:
    cell = re.sub(r"\s+", "", str(cell)).upper()
    if not CELL.match(cell):
        raise OfficeError(f"'{cell}' is not a cell like B2")
    return cell


def _value(value: str):
    value = " ".join(str(value).split())
    if not value or len(value) > 200:
        raise OfficeError("say a value (at most 200 characters)")
    if value[0] in "=+-@" and not re.match(r"^-?\d", value):
        raise OfficeError("formulas are not entered by voice")
    number = value.replace(" ", "")
    if re.match(r"^-?\d+([.,]\d+)?$", number):
        number = number.replace(",", ".")
        return float(number) if "." in number else int(number)
    return value


def excel_set(cell: str, value: str) -> dict:
    cell, value = _cell(cell), _value(value)
    with _com():
        excel = _running("Excel.Application", "Excel")
        if excel.Workbooks.Count == 0:
            raise OfficeError("no Excel workbook is open")
        sheet = excel.ActiveSheet
        sheet.Range(cell).Value = value
        return {"cell": cell, "value": value, "sheet": str(sheet.Name)}


def excel_get(cell: str) -> dict:
    cell = _cell(cell)
    with _com():
        excel = _running("Excel.Application", "Excel")
        if excel.Workbooks.Count == 0:
            raise OfficeError("no Excel workbook is open")
        sheet = excel.ActiveSheet
        return {"cell": cell, "value": sheet.Range(cell).Text, "sheet": str(sheet.Name)}


def _free(path: Path) -> Path:
    n, candidate = 2, path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def save_pdf(app: str, fallback: Path) -> dict:
    """The active Word document or Excel workbook as a new PDF beside it (or in `fallback`
    when it was never saved)."""
    with _com():
        if app == "word":
            word = _running("Word.Application", "Word")
            if word.Documents.Count == 0:
                raise OfficeError("no Word document is open")
            doc = word.ActiveDocument
            folder = Path(str(doc.Path)) if str(doc.Path) else fallback
            target = _free(folder / (Path(str(doc.Name)).stem + ".pdf"))
            doc.ExportAsFixedFormat(str(target), 17)          # 17 = PDF
        elif app == "excel":
            excel = _running("Excel.Application", "Excel")
            if excel.Workbooks.Count == 0:
                raise OfficeError("no Excel workbook is open")
            book = excel.ActiveWorkbook
            folder = Path(str(book.Path)) if str(book.Path) else fallback
            target = _free(folder / (Path(str(book.Name)).stem + ".pdf"))
            book.ExportAsFixedFormat(0, str(target))         # 0 = PDF
        else:
            raise OfficeError("PDF from Word or Excel only")
        return {"pdf": target.name, "path": str(target)}


def front_office_app() -> str | None:
    """'word' or 'excel', whichever is open (Word first if both), else None."""
    import win32com.client
    with _com():
        for prog, name in (("Word.Application", "word"), ("Excel.Application", "excel")):
            try:
                app = win32com.client.GetActiveObject(prog)
                count = app.Documents.Count if name == "word" else app.Workbooks.Count
                if count:
                    return name
            except Exception:
                continue
    return None


# ---- mail (owner unblocked drafts and reading, 2026-12-22). "send" stays a blocked word, and
# this module never calls .Send(): a draft is saved in Drafts and shown for the owner to send.

def _outlook():
    import win32com.client
    try:
        return win32com.client.Dispatch("Outlook.Application")
    except Exception as e:
        raise OfficeError("Outlook could not be reached") from e


def _sender(item) -> str:
    return str(getattr(item, "SenderName", "") or "")[:80]


def mail_unread(count: int = 5) -> dict:
    """How many unread messages the inbox has, and the newest few (sender and subject)."""
    with _com():
        inbox = _outlook().GetNamespace("MAPI").GetDefaultFolder(6)        # 6 = inbox
        unread = inbox.Items.Restrict("[UnRead] = True")
        unread.Sort("[ReceivedTime]", True)
        out = []
        for item in unread:
            out.append({"sender": _sender(item), "subject": str(item.Subject or "")[:120]})
            if len(out) >= max(1, min(int(count), 10)):
                break
        return {"unread": unread.Count, "messages": out}


def mail_read(sender: str = "") -> dict:
    """The newest message in the inbox (from `sender` if given), as data. Not marked read."""
    from core.language import words
    wanted = words(sender)
    with _com():
        items = _outlook().GetNamespace("MAPI").GetDefaultFolder(6).Items
        items.Sort("[ReceivedTime]", True)
        for n, item in enumerate(items):
            if n > 300:
                break
            if getattr(item, "Class", 0) != 43:                              # 43 = a mail item
                continue
            if wanted and not all(w in " ".join(words(_sender(item))) for w in wanted):
                continue
            return {"sender": _sender(item), "subject": str(item.Subject or "")[:200],
                    "body": str(item.Body or "")[:20_000]}
    raise OfficeError(f"no message from {sender}" if sender else "the inbox is empty")


def mail_draft(to: str, subject: str, body: str, attachment: str = "") -> dict:
    """A draft to someone in the owner's address book, shown in Outlook. Never sent.
    attachment: a path already checked by core/tools.py (allowed folders, file rules)."""
    to = " ".join(str(to).split())[:80]
    body = " ".join(str(body).split())[:MAX_TEXT]
    subject = " ".join(str(subject).split())[:120]
    if not to:
        raise OfficeError("say who the email is for")
    with _com():
        mail = _outlook().CreateItem(0)                                    # 0 = a mail item
        recipient = mail.Recipients.Add(to)
        if not recipient.Resolve():
            mail.Delete()
            raise OfficeError(f"I could not find {to} in your contacts")
        mail.Subject = subject
        mail.Body = body
        if attachment:
            mail.Attachments.Add(str(attachment))
        mail.Save()                                                        # into Drafts
        mail.Display(False)                                                # shown; you send it
        return {"to": str(recipient.Name), "subject": subject, "drafted": True,
                "attached": Path(attachment).name if attachment else ""}
