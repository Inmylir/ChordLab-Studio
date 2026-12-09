"""Compare shipped chord models on both unmodified SWD v2.1 performances."""
import argparse
import csv
from hashlib import file_digest
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

import mir_eval
import numpy as np

from app.audio import decode
from app.btc_onnx import predict
from app.chords import extract, lab_label
from app.theory import keys, rhythm
from app.transcription import projection, refine_inversions, transcribe
from benchmark import aggregate, metrics

SOURCE_MD5 = "591c377c6d3db522fd159b8b70180978"
PERFORMERS = ("HU33", "SC06")


def labels_with_relative_bass(label):
    symbol, separator, bass = label.partition("/")
    if not separator:
        return symbol
    root = symbol.split(":", 1)[0]
    degree = ("1", "b2", "2", "b3", "3", "4", "b5", "5", "b6", "6", "b7", "7")
    shift = (mir_eval.chord.pitch_class_to_semitone(bass) - mir_eval.chord.pitch_class_to_semitone(root)) % 12
    return symbol + "/" + degree[shift]


def reference(source, name, duration):
    raw = source.read("02_Annotations/ann_audio_chord/" + name + ".csv").decode("utf-8")
    rows = csv.DictReader(raw.splitlines(), delimiter=";")
    intervals, labels = [], []
    previous = 0.
    for row in rows:
        start, end = float(row["start"]), float(row["end"])
        if start < previous:
            raise ValueError(f"Overlapping annotations: {name} {previous} > {start}")
        if start > previous:
            intervals.append((previous, start))
            labels.append("N")
        intervals.append((start, end))
        labels.append(labels_with_relative_bass(row["shorthand"]))
        previous = end
    return mir_eval.util.adjust_intervals(np.asarray(intervals), labels, 0, duration, start_label="N", end_label="N")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--high-only", action="store_true", help="Measure the deployed high-detail preset, including bass transcription")
    args = parser.parse_args()
    with args.archive.open("rb") as source:
        if file_digest(source, "md5").hexdigest() != SOURCE_MD5:
            raise ValueError("The archive does not match the official SWD v2.1 checksum")
    rows = {"high": []} if args.high_only else {"classic": [], "fusion": []}
    with ZipFile(args.archive) as source, TemporaryDirectory() as directory:
        temporary = Path(directory)
        names = sorted(n for n in source.namelist() if re.fullmatch(
            r"01_RawData/audio_wav/Schubert_D911-\d\d_(?:HU33|SC06)\.wav", n))
        if len(names) != 48:
            raise ValueError(f"Expected both 24-song performances, found {len(names)}")
        for member in names:
            name, original = Path(member).stem, temporary / "original.wav"
            with source.open(member) as input_file, original.open("wb") as output_file:
                shutil.copyfileobj(input_file, output_file)
            wav = temporary / "decoded.wav"
            duration = decode(original, wav, 1800, "wav")
            ref = reference(source, name, duration)
            features = extract(wav, "high" if args.high_only else "standard")
            beats, local_keys = rhythm(features, duration)["beats"], keys(features, duration)[1]
            for variant in rows:
                start = perf_counter()
                predicted, _ = predict(wav, duration, features.bass, variant="temporal" if args.high_only else variant,
                                       beats=beats, keys=local_keys, harmonic=args.high_only)
                if args.high_only:
                    predicted = refine_inversions(predicted, projection(transcribe(wav, duration), "bass"))
                intervals = [(row["start"], row["end"]) for row in predicted]
                labels = [lab_label(row["chord"]) for row in predicted]
                rows[variant].append({"file": name, "performance": name[-4:], "duration": duration,
                                      "inference_seconds": round(perf_counter() - start, 3),
                                      "metrics": metrics(ref, (intervals, labels), duration)})
            print(name, flush=True)
    versions = {"high": "BTC temporal + HPSS + Basic Pitch bass"} if args.high_only else {
        "classic": "BTC ISMIR19 large ONNX", "fusion": "BTC + BTC-CL INT8",
    }
    output = {
        "dataset": "Schubert Winterreise Dataset v2.1, Zenodo 10839767", "checksum_md5": SOURCE_MD5,
        "recordings": 48, "works": 24, "duration": sum(row["duration"] for row in next(iter(rows.values()))),
        "reference": "Published aligned chord annotations in shorthand column, absolute bass converted to relative",
        "versions": {**versions, "mir_eval": mir_eval.__version__},
        "models": {model: {"summary": aggregate(values), "tracks": values, "performances": {
            performer: aggregate([row for row in values if row["performance"] == performer]) for performer in PERFORMERS
        }} for model, values in rows.items()},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
