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
    "press_button": Risk.LOW,       # press_in apps only; never_press and blocked words refused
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