"""Evaluate Basic Pitch timing and thresholds on a fixed, work-grouped SMD split."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import fmean
from tempfile import TemporaryDirectory
from time import perf_counter

import mir_eval
import soundfile as sf

from app.audio import RATE, decode
from app.transcription import (
    DECODER_PROFILES, MODEL_SHA256, MODEL_VERSION, activation_blocks, decode_activations, scoped_notes,
)
from smd_midi import legacy_decode, midi_events, score


# Tuple order is onset threshold, frame threshold, minimum length in frames, gap tolerance in frames.
PROFILES = {"legacy": None, "sample_clock": DECODER_PROFILES["general"], "short_notes": (.50, .30, 5, 11),
            "release_045": (.50, .45, 5, 7), "release_055": (.50, .55, 5, 7),
            "strong_onsets": DECODER_PROFILES["piano"]}


def subset(path):
    composer, work, *_ = path.stem.split("_")
    work = re.sub(r"-\d+$", "", work)
    group = f"{composer}_{work}".encode()
    return "development" if sha256(group).digest()[0] % 3 == 0 else "held-out"


def analyze(wav, duration, profiles):
    results = {profile: [] for profile in profiles}
    for start, stop, offset, count, windows in activation_blocks(wav, lambda: None):
        for profile, notes in results.items():
            settings = PROFILES[profile]
            output = (legacy_decode(windows, count) if settings is None else
                      decode_activations(windows, count, settings, include_bends=False))
            notes.extend((note["start"], note["end"], note["pitch"]) for note in
                         scoped_notes(output, start, stop, offset, duration, "transcription"))
    return {profile: sorted(notes) for profile, notes in results.items()}


def smd_tracks(root, split):
    files = sorted((root / "wav_22050_mono").glob("*.wav"))
    if len(files) != 50:
        raise ValueError(f"Expected complete SMD v2, found {len(files)} recordings")
    for wav in files:
        if subset(wav) != split:
            continue
        info = sf.info(wav)
        if info.samplerate != RATE or info.channels != 1 or info.frames <= 0:
            raise ValueError(f"Unexpected WAV format: {wav.name}")
        duration = info.frames / RATE
        yield wav.stem, wav, duration, midi_events(root / "midi" / (wav.stem + ".mid"), duration)


def guitarset_tracks(root, split):
    files = sorted(root.glob("*_comp_mic.wav"))
    if len(files) != 180:
        raise ValueError(f"Expected all 180 GuitarSet comping tracks, found {len(files)}")
    with TemporaryDirectory() as directory:
        wav = Path(directory) / "decoded.wav"
        for path in files:
            if path.name.startswith("00_") != (split == "development"):
                continue
            duration = decode(path, wav, 1800)
            annotation = root / (path.stem.removesuffix("_mic") + ".jams")
            data = json.loads(annotation.read_text(encoding="utf-8"))["annotations"]
            truth = [(note["time"], min(duration, note["time"] + note["duration"]), int(note["value"]))
                     for string in data if string["namespace"] == "note_midi" for note in string["data"]
                     if note["duration"] > 0 and 0 <= note["time"] < duration]
            yield path.stem, wav, duration, sorted(truth)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--source", choices=("smd", "guitarset"), default="smd")
    parser.add_argument("--split", choices=("development", "held-out"), required=True)
    parser.add_argument("--profiles", nargs="+", choices=tuple(PROFILES), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    tracks = smd_tracks if args.source == "smd" else guitarset_tracks
    dataset, doi = ("Saarland Music Data: MIDI-Audio Piano Music v2", "10.5281/zenodo.13753319")
    if args.source == "guitarset":
        dataset, doi = "GuitarSet v1 microphone, domain diagnostic (model training corpus)", "10.5281/zenodo.3371780"
    started = perf_counter()
    records = {profile: [] for profile in args.profiles}
    selected = []
    for name, wav, duration, truth in tracks(args.dataset, args.split):
        selected.append(name)
        for profile, prediction in analyze(wav, duration, args.profiles).items():
            records[profile].append({"file": name, "profile": profile, "duration": duration,
                                     **score(truth, prediction, duration)})
        print(name, flush=True)
    rates = ("onset_f1", "onset_offset_f1", "onset_precision", "onset_recall", "frame_pitch_accuracy")
    counts = ("reference_notes", "predicted_notes", "false_negatives", "false_positives")
    output = {
        "dataset": dataset, "doi": doi, "split": args.split, "files": selected,
        "analysis_seconds": perf_counter() - started, "model": MODEL_VERSION, "sha256": MODEL_SHA256,
        "mir_eval": mir_eval.__version__, "models": {
            profile: {"decoder_settings": PROFILES[profile], "duration": sum(row["duration"] for row in rows),
                      "macro": {metric: fmean(row[metric] for row in rows) for metric in rates},
                      "totals": {metric: sum(row[metric] for row in rows) for metric in counts}}
            for profile, rows in records.items()},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    with args.output.with_suffix(".csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(next(iter(records.values()))[0]))
        writer.writeheader()
        writer.writerows(row for rows in records.values() for row in rows)
    print({name: model["macro"] for name, model in output["models"].items()})


if __name__ == "__main__":
    main()
