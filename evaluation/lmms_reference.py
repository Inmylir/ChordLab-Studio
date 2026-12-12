"""Translate explicit harmony voicings in a fixed-tempo producer project to LAB."""

import argparse
from collections import defaultdict
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree
import zlib

import soundfile as sf

from app.chord_symbols import NAMES, QUALITIES, lab_label


PITCH_SETS = defaultdict(list)
for pitch, name in enumerate(NAMES):
    for suffix, (_, tones, _) in QUALITIES.items():
        PITCH_SETS[frozenset((pitch + tone) % 12 for tone in tones)].append((pitch, name + suffix))


def load_project(path):
    data = path.read_bytes()
    if path.suffix == ".mmpz":
        data = zlib.decompress(data[4:])
    return ElementTree.fromstring(data)


def voices(track, semitones):
    if track.attrib.get("muted") == "1" or track.attrib.get("type") != "0":
        raise ValueError("Select an audible instrument track in the song editor")
    for pattern in track.findall("pattern"):
        if pattern.attrib.get("muted") == "1":
            continue
        onset = int(pattern.attrib["pos"])
        grouped = defaultdict(list)
        for note in pattern.findall("note"):
            length = int(note.attrib["len"])
            if length > 0 and float(note.attrib.get("vol", 100)) > 0:
                grouped[int(note.attrib["pos"])].append((int(note.attrib["key"]) + semitones, length))
        for position, notes in grouped.items():
            matches = PITCH_SETS.get(frozenset(note % 12 for note, _ in notes), ())
            if len(matches) > 1:
                # The written bass resolves, for example, C6 versus Am7 when it gives the root.
                low = min(note for note, _ in notes) % 12
                matches = [(root, name) for root, name in matches if root == low]
            if len(matches) == 1:
                begin = onset + position
                yield begin, begin + min(length for _, length in notes), lab_label(matches[0][1])


def reference(project, tracks, duration):
    song = load_project(project)
    head = song.find("head")
    seconds = 60 / (48 * float(head.attrib["bpm"]))
    selected = song.findall("song/trackcontainer/track")
    semitones = int(head.attrib.get("masterpitch", 0))
    add, remove = defaultdict(list), defaultdict(list)
    for index in tracks:
        for start, end, label in voices(selected[index], semitones):
            start, end = start * seconds, min(duration, end * seconds)
            if 0 <= start < end:
                add[start].append(label)
                remove[end].append(label)
    if not add:
        raise ValueError("The selected track has no unambiguous written voicings")
    active = defaultdict(int)
    rows = []
    for start, end in pairwise(sorted({0, duration, *add, *remove})):
        for label in remove[start]:
            active[label] -= 1
        for label in add[start]:
            active[label] += 1
        sounding = [label for label, count in active.items() if count]
        label = sounding[0] if len(sounding) == 1 else "X"
        if rows and rows[-1][2] == label:
            rows[-1] = rows[-1][0], end, label
        else:
            rows.append((start, end, label))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--tracks", nargs="+", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    duration = sf.info(args.audio).duration
    rows = reference(args.project, args.tracks, duration)
    args.output.write_text("".join(f"{start:.6f}\t{end:.6f}\t{label}\n" for start, end, label in rows), encoding="utf-8", newline="\n")
    chord_seconds = sum(end - start for start, end, label in rows if label != "X")
    dominant = sum(end - start for start, end, label in rows if label.endswith(":7"))
    print(f"Full duration {duration:.3f}s, written harmony {chord_seconds:.3f}s, dominant seventh {dominant:.3f}s")


if __name__ == "__main__":
    main()
