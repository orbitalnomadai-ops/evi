"""Starts the hub using the address from config/evi.toml."""
import uvicorn

from core.auth import get_or_create_token
from core.config import load_config

if __name__ == "__main__":
    hub = load_config()["hub"]
    get_or_create_token()  # make sure a token exists before serving
    uvicorn.run("core.main:app", host=hub["host"], port=hub["port"])