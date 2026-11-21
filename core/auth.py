"""Token authentication. Every client must send: Authorization: Bearer <token>."""
import secrets
from pathlib import Path

from fastapi import Header, HTTPException, status

from core.config import DATA_DIR

TOKEN_FILE = DATA_DIR / "hub_token.txt"


def get_or_create_token(path: Path = TOKEN_FILE) -> str:
    """Return the hub token, generating a random one on first use."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(32)
    path.write_text(token, encoding="utf-8")
    return token


def require_token(authorization: str | None = Header(default=None)) -> None:
    """FastAPI dependency: rejects the request unless the token is valid."""
    prefix = "Bearer "
    if not authorization or not authorization.startswith(prefix):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or malformed token",
        )
    supplied = authorization[len(prefix):]
    # compare_digest avoids leaking information through timing differences
    if not secrets.compare_digest(supplied, get_or_create_token()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )