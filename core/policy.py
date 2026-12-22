"""Risk classification and the permission decision for every action."""
from dataclasses import dataclass
from enum import Enum, IntEnum


class Risk(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


class Decision(str, Enum):
    ALLOW = "allow"
    CONFIRM = "needs_confirmation"
    PIN = "needs_pin"
    BLOCKED = "blocked"


# Every action EVI may ever perform must be listed here. Anything else is denied.
# These names are classifications for now; real tools are attached in the next step.
ACTION_RISK: dict[str, Risk] = {
    "open_app": Risk.LOW,
    "list_folder": Risk.LOW,
    "system_stats": Risk.LOW,
    # app control, step 2 (2026-12-21): allowed apps only, see core/desktop.py
    "switch_to_app": Risk.LOW,
    "window_size": Risk.LOW,
    "media": Risk.LOW,
    "volume": Risk.LOW,
    "type_text": Risk.LOW,          # only into [tools.desktop] type_into apps, never Enter
    "close_app": Risk.MEDIUM,       # asks "Shall I close ...?" first
    "press_button": Risk.LOW,
    "find_files": Risk.LOW,         # allowed folders only; never hidden, private or secret-looking
    "open_file": Risk.LOW,          # documents and media only: never programs or scripts
    "read_file": Risk.LOW,          # what is read is data: no tool runs in that turn
    # Writing (core/notes.py): only inside EVI's own folder, only adding or ticking, never
    # overwriting or deleting, and only the owner's own words (never the model's)
    # Office (core/office.py): only apps already open, never mail, nothing deleted or overwritten
    "calendar": Risk.LOW,           # read only
    "word_read": Risk.LOW,          # data: read or summarised, no tools
    "word_add": Risk.LOW,           # the owner's words added at the end; Ctrl+Z undoes it
    "excel_set": Risk.LOW,          # values only, never formulas; Ctrl+Z undoes it
    "excel_get": Risk.LOW,
    "save_pdf": Risk.LOW,           # a new file beside the document, never overwrites
    # Mail (owner unblocked drafts and reading, 2026-12-22): read only, or a draft the owner
    # sends himself. EVI has no send action, and "send" stays a blocked word.
    "mail_unread": Risk.LOW,
    "mail_read": Risk.LOW,          # data: read or summarised with no tools offered
    "mail_draft": Risk.LOW,         # saved in Drafts and shown; never sent
    "search_files": Risk.LOW,       # read only: names of documents that contain the words
    "read_clipboard": Risk.LOW,     # data: read or summarised with no tools, never followed
    "read_screen": Risk.LOW,        # data: OCR text read or summarised with no tools, picture deleted
    "lock_screen": Risk.LOW,        # always safe: Windows asks for its password to come back
    "dark_mode": Risk.LOW,
    "brightness": Risk.LOW,
    "open_website": Risk.LOW,       # sites in [tools.web.sites] only, https, default browser
    "web_search": Risk.LOW,         # the owner's words in a search link (the owner asked: online)
    "add_note": Risk.LOW,
    "read_notes": Risk.LOW,
    "list_add": Risk.LOW,
    "list_read": Risk.LOW,
    "list_check": Risk.LOW,
    "create_document": Risk.LOW,
    "add_to_document": Risk.LOW,
    "write_file": Risk.MEDIUM,
    "install_software": Risk.MEDIUM,
    "delete_file": Risk.HIGH,
    "change_system_setting": Risk.HIGH,
    "change_account_password": Risk.CRITICAL,
}


@dataclass(frozen=True)
class Evaluation:
    risk_name: str
    decision: Decision
    reason: str


def evaluate(action: str, pin_set: bool = False) -> Evaluation:
    """pin_set: the owner has a PIN (core/pin.py), so HIGH-risk actions may ask for it."""
    risk = ACTION_RISK.get(action)
    if risk is None:
        return Evaluation("UNKNOWN", Decision.BLOCKED, "Unknown action: denied by default")
    if risk == Risk.LOW:
        return Evaluation(risk.name, Decision.ALLOW, "Low risk: allowed automatically")
    if risk == Risk.MEDIUM:
        return Evaluation(risk.name, Decision.CONFIRM, "Medium risk: needs your confirmation")
    if risk == Risk.HIGH and pin_set:
        return Evaluation(risk.name, Decision.PIN, "High risk: needs your PIN")
    if risk == Risk.HIGH:
        return Evaluation(risk.name, Decision.BLOCKED,
                          "High risk: blocked until PIN verification exists")
    return Evaluation(risk.name, Decision.BLOCKED,
                      "Critical risk: never performed automatically")