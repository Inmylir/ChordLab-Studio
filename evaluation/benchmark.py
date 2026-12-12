"""Evaluate the ChordLab variants on the verified GuitarSet microphone recordings."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

import mir_eval
import numpy as np
import psutil

from app.audio import decode
from app.chords import VERSION, extract, lab_label, recognize
from app.transcription import MODEL_VERSION, transcribe

COMPARISONS = ("majmin", "root", "majmin_inv", "sevenths", "sevenths_inv", "mirex", "thirds", "triads", "tetrads")
ONNX_VARIANTS = {"btc-onnx": "classic", "btc-overlap": "overlap", "btc-tuned": "tuned", "btc-temporal": "temporal",
                 "btc-cl": "btc-cl", "btc-cl-int8": "btc-cl-int8", "chordnet-2e1d": "chordnet-2e1d",
                 "chordnet-2e1d-int8": "chordnet-2e1d-int8", "ensemble": "ensemble", "btc-fusion": "fusion"}


def reference(path, duration):
    source = json.loads(path.read_text(encoding="utf-8"))
    annotations = [a for a in source["annotations"] if a["namespace"] == "chord"]
    if len(annotations) != 2:
        raise ValueError(f"Expected instructed and inferred-performed chord tracks: {path.name}")
    rows = annotations[0]["data"]  # Upstream convention: first chord annotation is instructed.
    labels = [row["value"].replace(":min11", ":min7(11)").replace(":maj11", ":maj7(11)") for row in rows]
    intervals = np.asarray([[row["time"], row["time"] + row["duration"]] for row in rows])
    return mir_eval.util.adjust_intervals(intervals, labels, 0, duration, start_label="N", end_label="N")


def matching_boundaries(reference, predicted, limit=.15):
    pred = list(predicted)
    correct = 0
    for edge in reference:
        matches = [(abs(p - edge), i) for i, p in enumerate(pred) if abs(p - edge) <= limit]
        if matches:
            _, idx = min(matches)
            pred.pop(idx)
            correct += 1
    return correct


def metrics(ref, prediction, duration):
    p_intervals, p_labels = prediction
    p_intervals, p_labels = mir_eval.util.adjust_intervals(
        np.asarray(p_intervals), p_labels, 0, duration, start_label="N", end_label="N")
    reference_intervals, reference_labels = ref
    intervals, labels, estimated = mir_eval.util.merge_labeled_intervals(
        reference_intervals, reference_labels, p_intervals, p_labels)
    weight = np.diff(intervals, axis=1).ravel()
    result = {}
    for label in COMPARISONS:
        values = getattr(mir_eval.chord, label)(labels, estimated)
        valid = values >= 0
        result[label] = [float(np.dot(values[valid], weight[valid])), float(sum(weight[valid]))]
    ref_roots, ref_bitmaps, ref_bass = mir_eval.chord.encode_many(labels, reduce_extended_chords=True)
    pred_roots, pred_bitmaps, pred_bass = mir_eval.chord.encode_many(estimated, reduce_extended_chords=True)
    equal = (ref_roots == pred_roots) & (ref_bass == pred_bass) & (ref_bitmaps == pred_bitmaps).all(axis=1)
    complex_mask = (ref_bitmaps.sum(axis=1) > 3) | np.array([not re.search(r":(?:maj|min)$", label) and label != "N" for label in labels])
    inversion_mask = ref_bass > 0
    known = np.array(labels) != "X"
    for name, mask in [("full", ref_roots != -2), ("complex", complex_mask), ("inversions", inversion_mask)]:
        mask = mask & known
        result[name] = [float(weight[equal & mask].sum()), float(weight[mask].sum())]
    result["coverage"] = [float(weight[np.array(estimated) != "N"].sum()), duration]
    result["unrecognized_on_chord"] = [float(weight[(np.array(estimated) == "N") & (ref_roots >= 0)].sum()),
                                       float(weight[ref_roots >= 0].sum())]
    known_reference = np.array(reference_labels) != "X"
    ends = reference_intervals[:, 1]
    reference_edges = ends[:-1][known_reference[:-1] & known_reference[1:]]
    prediction_edges = p_intervals[:-1, 1]
    left = np.searchsorted(ends, prediction_edges, side="left")
    right = np.searchsorted(ends, prediction_edges, side="right")
    prediction_edges = prediction_edges[known_reference[left] & known_reference[right]]
    matches = matching_boundaries(reference_edges, prediction_edges)
    result["boundary_precision"] = [matches, len(prediction_edges)]
    result["boundary_recall"] = [matches, len(reference_edges)]
    return result


def midi_report(path, wav, duration):
    source = json.loads(path.read_text(encoding="utf-8"))
    truth = [n for a in source["annotations"] if a["namespace"] == "note_midi" for n in a["data"]
             if n["duration"] > 0 and n["time"] >= 0]
    notes = transcribe(wav, duration)
    ref_int = np.array([[n["time"], n["time"] + n["duration"]] for n in truth]).reshape(-1, 2)
    est_int = np.array([[n["start"], n["end"]] for n in notes]).reshape(-1, 2)
    ref_p = 440 * (2 ** ((np.array([n["value"] for n in truth], dtype=float) - 69) / 12))
    est_p = 440 * (2 ** ((np.array([n["pitch"] for n in notes], dtype=float) - 69) / 12))
    onset = mir_eval.transcription.precision_recall_f1_overlap(ref_int, ref_p, est_int, est_p, offset_ratio=None)
    both = mir_eval.transcription.precision_recall_f1_overlap(ref_int, ref_p, est_int, est_p)
    return {"onset_f1": onset[2], "onset_offset_f1": both[2], "onset_precision": onset[0],
            "onset_recall": onset[1], "missed": len(ref_p) - round(len(ref_p) * onset[1]),
            "false_positives": len(est_p) - round(len(est_p) * onset[0]),
            "reference_notes": len(ref_p), "estimated_notes": len(est_p)}


def aggregate(rows):
    totals = defaultdict(lambda: [0., 0.])
    for row in rows:
        for metric, (hits, possible) in row["metrics"].items():
            totals[metric][0] += hits
            totals[metric][1] += possible
    return {metric: {"value": hits / possible if possible else None, "numerator": hits, "denominator": possible}
            for metric, (hits, possible) in totals.items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("development", "held-out"), required=True)
    parser.add_argument("--models", nargs="+", choices=("quick", "standard", "high", "chordino", "btc", "btc-large", *ONNX_VARIANTS), default=["quick", "standard", "high"])
    parser.add_argument("--midi", action="store_true", help="GuitarSet diagnostic only. Basic Pitch trained on GuitarSet.")
    args = parser.parse_args()
    all_files = sorted(args.dataset.rglob("*_mic.wav"))
    if len(all_files) != 360:
        raise ValueError(f"The full source set contains 360 WAVs, found {len(all_files)}")
    files = [f for f in all_files if f.stem.endswith("_comp_mic") and
             (f.name.startswith("00_") == (args.split == "development"))]
    index = {p.stem: p for p in args.dataset.rglob("*.jams")}
    logs = defaultdict(list)
    midi = []
    with tempfile.TemporaryDirectory() as scratch:
        wav = Path(scratch) / "analysis.wav"
        for audio in files:
            annotation = index[audio.stem.removesuffix("_mic")]
            duration = decode(audio, wav, 1800)
            ref = reference(annotation, duration)
            for model in args.models:
                started = time.perf_counter()
                if model in ONNX_VARIANTS:
                    from app.btc_onnx import predict
                    features = extract(wav, "standard")
                    variant = ONNX_VARIANTS[model]
                    if variant not in {"classic", "overlap", "tuned"}:
                        from app.theory import keys, rhythm
                        local_keys = keys(features, duration)[1]
                        beats = rhythm(features, duration)["beats"]
                    else:
                        local_keys, beats = [], []
                    chords, _ = predict(wav, duration, features.bass, variant=variant, beats=beats, keys=local_keys)
                    starts, ends, labs = zip(*[(c["start"], c["end"], lab_label(c["chord"])) for c in chords])
                elif model.startswith("btc"):
                    from btc import predict
                    starts, ends, labs = zip(*predict(wav, duration, model == 'btc-large'))
                elif model == "chordino":
                    out = subprocess.check_output(["node", str(Path(__file__).with_name("chordino.mjs")), str(wav)], text=True)
                    rows = json.loads(out)
                    starts, ends, labs = zip(*rows)
                else:
                    features = extract(wav, model)
                    chords, _ = recognize(features, duration, model)
                    starts = [c["start"] for c in chords]
                    ends = [c["end"] for c in chords]
                    labs = [lab_label(c["chord"]) for c in chords]
                profile = re.search(r"_([A-Za-z]+)\d+-", audio.name)[1]
                logs[model].append({"file": audio.name, "profile": profile, "duration": duration,
                                    "seconds": time.perf_counter() - started, "rss_bytes": psutil.Process().memory_info().rss,
                                    "metrics": metrics(ref, [np.column_stack((starts, ends)), list(labs)], duration)})
            if args.midi:
                midi.append(dict(midi_report(annotation, wav, duration), file=audio.name))
    output = {"dataset": "GuitarSet v1 microphone, Zenodo 3371780", "split": args.split,
              "selection": "all comp excerpts, development player 00, held-out players 01-05",
              "reference": "GuitarSet instructed chords (lead-sheet aligned by dataset)",
              "tracks": len(files), "duration": sum(row["duration"] for row in next(iter(logs.values()))),
              "versions": {"chroma": VERSION, "midi": MODEL_VERSION, "mir_eval": mir_eval.__version__},
              "models": {model: {"summary": aggregate(rows), "tracks": rows,
                                 "profiles": {p: aggregate([r for r in rows if r["profile"] == p])
                                              for p in {r["profile"] for r in rows}}} for model, rows in logs.items()},
              "midi": midi}
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    for model, result in output["models"].items():
        print(model, result["summary"]["majmin"])


if __name__ == "__main__":
    main()
