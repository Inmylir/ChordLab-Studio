import hashlib
from functools import lru_cache
from importlib.resources import files
import os

from .audio import BLOCK_SAMPLES, RATE

MODEL_VERSION = "basic-pitch-0.4.0-icassp2022-onnx"
MODEL_SHA256 = "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec"
OVERLAP_FRAMES = 30
# Onset threshold, frame threshold, minimum note frames, gap tolerance in frames.
DECODER_PROFILES = {"general": (.50, .30, 10, 11), "piano": (.60, .45, 5, 7)}
DECODER_VERSION = "sample-clock-v1"


@lru_cache(maxsize=1)
def session():
    import onnxruntime as ort
    path = files("basic_pitch").joinpath("saved_models/icassp_2022/nmp.onnx")
    model = path.read_bytes()
    if hashlib.sha256(model).hexdigest() != MODEL_SHA256:
        raise RuntimeError("MIDI_MODEL_CHECKSUM_INVALID")
    options = ort.SessionOptions()
    options.intra_op_num_threads = max(1, int(os.getenv("CHORDLAB_MODEL_THREADS", "1")))
    options.inter_op_num_threads = 1
    return ort.InferenceSession(model, sess_options=options, providers=["CPUExecutionProvider"])


def activation_blocks(path, checkpoint):
    import numpy as np
    import soundfile as sf
    from basic_pitch.constants import AUDIO_N_SAMPLES, FFT_HOP
    from basic_pitch.inference import window_audio_file

    engine = session()
    outputs = [output.name for output in engine.get_outputs()]
    indexes = {"note": outputs.index("StatefulPartitionedCall:1"),
               "onset": outputs.index("StatefulPartitionedCall:2"),
               "contour": outputs.index("StatefulPartitionedCall:0")}
    input_name = engine.get_inputs()[0].name
    overlap = OVERLAP_FRAMES * FFT_HOP
    context = 2 * RATE
    with sf.SoundFile(path) as audio:
        for beginning in range(0, audio.frames, BLOCK_SAMPLES):
            checkpoint()
            offset = max(0, beginning - context)
            stop = min(beginning + BLOCK_SAMPLES, audio.frames)
            audio.seek(offset)
            samples = audio.read(min(audio.frames, stop + context) - offset, dtype="float32")
            padded = np.pad(samples, (overlap // 2, 0))
            predictions = {"note": [], "onset": [], "contour": []}
            for window, _ in window_audio_file(padded, AUDIO_N_SAMPLES - overlap):
                predicted = engine.run(None, {input_name: window[None, :, :]})
                for key, index in indexes.items():
                    predictions[key].append(predicted[index])
            yield beginning, stop, offset, len(samples), {key: np.concatenate(items) for key, items in predictions.items()}


def frame_sample_positions(window_count, output_frames):
    import numpy as np
    from basic_pitch.constants import AUDIO_N_SAMPLES, FFT_HOP

    # The input has half an overlap of leading padding, canceled by trimming
    # half an overlap from the model output. Each window starts on its audio stride.
    stride = AUDIO_N_SAMPLES - OVERLAP_FRAMES * FFT_HOP
    retained = output_frames - OVERLAP_FRAMES
    return (np.arange(window_count)[:, None] * stride + np.arange(retained) * FFT_HOP).ravel()


def decode_activations(windows, samples, thresholds, include_bends=True):
    import numpy as np
    from basic_pitch.note_creation import get_pitch_bends, output_to_notes_polyphonic

    trim = OVERLAP_FRAMES // 2
    count, width, _ = windows["note"].shape
    positions = frame_sample_positions(count, width)
    valid = int(np.searchsorted(positions, samples))
    if valid < 2:
        return []

    def retained(key):
        values = windows[key]
        return values[:, trim:-trim].reshape(len(positions), values.shape[-1])[:valid]

    note_frames = retained("note")
    if not np.any(note_frames):
        return []
    # Upstream normalizes the inferred onsets by their peak. Flat activations
    # have no new onsets to infer and would cause a division by zero.
    infer_onsets = np.any((note_frames[2:] > note_frames[1:-1]) & (note_frames[2:] > note_frames[:-2]))
    onset, frame, length, gap = thresholds
    notes = output_to_notes_polyphonic(note_frames, retained("onset"), onset, frame,
                                       length, infer_onsets, None, None, energy_tol=gap)
    if include_bends:
        decoded = get_pitch_bends(retained("contour"), notes)
    else:
        decoded = [(start, end, pitch, amplitude, None) for start, end, pitch, amplitude in notes]
    seconds = np.r_[positions[:valid], samples] / RATE
    return [(seconds[start], seconds[end], pitch, amplitude, bends) for start, end, pitch, amplitude, bends in decoded]


def scoped_notes(decoded, beginning, stop, offset, duration, track):
    for start, end, pitch, activation, bends in decoded:
        start = max(0, start + offset / RATE)
        end = min(duration, end + offset / RATE)
        if not beginning / RATE <= start < stop / RATE or end <= start:
            continue
        yield {"start": round(start, 6), "end": round(end, 6), "pitch": int(pitch),
               "velocity": max(1, min(127, round(float(activation) * 127))),
               "confidence": round(float(activation), 5), "confidence_type": "mean_frame_activation",
               "pitch_bends": [int(bend) for bend in bends] if bends is not None else [], "track": track}


def transcribe(path, duration, checkpoint=lambda: None, track="transcription", *, profile="general"):
    thresholds = DECODER_PROFILES[profile]
    notes = []
    for start, stop, offset, samples, windows in activation_blocks(path, checkpoint):
        notes.extend(scoped_notes(decode_activations(windows, samples, thresholds), start, stop, offset, duration, track))
    return sorted(notes, key=lambda row: (row["start"], row["pitch"]))


def projection(notes, kind):
    """Take a monophonic projection of the estimated events, preserving event times."""
    if kind == "bass":
        eligible = [n for n in notes if n["pitch"] <= 57]
        order = lambda n: (n["pitch"], -n["velocity"])
    else:
        eligible = [n for n in notes if n["pitch"] >= 48]
        order = lambda n: (-n["velocity"] - (n["pitch"] - 60) * .6, -n["pitch"])
    picked = []
    for note in sorted(eligible, key=lambda n: (round(n["start"] / .045), *order(n))):
        if not picked or note["start"] >= picked[-1]["end"] - .045 and note["start"] > picked[-1]["start"]:
            if picked and note["start"] < picked[-1]["end"]:
                picked[-1]["end"] = note["start"]
            picked.append(dict(note, track=kind))
    return picked

def refine_inversions(chords, bass):
    """Add a bass hypothesis when transcribed chord tones dominate the segment."""
    from bisect import bisect_left
    from .chord_symbols import NAMES

    ends = [note["end"] for note in bass]
    result = []
    for chord in chords:
        row = dict(chord)
        result.append(row)
        length = row["end"] - row["start"]
        if not row["root"] or length < .28:
            continue
        duration = [0.] * 12
        index = bisect_left(ends, row["start"])
        while index < len(bass) and bass[index]["start"] < row["end"]:
            note = bass[index]
            if (note.get("confidence") or 0) >= .52:
                coverage = max(0., min(row["end"], note["end"]) - max(row["start"], note["start"]))
                duration[note["pitch"] % 12] += coverage
            index += 1
        pitch = max(range(12), key=duration.__getitem__)
        inferred = NAMES[pitch]
        if duration[pitch] >= length * .55 and inferred in row["notes"]:
            row["bass"] = inferred
            row["chord"] = row["chord"].split("/")[0] + ("/" + inferred if inferred != row["root"] else "")
            row["inferred_fields"] = ["bass"] if inferred != row["root"] else []
            row["bass_source"] = "basic_pitch_coverage"
    return result
