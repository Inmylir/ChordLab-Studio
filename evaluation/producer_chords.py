"""Load full recordings and frozen, independently prepared interval labels."""

from hashlib import file_digest
import json
from pathlib import Path

import mir_eval
import numpy as np

from app.audio import decode


def verified_file(root, entry):
    path = (root / entry["path"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Missing asset inside the manifest folder: {entry['path']}")
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
            raise ValueError(f"Asset checksum does not match the manifest: {path.name}")
    return path


def tracks(manifest, scratch):
    root = manifest.resolve().parent
    document = json.loads(manifest.read_text(encoding="utf-8"))
    seen = set()
    for row in document["tracks"]:
        name = row["id"]
        if name in seen:
            raise ValueError(f"Duplicate track ID: {name}")
        seen.add(name)
        path = verified_file(root, row["audio"])
        annotation = verified_file(root, row["annotation"])
        duration = decode(path, scratch, 1800)
        if abs(duration - row["duration"]) > .05:
            raise ValueError(f"Full recording duration mismatch: {name}")
        rows = [line.split() for line in annotation.read_text(encoding="utf-8").splitlines() if line.strip()]
        intervals = np.array([(float(start), float(end)) for start, end, _ in rows])
        labels = [label for _, _, label in rows]
        if (not len(intervals) or not np.isfinite(intervals).all() or abs(intervals[0, 0]) > .001
                or np.any(intervals[:, 1] <= intervals[:, 0])
                or np.any(np.abs(intervals[1:, 0] - intervals[:-1, 1]) > .001)
                or abs(intervals[-1, 1] - duration) > .05):
            raise ValueError(f"Annotation must explicitly cover the full recording: {name}")
        mir_eval.chord.encode_many(labels)
        intervals[-1, 1] = duration
        yield name, duration, (intervals, labels)
    if not seen:
        raise ValueError("The manifest has no recordings")
