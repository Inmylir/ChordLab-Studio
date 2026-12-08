import re

NAMES = "C C# D D# E F F# G G# A A# B".split()
FLATS = dict(zip("Db Eb Gb Ab Bb Cb Fb E# B#".split(), "C# D# F# G# A# B E F C".split()))
QUALITIES = {
    "": ("major", (0, 4, 7), "maj"), "m": ("minor", (0, 3, 7), "min"),
    "7": ("dominant7", (0, 4, 7, 10), "7"), "maj7": ("major7", (0, 4, 7, 11), "maj7"),
    "m7": ("minor7", (0, 3, 7, 10), "min7"), "dim": ("diminished", (0, 3, 6), "dim"),
    "aug": ("augmented", (0, 4, 8), "aug"), "sus2": ("suspended2", (0, 2, 7), "sus2"),
    "sus4": ("suspended4", (0, 5, 7), "sus4"), "6": ("major6", (0, 4, 7, 9), "maj6"),
    "m6": ("minor6", (0, 3, 7, 9), "min6"), "m7b5": ("half_diminished7", (0, 3, 6, 10), "hdim7"),
    "dim7": ("diminished7", (0, 3, 6, 9), "dim7"), "9": ("dominant9", (0, 4, 7, 10, 14), "9"),
    "maj9": ("major9", (0, 4, 7, 11, 14), "maj9"), "m9": ("minor9", (0, 3, 7, 10, 14), "min9"),
    "add9": ("added9", (0, 4, 7, 14), "maj(9)"),
    "mMaj7": ("minor_major7", (0, 3, 7, 11), "minmaj7"),
}
DEGREES = "1 b2 2 b3 3 4 b5 5 b6 6 b7 7".split()


def parse(label: str, start: float, end: float, **metadata) -> dict:
    result = {"start": round(start, 6), "end": round(end, 6), "chord": label, "root": None,
              "quality": None, "bass": None, "confidence": None, "confidence_type": "unavailable",
              "roman_numeral": None, "notes": [], "alternatives": [], "source": "manual"}
    if label != "N":
        match = re.fullmatch(r"([A-G][#b]?)([^/]*)(?:/([A-G][#b]?))?", label)
        if not match or match[2] not in QUALITIES:
            raise ValueError("CHORD_INVALID")
        root, suffix, bass = match.groups()
        root = FLATS.get(root, root)
        bass = FLATS.get(bass, bass) if bass else root
        quality, tones, _ = QUALITIES[suffix]
        result.update(chord=root + suffix + ("/" + bass if bass != root else ""), root=root,
                      bass=bass, quality=quality, notes=[NAMES[(NAMES.index(root) + tone) % 12] for tone in tones])
    result.update(metadata)
    return result


def lab_label(label: str) -> str:
    chord = parse(label, 0, 0)
    if not chord["root"]:
        return "N"
    stem = label.partition("/")[0]
    suffix = re.sub(r"^[A-G][#b]?", "", stem)
    root, bass = chord["root"], chord["bass"]
    inversion = (NAMES.index(bass) - NAMES.index(root)) % 12
    return root + ":" + QUALITIES[suffix][2] + ("/" + DEGREES[inversion] if inversion else "")
