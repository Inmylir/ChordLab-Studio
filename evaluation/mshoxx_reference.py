"""Build conservative, score-derived labels from the 18 mshoxxDB 1.2 mixtures."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from zipfile import ZipFile

import mido
import soundfile as sf

from app.chord_symbols import lab_label
from lmms_reference import PITCH_SETS


def intervals(parts, duration):
    events = []
    for part in parts:
        clock = 0.
        for event in mido.MidiFile(file=BytesIO(part)):
            clock += event.time
            if event.type in ("note_on", "note_off"):
                change = 1 if event.type == "note_on" and event.velocity else -1
                events.append((round(clock, 6), event.note, change))
    active = Counter()
    previous = 0.
    rows = []
    for end, note, change in sorted(events) + [(duration, 0, 0)]:
        if end > duration + .05:
            raise ValueError("Score extends beyond audio")
        end = min(end, duration)
        if end > previous:
            sounding = [key for key, count in active.items() if count]
            pitches = frozenset(n % 12 for n in sounding)
            matches = PITCH_SETS.get(pitches, ())
            if len(matches) > 1:
                matches = [(root, name) for root, name in matches if root == min(sounding) % 12]
            label = lab_label(matches[0][1]) if len(matches) == 1 else "X"
            if rows and rows[-1][2] == label:
                rows[-1] = (rows[-1][0], end, label)
            else:
                rows.append((previous, end, label))
        active[note] += change
        previous = end
    if any(active.values()):
        raise ValueError("Unbalanced score events")
    return rows


def asset(folder, name, data):
    (folder / name).write_bytes(data)
    return {"path": name, "sha256": sha256(data).hexdigest()}


def prepare(archive, folder):
    folder.mkdir(parents=True, exist_ok=True)
    tracks = []
    with ZipFile(archive) as source:
        metadata = csv.DictReader(StringIO(source.read("metadata.csv").decode("utf-8")))
        for row in metadata:
            name = row["title"] + "_v" + row["version"]
            if not name.replace("_", "").replace("(", "").replace(")", "").replace("-", "").isalnum():
                raise ValueError("Invalid piece ID")
            audio = source.read(f"{name}/{name}.flac")
            duration = sf.info(BytesIO(audio)).duration
            files = sorted(p for p in source.namelist() if p.startswith(name + "/") and p.endswith(".mid"))
            parts = [source.read(path) for path in files]
            if not parts or abs(duration - float(row["duration_seconds"])) > 2:
                raise ValueError(f"Missing score or unexpected mix duration for {name}")
            rows = intervals(parts, duration)
            lab = "".join(f"{a:.6f}\t{b:.6f}\t{label}\n" for a, b, label in rows)
            tracks.append({
                "id": row["piece_id"], "title": row["title"], "genres": row["genres"],
                "duration": duration, "artist": row["artist"], "composer": row["original_composer"],
                "source": "https://zenodo.org/records/19599752",
                "audio": asset(folder, name + ".flac", audio),
                "annotation": asset(folder, name + ".lab", lab.encode()),
                "midi_files": len(parts), "midi_sha256": sha256(b"".join(parts)).hexdigest(),
            })
    if len(tracks) != 18 or sum(t["midi_files"] for t in tracks) != 105:
        raise ValueError("Expected all 18 original mixes and 105 MIDI files")
    (folder / "manifest.json").write_text(json.dumps({"tracks": tracks}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    prepare(args.archive, args.folder)
