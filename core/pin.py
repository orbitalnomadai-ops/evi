"""The owner's PIN for high-risk actions (roadmap 8, owner approved 2026-12-21).

  python -m core.pin set       choose a PIN (4 to 8 digits), typed twice, never shown
  python -m core.pin check     try your PIN
  python -m core.pin remove    remove it (asks for the current PIN)

The PIN itself is never stored: data/pin.json (git-ignored) keeps a random salt and a scrypt
hash, a slow one-way scramble, so the file does not reveal the PIN.
The PIN is typed, never spoken: a spoken PIN can be overheard, and Whisper mishears digits.
"""
import getpass
import hashlib
import hmac
import json
import secrets
import sys
from pathlib import Path

from core.config import DATA_DIR

PIN_FILE = DATA_DIR / "pin.json"
MIN_DIGITS, MAX_DIGITS = 4, 8
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}     # about 50 ms per check: slow for guessing, fine for you


def valid_format(pin: str) -> bool:
    return pin.isdigit() and MIN_DIGITS <= len(pin) <= MAX_DIGITS


def _scramble(pin: str, salt: bytes, params: dict) -> bytes:
    return hashlib.scrypt(pin.encode(), salt=salt, dklen=32, **params)


def _path(path: Path | None) -> Path:
    return path or PIN_FILE          # read at call time, so tests can point it elsewhere


def has_pin(path: Path | None = None) -> bool:
    return _path(path).exists()


def set_pin(pin: str, path: Path | None = None) -> None:
    if not valid_format(pin):
        raise ValueError(f"a PIN is {MIN_DIGITS} to {MAX_DIGITS} digits")
    salt = secrets.token_bytes(16)
    p = _path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"salt": salt.hex(), "scrypt": SCRYPT,
                             "hash": _scramble(pin, salt, SCRYPT).hex()}), encoding="utf-8")


def check_pin(pin: str, path: Path | None = None) -> bool:
    """True only if a PIN is set and this is it."""
    p = _path(path)
    if not p.exists() or not isinstance(pin, str) or not valid_format(pin):
        return False
    data = json.loads(p.read_text(encoding="utf-8"))
    attempt = _scramble(pin, bytes.fromhex(data["salt"]), data["scrypt"])
    return hmac.compare_digest(attempt, bytes.fromhex(data["hash"]))


def remove_pin(path: Path | None = None) -> None:
    _path(path).unlink(missing_ok=True)


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "set":
        if has_pin() and not check_pin(getpass.getpass("Current PIN: ")):
            sys.exit("Wrong PIN; nothing changed.")
        pin = getpass.getpass(f"New PIN ({MIN_DIGITS} to {MAX_DIGITS} digits): ")
        if not valid_format(pin):
            sys.exit(f"A PIN is {MIN_DIGITS} to {MAX_DIGITS} digits; nothing changed.")
        if getpass.getpass("Type it again: ") != pin:
            sys.exit("The two PINs differ; nothing changed.")
        set_pin(pin)
        print("PIN set. Restart the hub (python -m core.run) so it uses it.")
    elif command == "check":
        print("Correct." if check_pin(getpass.getpass("PIN: ")) else "Wrong, or no PIN set.")
    elif command == "remove":
        if not has_pin():
            print("No PIN is set.")
        elif check_pin(getpass.getpass("Current PIN: ")):
            remove_pin()
            print("PIN removed: high-risk actions are blocked again.")
        else:
            sys.exit("Wrong PIN; nothing changed.")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
