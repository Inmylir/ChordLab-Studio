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
    pitches = np.asarray([pitch for _, _, pitch in events], dtype=np.int16)
    return times, pitches


def frame_presence(events, frame_count):
    times, pitches = arrays(events)
    starts, ends = np.clip(np.ceil(times * 100 - 1e-8).astype(np.int64), 0, frame_count).T
    counts = np.zeros((frame_count + 1, 128), dtype=np.int16)
    np.add.at(counts, (starts, pitches), 1)
    np.add.at(counts, (ends, pitches), -1)
    return np.cumsum(counts[:-1], dtype=np.int16, axis=0) > 0


def score(reference, prediction, duration):
    ref_time, ref_pitch = arrays(reference)
    est_time, est_pitch = arrays(prediction)
    r_hz = 440 * (2 ** ((ref_pitch - 69) / 12))
    p_hz = 440 * (2 ** ((est_pitch - 69) / 12))
    onset = mir_eval.transcription.precision_recall_f1_overlap(ref_time, r_hz, est_time, p_hz, offset_ratio=None)
    both = mir_eval.transcription.precision_recall_f1_overlap(ref_time, r_hz, est_time, p_hz)
    frames = math.ceil(duration * 100)
    ref_frame = frame_presence(reference, frames)
    est_frame = frame_presence(prediction, frames)
    correct = np.count_nonzero(ref_frame & est_frame)
    union = np.count_nonzero(ref_frame | est_frame)
    true_positives = round(onset[1] * len(reference))
    return {"onset_f1":onset[2], "onset_offset_f1":both[2], "onset_precision":onset[0], "onset_recall":onset[1],
            "frame_pitch_accuracy": correct / max(1, union), "reference_notes":len(reference),
            "predicted_notes":len(prediction), "false_negatives":len(reference)-true_positives,
            "false_positives":len(prediction)-true_positives}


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
