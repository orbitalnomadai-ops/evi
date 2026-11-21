"""Loads EVI configuration and defines where data lives."""
from pathlib import Path
import tomllib  # built into Python 3.11+

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "evi.toml"
DATA_DIR = ROOT / "data"  # everything EVI stores lives here


def load_config() -> dict:
    with open(CONFIG_PATH, "rb") as f:
        return tomllib.load(f)