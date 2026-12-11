"""Render deterministic electronic arrangements with sample-aligned chord references."""

import numpy as np
import soundfile as sf

from app.audio import RATE
from app.chord_symbols import NAMES, QUALITIES, lab_label


DEVELOPMENT_PROGRESSIONS = (
    ((0, "maj7"), (9, "m7"), (5, ""), (7, "7"), (4, "m"), (5, "maj7"), (2, "m7"), (7, "")),
    ((9, "m"), (5, "maj7"), (0, ""), (7, "7"), (2, "m7"), (11, "m7b5"), (4, "7"), (9, "m7")),
    ((0, ""), (0, "maj7"), (9, "m"), (9, "m7"), (5, "maj7"), (5, ""), (7, "7"), (7, "")),
    ((2, "m7"), (7, "7"), (0, "maj7"), (8, ""), (11, "dim7"), (0, "m"), (5, "m7"), (7, "")),
    ((0, "sus4"), (0, ""), (10, "maj7"), (3, ""), (5, "m7"), (8, "maj7"), (7, "7"), (0, "m")),
    ((0, "m7"), (8, ""), (3, "maj7"), (10, ""), (5, "m7"), (1, "maj7"), (7, "sus4"), (7, "7")),
)
HELD_OUT_PROGRESSIONS = (
    ((5, "maj7"), (7, "7"), (4, "m7"), (9, "m"), (2, "m7"), (7, ""), (0, "maj7"), (0, "")),
    ((9, "m7"), (2, "m"), (7, "7"), (0, "maj7"), (6, "m7b5"), (11, "7"), (4, "m"), (4, "m7")),
    ((0, "m"), (0, "m7"), (8, "maj7"), (8, ""), (5, "m7"), (5, "m"), (7, ""), (7, "7")),
    ((0, "maj7"), (9, "m7"), (1, "dim7"), (2, "m"), (5, "maj7"), (6, "dim7"), (7, "7"), (0, "")),
    ((0, "sus2"), (5, "maj7"), (9, "m"), (7, "sus4"), (7, "7"), (4, "m7"), (5, ""), (0, "maj7")),
    ((2, "m7"), (3, "maj7"), (0, "m"), (7, "m7"), (8, ""), (5, "m7"), (7, "7"), (0, "m")),
)

# Separate production techniques in tuning and evaluation as well as separate keys and mixes.
DEVELOPMENT = ((1, .44, .16, .10, .06), (1, 0, .40, 0, .18), (1, .22, .07, .025))
HELD_OUT = ((1, .60, .34, .12, .08, .07, .06), (1, .08, .54, .09, .31), (1, .11, .29, .23))


def oscillator(t, pitch, partials, phase, cents=0):
    angle = 2 * np.pi * 440 * 2 ** ((pitch - 69 + cents / 100) / 12) * t + phase
    return sum(level * np.sin(harmonic * angle) for harmonic, level in enumerate(partials, 1)) / sum(partials)


def render(path, progression, patch, bpm, root_offset, rng, *, variation):
    beat_samples = round(RATE * 60 / bpm)
    bar = 4 * beat_samples
    output = np.zeros(bar * len(progression), dtype=np.float32)
    t = np.arange(bar) / RATE
    beat_phase = (np.arange(bar) % beat_samples) / beat_samples
    duck = 1 - (.35 + .15 * variation) * np.exp(-beat_phase * 9)
    attack = np.minimum(t * 36, 1) * np.minimum((t[-1] - t) * 25, 1)
    kicker_time = np.arange(round(.23 * RATE)) / RATE
    kick = np.sin(2 * np.pi * (49 * kicker_time + 3 * (1 - np.exp(-32 * kicker_time)))) * np.exp(-19 * kicker_time)
    hat_t = np.arange(round(.065 * RATE)) / RATE
    labels = []
    for index, (degree, quality) in enumerate(progression):
        root = (degree + root_offset) % 12
        tones = QUALITIES[quality][1]
        voices = np.asarray(tones) + 48 + root + 12 * (variation == 2)
        bass = oscillator(t, 36 + (root + 4) % 12 - 4, (1, .18, .06), rng.uniform(0, 6))
        mix = .23 * bass * (0.55 + .45 * np.exp(-3 * beat_phase))
        for voice, pitch in enumerate(voices):
            # Upper extensions compete with the louder kick, bass and chord tones.
            velocity = .16 * rng.uniform(.8, 1.2) * (rng.uniform(.48, .79) if voice >= 3 else 1)
            phase = rng.uniform(0, 2 * np.pi)
            pad = oscillator(t, pitch, patch, phase, cents=-5 - 2 * variation)
            pad += .65 * oscillator(t, pitch, patch, -phase, cents=7 + variation)
            if variation == 1:
                pad *= .23 + .77 * np.exp(-4 * ((2 * beat_phase + .09 * voice) % 1))
            mix += velocity * pad
        mix *= attack * duck
        # A brief upper-neighbour note controls false positives on labelled triads.
        if len(tones) == 3:
            start = beat_samples + beat_samples // 2
            clip = np.arange(beat_samples // 4) / RATE
            passing = oscillator(clip, 70 + root, (1, .3), 0) * np.sin(np.pi * clip / clip[-1]) ** 2
            mix[start:start + len(clip)] += passing * .075
        for pulse in range(4):
            start = pulse * beat_samples
            mix[start:start + len(kick)] += kick * (.20 + .08 * variation)
            offbeat = start + beat_samples // 2
            noise = rng.standard_normal(len(hat_t))
            mix[offbeat:offbeat + len(hat_t)] += np.diff(noise, prepend=0) * np.exp(-84 * hat_t) * .045
        output[index * bar:(index + 1) * bar] = np.tanh(mix * (1 + .25 * variation))
        labels.append(lab_label(NAMES[root] + quality))
    sf.write(path, output, RATE, subtype="PCM_16")
    edges = np.arange(len(progression) + 1) * bar / RATE
    return len(output) / RATE, (np.column_stack((edges[:-1], edges[1:])), labels)


def electronic(split, scratch):
    development = split == "electronic-dev"
    patches = DEVELOPMENT if development else HELD_OUT
    progressions = DEVELOPMENT_PROGRESSIONS if development else HELD_OUT_PROGRESSIONS
    count = 12 if development else 24
    for index in range(count):
        rng = np.random.default_rng((6700 if development else 14800) + index)
        variation = index % len(patches)
        progression = progressions[(index + (0 if development else index // 6 + 1)) % len(progressions)]
        duration, labels = render(scratch, progression, patches[variation], int(rng.integers(94, 151)),
                                  int(rng.integers(0, 12)), rng, variation=variation)
        yield f"{split}-{index + 1:02d}", duration, labels
