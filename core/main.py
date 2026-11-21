"""EVI Hub: the central service that all clients talk to."""
from fastapi import Depends, FastAPI

from core.auth import require_token

app = FastAPI(title="EVI Hub", version="0.1.0")


@app.get("/health")
def health() -> dict:
    """Public. Lets clients check that the hub is running."""
    return {"status": "ok"}


@app.get("/status", dependencies=[Depends(require_token)])
def hub_status() -> dict:
    """Protected. Requires a valid token."""
    return {"hub": "EVI", "version": app.version, "authenticated": True}