from bisect import bisect_right
import math

import librosa
import numpy as np
from scipy.signal import find_peaks

from .audio import RATE
from .chords import HOP, NAMES, STEP, normalize

MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
PROFILES = np.array([np.roll(p, root) for p in (MAJOR, MINOR) for root in range(12)])
PROFILES = normalize(PROFILES - PROFILES.mean(axis=1, keepdims=True))
CAMELOT = ([8, 3, 10, 5, 12, 7, 2, 9, 4, 11, 6, 1],
           [5, 12, 7, 2, 9, 4, 11, 6, 1, 8, 3, 10])
DEGREES_MAJ = ["I", "bII", "II", "bIII", "III", "IV", "#IV", "V", "bVI", "VI", "bVII", "VII"]
DEGREES_MIN = ["I", "bII", "II", "III", "#III", "IV", "#IV", "V", "VI", "#VI", "VII", "#VII"]


def key_for(chroma):
    vector = chroma.mean(axis=0)
    scores = PROFILES @ normalize(vector - vector.mean())
    best, second = np.argsort(scores)[-2:][::-1]
    strength, gap = float(scores[best]), float(scores[best] - scores[second])
    mode, root = divmod(int(best), 12)
    if strength < 0.36 or gap < 0.035:
        return {"name": None, "root": None, "mode": None, "confidence": round(gap, 4), "camelot": None}
    name = "minor" if mode else "major"
    relative = NAMES[(root + (3 if mode else 9)) % 12] + (" major" if mode else " minor")
    return {"name": f"{NAMES[root]} {name}", "root": NAMES[root], "mode": name, "relative": relative,
            "confidence": round(gap, 4), "camelot": str(CAMELOT[mode][root]) + ("A" if mode else "B")}


def keys(features, duration):
    chroma = features.chroma
    whole = key_for(chroma)
    if duration <= 24:
        return whole, [dict(whole, start=0, end=round(duration, 6))]
    intervals = []
    for start in range(0, math.ceil(duration), 8):
        end = min(start + 8, duration)
        if end <= start:
            break
        center = (start + end) * 0.5
        window = chroma[max(0, round((center - 10) / STEP)):round((center + 10) / STEP)]
        intervals.append(dict(key_for(window), start=start, end=round(end, 6)))
    resolved = [dict(k) for k in intervals]
    for i, k in enumerate(intervals):
        neighbors = intervals[max(0, i - 1):i] + intervals[i + 1:i + 2]
        if all(k["name"] != neighbor["name"] for neighbor in neighbors):
            fallback = neighbors[0] if neighbors and all(n["name"] == neighbors[0]["name"] for n in neighbors) else whole
            resolved[i] = dict(fallback, start=k["start"], end=k["end"])
    merged = []
    for k in resolved:
        if merged and merged[-1]["name"] == k["name"]:
            merged[-1]["end"] = k["end"]
            merged[-1]["confidence"] = min(merged[-1]["confidence"], k["confidence"])
        else:
            merged.append(k)
    return whole, merged


def annotate(chords, key_segments):
    key_starts = [row["start"] for row in key_segments]
    for i, chord in enumerate(chords):
        chord["roman_numeral"] = None
        chord["theory"] = []
        root = chord["root"]
        key = key_segments[max(0, bisect_right(key_starts, (chord["start"] + chord["end"]) * 0.5) - 1)]
        if not root or not key["root"]:
            continue
        minor_key = key["mode"] == "minor"
        key_index = NAMES.index(key["root"])
        degree = (NAMES.index(root) - key_index) % 12
        numeral = (DEGREES_MIN if minor_key else DEGREES_MAJ)[degree]
        quality = chord["quality"]
        if quality.startswith(("minor", "diminished", "half_diminished")):
            numeral = numeral.lower()
        numeral += {"diminished": "°", "diminished7": "°7", "half_diminished7": "ø7", "augmented": "+",
                    "dominant7": "7", "minor7": "7", "major7": "maj7"}.get(quality, "")
        chord["roman_numeral"] = numeral
        if i + 1 < len(chords) and chords[i + 1]["root"]:
            target = (NAMES.index(chords[i + 1]["root"]) - key_index) % 12
            if (degree - target) % 12 == 7 and quality in {"major", "dominant7"}:
                if target == 0:
                    chord["theory"].append({"type": "authentic_cadence_candidate", "inferred": True})
                elif quality == "dominant7":
                    chord["theory"].append({"type": "secondary_dominant", "inferred": True})
        scale = {0, 2, 3, 5, 7, 8, 10} if minor_key else {0, 2, 4, 5, 7, 9, 11}
        borrowed = {0, 2, 4, 5, 7, 9, 11} if minor_key else {0, 2, 3, 5, 7, 8, 10}
        degrees = {(NAMES.index(n) - key_index) % 12 for n in chord["notes"]}
        if degrees - scale:
            kind = "modal_mixture" if not degrees - borrowed else "chromatic"
            chord["theory"].append({"type": kind, "inferred": True})


def tempo_curve(onset):
    # Estimate tempo on bounded windows. Building a full tempogram for 30 minutes
    # otherwise creates a frequency-by-time matrix hundreds of MB in size.
    step = round(12 / STEP)
    half_window = round(12 / STEP)
    min_lag = max(1, round(60 / (250 * STEP)))
    max_lag = round(60 / (42 * STEP))
    lags = np.arange(min_lag, max_lag + 1)
    candidates = 60 / (lags * STEP)
    centers, estimates = [], []
    for center in range(0, len(onset), step):
        window = onset[max(0, center - half_window):center + half_window]
        if len(window) < max_lag * 2:
            continue
        envelope = (window - window.mean()) * np.hanning(len(window))
        autocorrelation = librosa.autocorrelate(envelope, max_size=max_lag + 1)
        if autocorrelation[0] <= 1e-8:
            continue
        similarity = autocorrelation[lags] / autocorrelation[0]
        prior = np.exp(-0.5 * (np.log2(candidates / 112) / .75) ** 2)
        winner = int(np.argmax(similarity * prior))
        if similarity[winner] < .12:
            continue
        centers.append(center)
        estimates.append(candidates[winner])
    if not estimates:
        return None
    if len(estimates) >= 3:
        from scipy.ndimage import median_filter
        estimates = median_filter(estimates, size=3, mode="nearest")
    return np.interp(np.arange(len(onset)), centers, estimates)


def rhythm(features, duration):
    onset = features.onset
    fallback = {"bpm": None, "meter": None, "meter_confidence": None, "beats": [], "tempo_changes": [],
                "status": "uncertain"}
    if duration < 3 or np.percentile(onset, 95) < 0.012:
        return fallback
    tempo = tempo_curve(onset)
    if tempo is None:
        return fallback
    _, frames = librosa.beat.beat_track(onset_envelope=onset, sr=RATE, hop_length=HOP, bpm=tempo, trim=False)
    if len(frames) < 5:
        return fallback
    times = frames * STEP
    times = times[times < duration]
    if len(times) < 5:
        return fallback
    frames = frames[:len(times)]
    gaps = np.diff(times)
    bpm = float(60 / np.median(gaps))
    accent = np.array([np.max(features.accent[max(0, p - 3):p + 4]) for p in frames])
    best = []
    for numerator in (2, 3, 4, 5, 6, 7):
        if len(frames) < numerator * 4:
            continue
        for phase in range(numerator):
            foreground = np.arange(len(frames)) % numerator == phase
            score = (accent[foreground].mean() - accent[~foreground].mean()) / max(accent.std(), 1e-6)
            best.append((float(score - numerator * 0.07), numerator, phase))
    best.sort(reverse=True)
    strength, numerator, phase = best[0] if best else (0, None, 0)
    confidence = max(0, strength - best[1][0]) if len(best) > 1 else 0
    if strength < .45 or confidence < .09 or (np.std(gaps) / np.mean(gaps)) > .22:
        numerator, phase = None, 0
    events = [{"time": round(float(time), 6), "beat": i + 1,
               "bar": (i - phase) // numerator + 1 if numerator and i >= phase else None,
               "downbeat": bool(numerator and i >= phase and (i - phase) % numerator == 0)}
              for i, time in enumerate(times)]
    changes = []
    for i in range(0, len(gaps), 8):
        period = gaps[i:i + 8]
        if len(period) >= 4:
            local_bpm = 60 / np.median(period)
            if not changes or abs(local_bpm - changes[-1]["bpm"]) >= 4:
                changes.append({"time": round(float(times[i]), 6), "bpm": round(float(local_bpm), 3)})
    return {"bpm": round(bpm, 3), "meter": f"{numerator}/4" if numerator else None,
            "beats": events, "tempo_changes": changes, "status": "estimated" if numerator else "meter_uncertain",
            "meter_confidence": round(confidence, 4) if numerator else None}


def structure(features, duration):
    width = round(1 / STEP)
    bins = len(features.energy) // width
    edges = np.array([0], dtype=int)
    if bins > 15:
        chroma = normalize(features.chroma[:bins * width].reshape(bins, width, 12).mean(1))
        loud = np.log1p(40 * features.energy[:bins * width].reshape(bins, width).mean(1))
        novelty = np.array([0.0] * bins)
        for i in range(4, bins - 4):
            before = normalize(chroma[i-4:i].mean(0))
            after = normalize(chroma[i:i+4].mean(0))
            novelty[i] = (1 - before @ after) + 0.25 * abs(loud[i-4:i].mean() - loud[i:i+4].mean())
        peaks, _ = find_peaks(novelty, distance=8, prominence=max(.12, float(novelty.std())), height=.22)
        edges = np.concatenate((edges, peaks))
    result, signatures = [], []
    times = list(edges * width * STEP) + [duration]
    for start, end in zip(times, times[1:]):
        signature = normalize(features.chroma[round(start / STEP):max(round(start / STEP) + 1, round(end / STEP))].mean(0))
        matches = [float(signature @ s) for s in signatures]
        match = int(np.argmax(matches)) if matches and max(matches) > .94 else len(signatures)
        if match == len(signatures):
            signatures.append(signature)
        result.append({"start": round(float(start), 6), "end": round(float(end), 6),
                       "label": f"Section {chr(65 + match)}" if match < 26 else f"Section {match + 1}", "inferred": True})
    return result
