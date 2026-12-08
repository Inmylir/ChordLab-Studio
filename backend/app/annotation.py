from bisect import bisect_right

from .chord_symbols import NAMES

DEGREES_MAJ = ["I", "bII", "II", "bIII", "III", "IV", "#IV", "V", "bVI", "VI", "bVII", "VII"]
DEGREES_MIN = ["I", "bII", "II", "III", "#III", "IV", "#IV", "V", "VI", "#VI", "VII", "#VII"]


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
