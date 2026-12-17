"""BTC inference on the same 22.05 kHz timeline as the rest of the analysis."""
from functools import lru_cache
from hashlib import sha256
from itertools import groupby
import json
import os
from pathlib import Path

import librosa
import numpy as np
from scipy.special import logsumexp, softmax
import soundfile as sf

from .audio import RATE
from .chord_symbols import FLATS, NAMES, QUALITIES, parse
from .chords import STEP
from .chord_postprocess import blend, overlap_logits, refine_sevenths, temporal_path

BTC_VERSION = "btc-large-ismir19-onnx"
FRAME_COUNT = 108
TIME_STEP = 10 / FRAME_COUNT
FEATURE_HOP = 2048
FEATURE_STEP = FEATURE_HOP / RATE
SUFFIXES = {v[2]: key for key, v in QUALITIES.items()}
SUFFIXES["minmaj7"] = "mMaj7"


def model_root():
    default = Path(__file__).resolve().parents[2] / "model-configs"
    return Path(os.getenv("CHORDLAB_MODEL_PATH", str(default)))


def available(name="btc-large"):
    root = model_root()
    return (root / f"{name}.onnx").is_file() and (root / f"{name}.json").is_file()


@lru_cache(maxsize=1)
def load_model(name="btc-large"):
    import onnxruntime as ort

    folder = model_root()
    props = json.loads((folder / f"{name}.json").read_text(encoding="utf8"))
    blob = (folder / f"{name}.onnx").read_bytes()
    if not props.get("onnx_sha256") or sha256(blob).hexdigest() != props["onnx_sha256"]:
        raise ValueError("CHORD_MODEL_CHECKSUM_INVALID")
    options = ort.SessionOptions()
    options.intra_op_num_threads = int(os.getenv("CHORDLAB_MODEL_THREADS", "1"))
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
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


def aligned_features(path, config, tuning=False, harmonic=False, checkpoint=lambda: None):
    """Extract CQT on a continuous sample clock while bounding temporary spectra."""
    block_frames = 320
    padding = 36
    matrices = []
    with sf.SoundFile(path) as audio:
        if tuning:
            audio.seek(max(0, min(audio.frames // 4, audio.frames - RATE * 8)))
            sample = audio.read(RATE * 8, dtype="float32")
            offset = float(librosa.estimate_tuning(y=sample, sr=RATE, bins_per_octave=24)) if np.max(np.abs(sample)) > 1e-4 else 0
        else:
            offset = None  # Upstream CQT resolves tuning itself from the supplied chunk.
        total = (audio.frames + FEATURE_HOP - 1) // FEATURE_HOP
        for index in range(0, total, block_frames):
            checkpoint()
            begin = max(0, index - padding)
            end = min(total, index + block_frames + padding)
            audio.seek(begin * FEATURE_HOP)
            samples = audio.read((end - begin) * FEATURE_HOP, dtype="float32")
            if len(samples) < 512:
                samples = np.pad(samples, (0, 512 - len(samples)))
            if harmonic and len(samples) >= 2048:
                samples = librosa.effects.harmonic(samples, margin=1.5)
            spectrum = librosa.cqt(samples, sr=RATE, n_bins=144, bins_per_octave=24,
                                   hop_length=FEATURE_HOP, tuning=offset)
            lo = index - begin
            span = min(block_frames, total - index)
            magnitude = np.abs(spectrum[:, lo:lo+span]).T
            matrix = (np.log(magnitude + 1e-6) - config["mean"]) / config["std"]
            matrices.append(matrix.astype(np.float32, copy=False))
    return np.concatenate(matrices)


def triad_evidence(logits, labels):
    """Pool competing extensions that share the same root and core pitches."""
    groups = {}
    for index, label in enumerate(labels):
        root, _, quality = label.partition(":")
        tones = QUALITIES[SUFFIXES[quality or "maj"]][1] if root not in {"N", "X"} else ()
        core = tuple(tone for tone in tones if tone < 9)
        groups.setdefault((FLATS.get(root, root), core), []).append(index)
    bonus = np.zeros_like(logits)
    for indexes in groups.values():
        if len(indexes) > 1:
            values = logits[:, indexes]
            bonus[:, indexes] = (logsumexp(values, axis=1) - values.max(axis=1))[:, None]
    return bonus


def experimental_logits(path, tuning, harmonic, checkpoint, model="btc-large", *, multiview=False):
    network, config = load_model(model)
    features = aligned_features(path, config, tuning, harmonic, checkpoint)
    def infer(window):
        checkpoint()
        return network.run(["logits"], {"features": window[None, ...]})[0][0]
    matrix = overlap_logits(features, infer, FRAME_COUNT, extra_hop=18 if multiview else None)
    return matrix, config["labels"]


def display(symbol):
    if symbol in {"N", "X"}:
        return "N"
    root, _, quality = symbol.partition(":")
    return FLATS.get(root, root) + SUFFIXES.get(quality, "")


def canonical_labels(labels):
    """Align sharp and flat spellings without merging the N and X classifier states."""
    return [label if label in {"N", "X"} else display(label) for label in labels]


def predict(path, duration, bass=None, smooth=True, checkpoint=lambda: None, variant="classic",
            beats=(), keys=(), harmonic=False, chroma=None):
    if variant == "classic":
        matrix, labels = logits(path, checkpoint)
        step = TIME_STEP
    else:
        sources = {
            "btc-cl": "btc-cl", "btc-cl-int8": "btc-cl-int8", "chordnet-2e1d": "chordnet-2e1d",
            "chordnet-2e1d-int8": "chordnet-2e1d-int8", "ensemble": "btc-cl-int8",
        }
        model = sources.get(variant, "btc-large")
        options = {"multiview": True} if variant == "multiview" else {}
        matrix, labels = experimental_logits(path, variant != "overlap", harmonic, checkpoint, model, **options)
        if variant in {"ensemble", "fusion", "multiview", "electronic", "electronic-short"}:
            load_model.cache_clear()
            secondary = "chordnet-2e1d-int8" if variant == "ensemble" else "btc-cl-int8"
            extra, extra_labels = experimental_logits(path, True, harmonic, checkpoint, secondary, **options)
            matrix = blend(matrix, canonical_labels(labels), extra, canonical_labels(extra_labels))
            del extra
        step = FEATURE_STEP
    limit = min(len(matrix), int(np.ceil(duration / step)))
    matrix = matrix[:limit]
    winner = matrix.argmax(axis=1)
    if smooth and variant not in {"classic", "overlap", "tuned"}:
        evidence = matrix + .35 * triad_evidence(matrix, labels) if variant == "multiview" else matrix
        optimized = temporal_path(evidence, labels, step, beats, keys)
        del evidence
    else:
        optimized = winner
    inferred_quality = None
    if variant in {"electronic", "electronic-short"} and smooth and chroma is not None and len(chroma):
        frames = np.minimum(np.rint(np.arange(limit) * step / STEP).astype(int), len(chroma) - 1)
        context = "short" if variant == "electronic-short" else None
        refined = refine_sevenths(matrix, labels, optimized, chroma[frames], step, beats, keys, context=context)
        inferred_quality = refined != optimized
        optimized = refined
    probabilities = softmax(matrix, axis=1)
    source = "btc_native" if variant in {"classic", "overlap", "tuned", "temporal"} else variant
    rows = compose_segments(winner, probabilities, labels, step, duration, source)
    decoded = rows if optimized is winner else compose_segments(
        optimized, probabilities, labels, step, duration, source, inferred_quality=inferred_quality)
    if bass is None or not smooth:
        return decoded, rows
    return refine_bass(decoded, bass), rows


def compose_segments(best, matrix, labels, step, duration, source, inferred_quality=None):
    best = best.copy()
    limit = len(best)
    unknown = labels.index("X")
    best[best == unknown] = labels.index("N")
    priors = [display(label) for label in labels]
    rows = []
    cursor = 0
    for prediction, same in groupby(best):
        end = cursor + sum(1 for _ in same)
        s = cursor * step
        e = duration if end == limit else min(duration, end * step)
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
        inferred = ["quality"] if inferred_quality is not None and inferred_quality[cursor:end].any() else []
        rows.append(parse(choice, s, e, alternatives=other, confidence=round(float(average[prediction]), 5),
                          confidence_type="uncalibrated_model_softmax", source=source, inferred_fields=inferred))
        cursor = end
    return rows


def refine_bass(rows, bass):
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
            row["inferred_fields"] = [*row.get("inferred_fields", []), "bass"]
    return refined
