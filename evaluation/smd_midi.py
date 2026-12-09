"""Score the shipped Basic Pitch ONNX path against SMD v2 Disklavier MIDI."""
import argparse
from collections import defaultdict, deque
import csv
import json
import math
from pathlib import Path
from statistics import fmean
import time

import mido
import mir_eval
import numpy as np
import soundfile as sf

from app.audio import RATE
from app.transcription import (
    DECODER_PROFILES, DECODER_VERSION, MODEL_SHA256, MODEL_VERSION, OVERLAP_FRAMES, activation_blocks, scoped_notes, transcribe,
)


def legacy_decode(windows, samples):
    from basic_pitch.inference import unwrap_output
    from basic_pitch.note_creation import model_output_to_notes

    unwrapped = {key: unwrap_output(items, samples, OVERLAP_FRAMES) for key, items in windows.items()}
    return model_output_to_notes(unwrapped, onset_thresh=.5, frame_thresh=.3, min_note_len=10)[1]


def midi_events(path, duration):
    sounding = defaultdict(deque)
    events = []
    elapsed = 0.
    # mido iterates merged tracks in time and applies the file's tempo changes.
    for event in mido.MidiFile(path):
        elapsed += event.time
        if event.type not in {"note_on", "note_off"}:
            continue
        key = event.channel, event.note
        if event.type == "note_on" and event.velocity:
            sounding[key].append(elapsed)
        elif sounding[key]:
            start = sounding[key].popleft()
            end = min(elapsed, duration)
            if end > start:
                events.append((start, end, event.note))
    if any(sounding.values()):
        raise ValueError(f"Reference has unpaired MIDI events: {path.name}")
    return sorted(events)


def arrays(events):
    times = np.asarray([(start, end) for start, end, _ in events]).reshape(-1, 2)
    pitches = np.asarray([pitch for _, _, pitch in events], dtype=np.float64)
    return times, pitches


def frame_presence(events, frame_count):
    times, pitches = arrays(events)
    pitches = np.rint(pitches).astype(np.int16)
    starts, ends = np.clip(np.ceil(times * 100 - 1e-8).astype(np.int64), 0, frame_count).T
    counts = np.zeros((frame_count + 1, 128), dtype=np.int16)
    np.add.at(counts, (starts, pitches), 1)
    np.add.at(counts, (ends, pitches), -1)
    return np.cumsum(counts[:-1], dtype=np.int16, axis=0) > 0


def match_counts(ref_time, ref_pitch, est_time, est_pitch):
    if np.any(ref_pitch != np.rint(ref_pitch)) or np.any(est_pitch != np.rint(est_pitch)):
        reference_hz = 440 * 2 ** ((ref_pitch - 69) / 12)
        estimated_hz = 440 * 2 ** ((est_pitch - 69) / 12)
        onset = mir_eval.transcription.match_notes(ref_time, reference_hz, est_time, estimated_hz, offset_ratio=None)
        complete = mir_eval.transcription.match_notes(ref_time, reference_hz, est_time, estimated_hz)
        return len(onset), len(complete)
    onset_hits, interval_hits = 0, 0
    # Integer MIDI pitches must agree under the standard 50-cent tolerance.
    # Each pitch is a disconnected matching graph, so full-song scores can be
    # computed without allocating a cross-product of every note in the song.
    for pitch in np.intersect1d(ref_pitch, est_pitch):
        expected = ref_time[ref_pitch == pitch]
        observed = est_time[est_pitch == pitch]
        frequency = 440 * 2 ** ((int(pitch) - 69) / 12)
        expected_hz = np.full(len(expected), frequency)
        observed_hz = np.full(len(observed), frequency)
        onset_hits += len(mir_eval.transcription.match_notes(expected, expected_hz, observed, observed_hz, offset_ratio=None))
        interval_hits += len(mir_eval.transcription.match_notes(expected, expected_hz, observed, observed_hz))
    return onset_hits, interval_hits


def score(reference, prediction, duration):
    ref_time, ref_pitch = arrays(reference)
    est_time, est_pitch = arrays(prediction)
    onset_hits, interval_hits = match_counts(ref_time, ref_pitch, est_time, est_pitch)
    count = len(reference) + len(prediction)
    frames = math.ceil(duration * 100)
    ref_frame = frame_presence(reference, frames)
    est_frame = frame_presence(prediction, frames)
    correct = np.count_nonzero(ref_frame & est_frame)
    union = np.count_nonzero(ref_frame | est_frame)
    return {"onset_f1": 2 * onset_hits / max(1, count), "onset_offset_f1": 2 * interval_hits / max(1, count),
            "onset_precision": onset_hits / max(1, len(prediction)), "onset_recall": onset_hits / max(1, len(reference)),
            "frame_pitch_accuracy": correct / max(1, union), "reference_notes":len(reference),
            "predicted_notes":len(prediction), "false_negatives":len(reference)-onset_hits,
            "false_positives":len(prediction)-onset_hits}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--profile", choices=("legacy", *DECODER_PROFILES), default="general")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    audio = sorted((args.dataset / "wav_22050_mono").glob("*.wav"))
    if len(audio) != 50:
        raise SystemExit(f"Expected complete 50-file SMD v2 set. Found {len(audio)}.")
    started = time.perf_counter()
    records = []
    for wav in audio:
        midi = args.dataset / "midi" / (wav.stem + ".mid")
        info = sf.info(wav)
        if info.samplerate != RATE or info.channels != 1 or info.frames <= 0:
            raise ValueError(f"Unexpected WAV format: {wav.name}")
        duration = info.frames / RATE
        reference = midi_events(midi, duration)
        if args.profile == "legacy":
            outputs = []
            for start, stop, offset, samples, windows in activation_blocks(wav, lambda: None):
                outputs.extend(scoped_notes(legacy_decode(windows, samples), start, stop, offset, duration, "transcription"))
        else:
            outputs = transcribe(wav, duration, profile=args.profile)
        predicted = [(event["start"], event["end"], event["pitch"]) for event in outputs]
        row = {"file":wav.stem, "duration":duration, **score(reference, predicted, duration)}
        records.append(row)
        print(f'{len(records):02d} {wav.stem} {row["onset_f1"]:.3f}', flush=True)
    rates = ("onset_f1", "onset_offset_f1", "onset_precision", "onset_recall", "frame_pitch_accuracy")
    counts = ("reference_notes", "predicted_notes", "false_negatives", "false_positives")
    result = {"dataset":"Saarland Music Data: MIDI-Audio Piano Music v2", "doi":"10.5281/zenodo.13753319",
              "files":len(records), "duration":sum(r["duration"] for r in records),
              "model":MODEL_VERSION, "sha256":MODEL_SHA256, "mir_eval":mir_eval.__version__,
              "decoder": "legacy" if args.profile == "legacy" else f"{DECODER_VERSION}:{args.profile}",
              "analysis_seconds":time.perf_counter()-started,
              "macro":{m:fmean(r[m] for r in records) for m in rates},
              "totals":{m:sum(r[m] for r in records) for m in counts}}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with args.output.with_suffix(".csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
