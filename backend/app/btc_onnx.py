"""BTC inference on the same 22.05 kHz timeline as the rest of the analysis."""
from functools import lru_cache
from hashlib import sha256
from itertools import groupby
import json
import os
from pathlib import Path

import librosa
import numpy as np
from scipy.special import softmax
import soundfile as sf

from .audio import RATE
from .chords import FLATS, NAMES, QUALITIES, STEP, parse

BTC_VERSION = "btc-large-ismir19-onnx"
FRAME_COUNT = 108
TIME_STEP = 10 / FRAME_COUNT
SUFFIXES = {v[2]: key for key, v in QUALITIES.items()}
SUFFIXES["minmaj7"] = "mMaj7"


def model_root():
    default = Path(__file__).resolve().parents[2] / "model-configs"
    return Path(os.getenv("CHORDLAB_MODEL_PATH", str(default)))


def available():
    return (model_root() / "btc-large.onnx").is_file()


@lru_cache(maxsize=1)
def load_model():
    import onnxruntime as ort

    folder = model_root()
    props = json.loads((folder / "btc-large.json").read_text(encoding="utf8"))
    blob = (folder / "btc-large.onnx").read_bytes()
    if not props.get("onnx_sha256") or sha256(blob).hexdigest() != props["onnx_sha256"]:
        raise ValueError("BTC_CHECKSUM_INVALID")
    options = ort.SessionOptions()
    options.intra_op_num_threads = int(os.getenv("CHORDLAB_MODEL_THREADS", "1"))
    options.inter_op_num_threads = 1
    return ort.InferenceSession(blob, options, providers=["CPUExecutionProvider"]), props


def logits(path, checkpoint=lambda: None):
    model, config = load_model()
    result = []
    with sf.SoundFile(path) as audio:
        for block in audio.blocks(blocksize=RATE * 10, dtype="float32"):
            checkpoint()
            if len(block) < 512:
                block = np.pad(block, (0, 512 - len(block)))
            cqt = librosa.cqt(block, sr=RATE, n_bins=144, bins_per_octave=24, hop_length=2048)
            x = ((np.log(np.abs(cqt.T) + 1e-6) - config["mean"]) / config["std"]).astype(np.float32)
            valid = min(FRAME_COUNT, len(x))
            x = np.pad(x[:FRAME_COUNT], ((0, max(0, FRAME_COUNT - len(x))), (0, 0)))
            result.append(model.run(["logits"], {"features": x[None, ...]})[0][0, :valid])
    return np.concatenate(result), config["labels"]


def display(symbol):
    if symbol in {"N", "X"}:
        return "N"
    root, _, quality = symbol.partition(":")
    return FLATS.get(root, root) + SUFFIXES.get(quality, "")


def predict(path, duration, bass=None, smooth=True, checkpoint=lambda: None):
    matrix, labels = logits(path, checkpoint)
    limit = min(len(matrix), int(np.ceil(duration / TIME_STEP)))
    matrix = softmax(matrix[:limit], axis=1)
    best = matrix.argmax(axis=1)
    unknown = labels.index("X")
    best[best == unknown] = labels.index("N")
    priors = [display(label) for label in labels]
    rows = []
    cursor = 0
    for prediction, same in groupby(best):
        end = cursor + sum(1 for _ in same)
        s = cursor * TIME_STEP
        e = duration if end == limit else min(duration, end * TIME_STEP)
        if e <= s:
            break
        average = matrix[cursor:end].mean(0)
        choice = priors[prediction]
        unique = {choice}
        other = []
        for item in average.argsort()[::-1]:
            alt = priors[item]
            if alt not in unique:
                unique.add(alt)
                other.append({"chord": alt, "score": round(float(average[item]), 5)})
                if len(other) == 3:
                    break
        rows.append(parse(choice, s, e, alternatives=other, confidence=round(float(average[prediction]), 5),
                          confidence_type="uncalibrated_model_softmax", source="btc_native", inferred_fields=[]))
        cursor = end
    if bass is None or not smooth:
        return rows, rows
    refined = [dict(row) for row in rows]
    for row in refined:
        if not row["root"] or row["end"] - row["start"] < .28:
            continue
        lo = round(row["start"] / STEP)
        hi = max(lo + 1, min(len(bass), round(row["end"] / STEP)))
        if lo >= len(bass):
            continue
        summary = bass[lo:hi].mean(0)
        peak = int(summary.argmax())
        root = NAMES.index(row["root"])
        if peak != root and summary[peak] > .46 and summary[root] < .13 and NAMES[peak] in row["notes"]:
            row["bass"] = NAMES[peak]
            row["chord"] += "/" + row["bass"]
            row["inferred_fields"] = ["bass"]
    return refined, rows
