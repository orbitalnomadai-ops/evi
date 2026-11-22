"""Helpers for choosing a wake-word model: a built-in name or your own .onnx file."""
from pathlib import Path

from core.config import ROOT

MODEL_SUFFIXES = (".onnx", ".tflite")


def is_model_file(spec: str) -> bool:
    return spec.lower().endswith(MODEL_SUFFIXES)


def resolve_wake_model(spec: str) -> str:
    """'hey_jarvis' stays a built-in name; a .onnx path is made absolute
    (relative paths are taken from the project folder)."""
    if is_model_file(spec):
        path = Path(spec).expanduser()
        return str(path if path.is_absolute() else ROOT / path)
    return spec


def wake_label(spec: str) -> str:
    """Readable name for messages: 'hey jarvis' or 'hey evi'."""
    name = Path(spec).stem if is_model_file(spec) else spec
    return name.replace("_", " ")