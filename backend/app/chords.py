"""Frame-level inference on a shared, sample-accurate audio clock."""
from dataclasses import dataclass
from itertools import groupby

import librosa
import numpy as np
from scipy.ndimage import median_filter
import soundfile as sf

from .audio import BLOCK_SAMPLES, RATE

from .chord_symbols import FLATS, NAMES, QUALITIES, lab_label, parse

SYMBOLS = [name + suffix for name in NAMES for suffix in QUALITIES] + ["N"]
HOP = 512
STEP = HOP / RATE
STRIDE = (BLOCK_SAMPLES // HOP) * HOP
PADDING = 32 * HOP
VERSION = "chordlab-chroma-1.1"


def templates():
    result = []
    for root in range(12):
        for suffix, (_, tones, _) in QUALITIES.items():
            mask = np.zeros(12, dtype=np.float32)
            mask[(root + np.array(tones)) % 12] = 1
            scores = mask.copy()
            scores[root] = 1.13
            if 7 in tones:
                scores[(root + 7) % 12] = 0.88
            result.append(scores / np.linalg.norm(scores))
    return np.array(result)


TEMPLATES = templates()
ROOTS = np.repeat(np.arange(12), len(QUALITIES))
EXTENSIONS = np.tile(np.array([len(v[1]) - 3 for v in QUALITIES.values()]), 12)
DIATONIC_BASS = TEMPLATES > 0


@dataclass
class Features:
    chroma: np.ndarray
    bass: np.ndarray
    energy: np.ndarray
    onset: np.ndarray
    accent: np.ndarray


def normalize(values, order=2):
    return values / np.maximum(1e-8, np.linalg.norm(values, ord=order, axis=-1, keepdims=True))


def extract(path, mode, checkpoint=lambda: None) -> Features:
    columns = []
    with sf.SoundFile(path) as audio:
        # A short representative slice provides a stable tuning offset across chunks.
        audio.seek(max(0, min(audio.frames // 4, audio.frames - RATE * 8)))
        sample = audio.read(RATE * 8, dtype="float32")
        tuning = float(librosa.estimate_tuning(y=sample, sr=RATE, n_fft=4096)) if np.max(np.abs(sample)) > 1e-4 else 0
        for offset in range(0, audio.frames, STRIDE):
            checkpoint()
            start = max(0, offset - PADDING)
            audio.seek(start)
            y = audio.read(min(audio.frames - start, offset + STRIDE + PADDING - start), dtype="float32")
            spectrum = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP))
            onset = np.maximum(np.diff(np.log1p(spectrum * 10), axis=1, prepend=np.log1p(spectrum[:, :1] * 10)), 0).mean(axis=0)
            accent = np.maximum(np.diff(np.log1p(spectrum[2:14] * 10), axis=1,
                                        prepend=np.log1p(spectrum[2:14, :1] * 10)), 0).mean(axis=0)
            energy = librosa.feature.rms(y=y, hop_length=HOP)[0]
            harmonic = librosa.effects.harmonic(y, margin=2.0) if mode == "high" and len(y) >= RATE else y
            if mode == "quick":
                chroma = librosa.feature.chroma_stft(y=y, sr=RATE, n_fft=4096, hop_length=HOP, tuning=tuning, norm=None).T
                bass = chroma.copy()
            else:
                pitches = np.abs(librosa.cqt(y=harmonic, sr=RATE, hop_length=HOP,
                                            fmin=librosa.midi_to_hz(24), n_bins=84, tuning=tuning)).T
                pitches = np.maximum(0, pitches - pitches.max(axis=1, keepdims=True) * 0.065)
                octaves = pitches.reshape(-1, 7, 12)
                chroma = (octaves ** 0.85 * np.array([0.12, 0.75, 1.0, 1.0, 0.80, 0.50, 0.25])[None, :, None]).sum(axis=1)
                bass = (octaves[:, :4] * np.array([1.2, 1.0, 0.45, 0.08])[None, :, None]).sum(axis=1)
            begin = (offset - start) // HOP
            end = begin + (min(audio.frames - offset, STRIDE) + HOP - 1) // HOP
            columns.append(tuple(v[begin:end] for v in (chroma, bass, energy, onset, accent)))
    chroma, bass, energy, onset, accent = map(np.concatenate, zip(*columns))
    return Features(normalize(chroma).astype(np.float32), normalize(bass, 1).astype(np.float32), energy, onset, accent)


def score(features, mode):
    chroma, bass, energy = features.chroma, features.bass, features.energy
    harmonic_match = chroma @ TEMPLATES.T
    root_match = bass[:, ROOTS] * (0.26 if mode != "quick" else 0.09)
    only_two_notes = np.sort(chroma, axis=1)[:, -3]
    joint = harmonic_match + root_match - 0.036 * EXTENSIONS
    silence = energy < max(0.0006, float(np.percentile(energy, 90)) * 0.018)
    no_chord = np.where(silence, 2.0, np.maximum(0.55, 0.99 - 3 * only_two_notes))
    joint[silence] *= 0.3
    return np.column_stack((joint, no_chord)).astype(np.float32)


def viterbi(scores):
    # Uniform transition penalty with an inexpensive best-predecessor update.
    # The frame-local onset strength is used by the caller to reduce smoothing at transitions.
    frames, _ = scores.shape
    previous = scores[0].copy()
    updates = np.empty(scores.shape, dtype=np.int16)
    for i in range(1, frames):
        best = int(previous.argmax())
        different = previous[best] - (0.32 if scores[i, -1] > 1 else 0.65)
        jumped = different > previous
        updates[i] = np.where(jumped, best, np.arange(scores.shape[1]))
        previous = scores[i] + np.maximum(previous, different)
        previous -= previous.max()
    path = np.empty(frames, dtype=np.int16)
    path[-1] = previous.argmax()
    for i in range(frames - 1, 0, -1):
        path[i - 1] = updates[i, path[i]]
    return path


def segments(ids, scores, features, duration, mode):
    result = []
    cursor = 0
    for state, group in groupby(ids):
        end = cursor + sum(1 for _ in group)
        averages = scores[cursor:end].mean(axis=0)
        choices = np.argsort(averages)[::-1]
        label = SYMBOLS[state]
        bass = features.bass[cursor:end].mean(axis=0)
        best_bass = int(bass.argmax())
        if label != "N" and mode != "quick" and end - cursor >= 8:
            if best_bass != ROOTS[state] and DIATONIC_BASS[state, best_bass] and bass[best_bass] > 0.39 and bass[ROOTS[state]] < 0.18:
                label += "/" + NAMES[best_bass]
        others = [int(i) for i in choices if i != state]
        margin = float(averages[state] - averages[others[0]])
        confidence = round(float(np.clip(0.5 + 2.5 * margin, 0, 1)), 4)
        alternatives = [{"chord": SYMBOLS[i], "score": round(float(averages[i]), 4)} for i in others[:3]]
        result.append(parse(label, max(0.0, (cursor - 0.5) * STEP), duration if end == len(ids) else (end - 0.5) * STEP,
                            confidence=confidence, confidence_type="uncalibrated_score_margin",
                            source="chroma_inference", alternatives=alternatives))
        cursor = end
    return result


def recognize(features, duration, mode, smooth=True):
    scores = score(features, mode)
    raw = segments(scores.argmax(axis=1), scores, features, duration, mode)
    if not smooth:
        return raw, raw
    scores = median_filter(scores, size=(5, 1))
    return segments(viterbi(scores), scores, features, duration, mode), raw
