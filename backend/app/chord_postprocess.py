"""Bounded overlap-add and timing-aware decoding for chord classifiers."""

import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter

from .chord_symbols import FLATS, NAMES, QUALITIES

MAJOR = frozenset((0, 2, 4, 5, 7, 9, 11))
MINOR = frozenset((0, 2, 3, 5, 7, 8, 10, 11))
SEVENTHS = {
    "7": ("maj", (0, 4, 7), 10), "maj7": ("maj", (0, 4, 7), 11),
    "min7": ("min", (0, 3, 7), 10), "minmaj7": ("min", (0, 3, 7), 11),
    "hdim7": ("dim", (0, 3, 6), 10), "dim7": ("dim", (0, 3, 6), 9),
}


def overlap_logits(features, infer, frames=108, hop=54, *, extra_hop=None):
    """Average normalized overlap-add passes, evaluating each distinct window once."""
    hops = (hop,) if extra_hop is None else (hop, extra_hop)
    if not len(features) or any(not 1 <= stride <= frames for stride in hops):
        raise ValueError("Invalid feature window")
    weights = .15 + .85 * np.hanning(frames).astype(np.float32)
    windows = {}
    for view, stride in enumerate(hops):
        for start in range(0, len(features), stride):
            windows.setdefault(start, []).append(view)
            if start + frames >= len(features):
                break
    denominator = np.zeros((len(hops), len(features)), dtype=np.float32)
    sums = None
    for start, views in sorted(windows.items()):
        window = features[start:start + frames]
        length = len(window)
        padded = np.pad(window, ((0, frames - length), (0, 0)), mode="constant")
        prediction = infer(padded)
        if sums is None:
            sums = np.zeros((len(hops), len(features), prediction.shape[-1]), dtype=np.float32)
        contribution = prediction[:length] * weights[:length, None]
        for view in views:
            sums[view, start:start + length] += contribution
            denominator[view, start:start + length] += weights[:length]
    np.divide(sums, denominator[:, :, None], out=sums)
    return sums[0] if len(hops) == 1 else sums.mean(axis=0)


def lower_penalties(penalties, times, points, cost, tolerance):
    if not len(points):
        return
    beats = np.asarray(points, dtype=np.float64)
    right = np.searchsorted(beats, times)
    after = np.minimum(right, len(beats) - 1)
    before = np.maximum(0, right - 1)
    near = np.minimum(abs(times - beats[before]), abs(times - beats[after])) <= tolerance
    penalties[near] = cost


def scale_compatibility(symbol, tonic, scale):
    root, _, quality = symbol.partition(":")
    root = FLATS.get(root, root)
    if root not in NAMES:
        return False
    lookup = {spec[2]: spec[1] for spec in QUALITIES.values()}
    offsets = lookup.get(quality or "maj")
    if offsets is None:
        return False
    return all((NAMES.index(root) + interval - tonic) % 12 in scale for interval in offsets[:3])


def temporal_path(logits, labels, step, beat_events=(), key_segments=(), smoothing=.6,
                  switch_cost=1.75, key_weight=.10):
    """Uniform-cost Viterbi. Musical context can lower costs and bias emissions softly."""
    count, classes = logits.shape
    times = np.arange(count) * step
    penalties = np.full(count, switch_cost, dtype=np.float32)
    lower_penalties(penalties, times, [b["time"] for b in beat_events], switch_cost * .55, .085)
    lower_penalties(penalties, times, [b["time"] for b in beat_events if b["downbeat"]], switch_cost * .36, .085)
    emissions = gaussian_filter1d(logits, smoothing, axis=0, mode="nearest") if smoothing > 0 else logits.copy()
    for key in key_segments:
        root = FLATS.get(key["root"], key["root"])
        if root not in NAMES or key["confidence"] < .065:
            continue
        scale = MINOR if key["mode"] == "minor" else MAJOR
        compatible = [i for i, label in enumerate(labels) if scale_compatibility(label, NAMES.index(root), scale)]
        lo, hi = np.searchsorted(times, (key["start"], key["end"]))
        emissions[lo:hi, compatible] += key_weight

    back = np.empty((count, classes), dtype=np.int16)
    prev = emissions[0].copy()
    states = np.arange(classes, dtype=np.int16)
    for index in range(1, count):
        source = int(prev.argmax())
        alternate = prev[source] - penalties[index]
        switch = alternate > prev
        back[index] = np.where(switch, source, states)
        prev = emissions[index] + np.maximum(prev, alternate)
        prev -= prev.max()
    path = np.empty(count, dtype=np.int16)
    path[-1] = prev.argmax()
    for index in range(count - 1, 0, -1):
        path[index - 1] = back[index, path[index]]
    return path


def resolution_support(active, step, chroma, *, minor_only=False):
    """Pool seventh evidence inside a resolving major chord amid volume ducking."""
    resolved = np.zeros(len(active), dtype=np.float32)
    edges = np.flatnonzero(np.diff(active)) + 1
    starts = np.r_[0, edges]
    ends = np.r_[edges, len(active)]
    for start, end, next_end in zip(starts, edges, ends[1:]):
        current, target = active[start], active[end]
        if current < 0 or current % 3 or target < 0 or target % 3 == 2:
            continue
        if minor_only and target % 3 != 1:
            continue
        if (target // 3 - current // 3) % 12 == 5 and (next_end - end) * step >= .25:
            root = current // 3
            frames = chroma[start:end]
            core = frames[:, (root + np.array([0, 4, 7])) % 12].mean(axis=1)
            ratios = frames[:, (root + 10) % 12] / np.maximum(.10, core)
            width = 2 * round(.45 / step) + 1
            resolved[start:end] = median_filter(ratios, size=min(width, len(ratios)), mode="reflect")
    return resolved


def contextual_bonus(context, quality, support, segment, root, selected, resolved):
    if quality != "7":
        return 2.5 * np.clip(support - .55, 0, .60)

    # Zero out other chord families before testing for sustained seventh evidence.
    evidence = np.zeros(len(selected), dtype=np.float32)
    evidence[selected] = np.clip(support, 0., 1.)
    sustained = median_filter(evidence, size=7, mode="constant")[selected]
    if context == "contextual":
        bonus = 5.0 * np.clip(sustained - .35, 0., .60)
    else:
        # Keep the frame evidence for brief sevenths, including at chord boundaries.
        bonus = 4. * np.clip(support - .38, 0., .60)
        if context == "guarded":
            adjacent = segment[:, (root + np.array([9, 11])) % 12].max(axis=1)
            contrast = segment[:, (root + 10) % 12] - adjacent
            bonus *= np.clip(1. + 3. * contrast, .25, 1.)
        bonus += .8 * np.clip(sustained - .6, 0., .4)
    return np.maximum(bonus, 10. * np.clip(resolved[selected] - .23, 0., .45))


def refine_sevenths(logits, labels, path, chroma, step, beats=(), keys=(), *, dominant_focus=False, context=None):
    """Reconsider seventh quality within the decoded root and core triad."""
    stable_chroma = median_filter(chroma, size=(5, 1), mode="reflect")
    adjusted = logits.copy()
    families = np.full(len(labels), -1, dtype=np.int16)
    candidates = []
    triads = ("maj", "min", "dim")
    for index, label in enumerate(labels):
        root, _, quality = label.partition(":")
        root = FLATS.get(root, root)
        if root not in NAMES:
            continue
        quality = quality or "maj"
        pitch = NAMES.index(root)
        if quality in SEVENTHS:
            core, intervals, extension = SEVENTHS[quality]
            candidates.append((index, pitch, quality, intervals, extension))
        else:
            core = quality
        if core in triads:
            families[index] = 3 * pitch + triads.index(core)

    active = families[path]
    if context:
        resolved = resolution_support(active, step, stable_chroma, minor_only=context == "guarded")
    for index, root, quality, intervals, extension in candidates:
        selected = active == families[index]
        if not selected.any():
            continue
        segment = stable_chroma[selected]
        core = segment[:, (root + np.array(intervals)) % 12].mean(axis=1)
        support = segment[:, (root + extension) % 12] / np.maximum(.10, core)
        if context:
            adjusted[selected, index] += contextual_bonus(context, quality, support, segment, root, selected, resolved)
            continue
        if dominant_focus:
            threshold, weight = (.25, 6.) if quality == "7" else (.55, 2.4)
        else:
            threshold, weight = .38, 4.
        adjusted[selected, index] += weight * np.clip(support - threshold, 0, .60)
    proposed = temporal_path(adjusted, labels, step, beats, keys)
    return np.where((active >= 0) & (families[proposed] == active), proposed, path)


def blend(primary, primary_labels, secondary, secondary_labels, weight=.55):
    if primary.shape != secondary.shape or set(primary_labels) != set(secondary_labels):
        raise ValueError("Ensemble models must share a time grid and label vocabulary")
    order = {label: index for index, label in enumerate(secondary_labels)}
    if list(primary_labels) != list(secondary_labels):
        secondary = secondary[:, [order[label] for label in primary_labels]]
    primary *= np.float32(weight)
    primary += secondary * np.float32(1 - weight)
    return primary
