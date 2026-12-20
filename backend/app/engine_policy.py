"""Production chord engines. Keep offline comparisons outside the dispatch table."""
import os
from pathlib import Path
from typing import Literal

Engine = Literal["multiview", "electronic", "electronic-short"]
DEFAULT: Engine = "multiview"
MODELS = {
    DEFAULT: "btc-ismir19-btc-cl-int8-multiview-v1",
    "electronic": "btc-ismir19-btc-cl-int8-electronic-v1",
    "electronic-short": "btc-ismir19-btc-cl-int8-short-rc1",
}
# Old clients may submit saved selections. Never expose these as new choices.
LEGACY = frozenset(("auto", "classic", "temporal", "fusion", "btc-cl-int8", "chordnet-2e1d-int8", "ensemble"))


def model_root():
    return Path(os.getenv("CHORDLAB_MODEL_PATH", str(Path(__file__).resolve().parents[2] / "model-configs")))


def available(name="btc-large"):
    root = model_root()
    return all((root / f"{name}.{ext}").is_file() for ext in ("onnx", "json"))


def chord_engines():
    return list(MODELS) if available() and available("btc-cl-int8") else []


def default_chord_model(engines):
    if DEFAULT in engines:
        return MODELS[DEFAULT]
    # A minimal installation may only have the base network.
    return "btc-large-ismir19-onnx-temporal" if available() else "chordlab-chroma-1.1"


def current_options(options):
    """Copy saved options without changing completed jobs or MIDI/stem preferences."""
    choice = options.get("engine", DEFAULT)
    return dict(options, engine=choice if choice in MODELS else DEFAULT)
