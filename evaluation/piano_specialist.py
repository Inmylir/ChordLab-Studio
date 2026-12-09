"""Offline CPU probe of the official Kong piano model on full SMD recordings."""

import argparse
from hashlib import file_digest
from importlib.metadata import version
import json
from pathlib import Path
from statistics import fmean
from time import perf_counter

import librosa
import psutil
import soundfile as sf
import torch

from app.transcription import DECODER_VERSION, MODEL_VERSION, transcribe
from midi_decoder import subset
from smd_midi import midi_events, score


WEIGHTS_MD5 = "22b961b77c1878239fec963362097045"


def shortest_works(dataset):
    files = sorted((dataset / "wav_22050_mono").glob("*.wav"))
    if len(files) != 50:
        raise ValueError(f"Expected complete SMD v2, found {len(files)} recordings")
    pairs = sorted((sf.info(wav).duration, wav) for wav in files if subset(wav) == "held-out")
    seen = set()
    for duration, wav in pairs:
        composer = wav.stem.split("_", 1)[0]
        if composer not in seen:
            seen.add(composer)
            yield duration, wav
        if len(seen) == 3:
            break


def main():
    from piano_transcription_inference import PianoTranscription, sample_rate

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("weights", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.weights.open("rb") as stream:
        if file_digest(stream, "md5").hexdigest() != WEIGHTS_MD5:
            raise ValueError("Expected verified official Zenodo checkpoint")
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    started = perf_counter()
    model = PianoTranscription(device="cpu", checkpoint_path=str(args.weights))
    load_seconds = perf_counter() - started
    rows = []
    for duration, wav in shortest_works(args.dataset):
        truth = midi_events(args.dataset / "midi" / (wav.stem + ".mid"), duration)
        started = perf_counter()
        result = transcribe(wav, duration, profile="piano")
        basic = [(item["start"], item["end"], item["pitch"]) for item in result]
        basic_seconds = perf_counter() - started
        started = perf_counter()
        audio, _ = librosa.load(wav, sr=sample_rate, mono=True)
        events = model.transcribe(audio, midi_path=None)["est_note_events"]
        pianist = sorted((max(0., event["onset_time"]), min(duration, event["offset_time"]), event["midi_note"])
                         for event in events if min(duration, event["offset_time"]) > max(0., event["onset_time"]))
        kong_seconds = perf_counter() - started
        rows.append({"file": wav.stem, "duration": duration,
                     "basic_pitch": {"seconds": basic_seconds, **score(truth, basic, duration)},
                     "kong": {"seconds": kong_seconds, **score(truth, pianist, duration)}})
        print(wav.name, flush=True)
    info = psutil.Process().memory_info()
    result = {
        "dataset": "Saarland Music Data: MIDI-Audio Piano Music v2", "doi": "10.5281/zenodo.13753319",
        "selection": "Shortest three held-out recordings by distinct composers, ranked solely by duration",
        "model": {"basic_pitch": f"{MODEL_VERSION}:{DECODER_VERSION}:piano", "kong_weights_md5": WEIGHTS_MD5,
                  "kong_weights_source": "https://zenodo.org/records/4034264", "kong_package": version("piano-transcription-inference"),
                  "torch": str(torch.__version__)},
        "kong_load_seconds": load_seconds, "combined_process_peak_working_set_bytes": getattr(info, "peak_wset", None),
        "macro": {name: {metric: fmean(row[name][metric] for row in rows)
                          for metric in ("onset_f1", "onset_offset_f1", "frame_pitch_accuracy")}
                  for name in ("basic_pitch", "kong")},
        "tracks": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(result["macro"])


if __name__ == "__main__":
    main()
