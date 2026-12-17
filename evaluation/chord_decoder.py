"""Compare frame-level chord decoders on recordings and scored electronic arrangements."""

import argparse
from collections import defaultdict
from hashlib import file_digest
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

import mir_eval
import numpy as np
from scipy.special import softmax

from app.audio import decode
from app.btc_onnx import (
    FEATURE_STEP, FRAME_COUNT, aligned_features, canonical_labels, compose_segments, load_model, refine_bass,
    triad_evidence,
)
from app.chord_postprocess import SEVENTHS, blend, overlap_logits, refine_sevenths, temporal_path
from app.chord_symbols import FLATS, NAMES, lab_label
from app.chords import STEP, extract
from app.theory import keys, rhythm
from benchmark import aggregate, metrics, reference
from electronic_chords import electronic
from producer_chords import tracks as producer_tracks
from swd_chords import SOURCE_MD5, reference as swd_reference


CONTEXT_PROFILES = ("contextual", "short", "guarded")
VIEWS = ("multi1", "multi2", "reverse", "dense", "offset")
PROFILES = {"baseline": 0., **dict.fromkeys(VIEWS, .35), "pool_035": .35, "pool_070": .70, "pool_100": 1., "pitch_vote": 0.,
            "electronic": 0., "dominant-focus": 0., **dict.fromkeys(CONTEXT_PROFILES, 0.)}

MIREX_TRACKS = {
    "electra_glider": ("51695f1499c998122c672d0a1a1bbdd40c0aa9c063e7057d42d4a065da00fe14",
                       "eaaf7b2aa87928160cfbfe40b8f428e257ebcba348c50695e13aa89570b2cd20"),
    "puppet_master": ("a62e4b038904b6450fd6c10ef30aca9c140f30debf000b7bd66215167b2658c5",
                      "11dd64ec121abd5394c1557bada72f340f65f727bead15c8a023f1ff1e3ed313"),
}


def shifted_votes(features, labels, infer, floor, distance=2):
    """Translate two CQT views and undo their transpositions in label space."""
    canonical = [(FLATS.get(root, root), quality) for root, _, quality in (item.partition(":") for item in labels)]
    indexes = {symbol: position for position, symbol in enumerate(canonical)}
    votes = []
    for shift in (-distance, distance):
        bins = 2 * abs(shift)
        shifted = np.full_like(features, floor)
        if shift > 0:
            shifted[:, bins:] = features[:, :-bins]
        else:
            shifted[:, :-bins] = features[:, bins:]
        order = [indexes[(NAMES[(NAMES.index(root) + shift) % 12], quality)] if root in NAMES
                 else indexes[(root, quality)] for root, quality in canonical]
        votes.append(overlap_logits(shifted, infer, FRAME_COUNT)[:, order])
    return (votes[0] + votes[1]) * .5


def infer_views(audio, name, views):
    model, config = load_model(name)
    cqt = aligned_features(audio, config, tuning=True)
    labels = config["labels"]

    def infer(window):
        return model.run(["logits"], {"features": window[None, ...]})[0][0]

    primary = overlap_logits(cqt, infer, FRAME_COUNT)
    results = {}
    for view in views:
        if view == "reverse":
            results[view] = .75 * primary + .25 * overlap_logits(cqt[::-1], infer, FRAME_COUNT)[::-1]
        elif view == "dense":
            results[view] = .5 * primary + .5 * overlap_logits(cqt, infer, FRAME_COUNT, 18)
        elif view == "offset":
            padded = np.pad(cqt, ((27, 27), (0, 0)), mode="edge")
            results[view] = .75 * primary + .25 * overlap_logits(padded, infer, FRAME_COUNT)[27:-27]
        else:
            floor = (np.log(1e-6) - config["mean"]) / config["std"]
            distance = 2 if view == "pitch_vote" else int(view[-1])
            results[view] = .6 * primary + .4 * shifted_votes(cqt, labels, infer, floor, distance)
    load_model.cache_clear()
    return labels, primary, results


def analyze(audio, duration, ref, profiles):
    features = extract(audio, "standard")
    beats, local_keys = rhythm(features, duration)["beats"], keys(features, duration)[1]
    views = [name for name in profiles if name in VIEWS]
    labels, primary, multi = infer_views(audio, "btc-large", views + (["pitch_vote"] if "pitch_vote" in profiles else []))
    other, secondary, extras = infer_views(audio, "btc-cl-int8", views)
    voted = multi.pop("pitch_vote", None)
    for profile in multi:
        multi[profile] = blend(multi[profile], canonical_labels(labels), extras[profile], canonical_labels(other))
    matrix = blend(primary, canonical_labels(labels), secondary, canonical_labels(other))
    matrix = matrix[:int(np.ceil(duration / FEATURE_STEP))]
    bonus = triad_evidence(matrix, labels) if any(PROFILES[profile] for profile in profiles) else 0.
    probabilities = softmax(matrix, axis=1)
    if voted is not None:
        voted = blend(voted, canonical_labels(labels), secondary, canonical_labels(other))[:len(matrix)]

    for profile in profiles:
        started = perf_counter()
        evidence = voted if profile == "pitch_vote" else matrix + PROFILES[profile] * bonus
        if profile in multi:
            transposed = multi[profile][:len(matrix)]
            evidence = transposed + PROFILES[profile] * triad_evidence(transposed, labels)
        path = temporal_path(evidence, labels, FEATURE_STEP, beats, local_keys)
        inferred_quality = None
        if profile in {"electronic", "dominant-focus", *CONTEXT_PROFILES}:
            frames = np.minimum(np.rint(np.arange(len(path)) * FEATURE_STEP / STEP).astype(int), len(features.chroma) - 1)
            refined = refine_sevenths(matrix, labels, path, features.chroma[frames], FEATURE_STEP, beats, local_keys,
                                      dominant_focus=profile == "dominant-focus",
                                      context=profile if profile in CONTEXT_PROFILES else None)
            inferred_quality = refined != path
            path = refined
        scores = softmax(voted, axis=1) if profile == "pitch_vote" else probabilities
        if profile in multi:
            scores = softmax(transposed, axis=1)
        predicted = refine_bass(compose_segments(path, scores, labels, FEATURE_STEP, duration, profile,
                                                 inferred_quality=inferred_quality), features.bass)
        decoder_seconds = perf_counter() - started
        prediction = ([(row["start"], row["end"]) for row in predicted], [lab_label(row["chord"]) for row in predicted])
        scores = metrics(ref, prediction, duration)
        scores.update(seventh_metrics(ref, prediction, duration))
        yield profile, {"duration": duration, "decoder_seconds": decoder_seconds, "metrics": scores}


def seventh_metrics(ref, prediction, duration):
    def qualities(labels):
        return np.array([label if label in {"X", "N"} else label.split("/")[0].partition(":")[2] or "maj"
                         for label in labels])

    p_intervals, p_labels = mir_eval.util.adjust_intervals(np.asarray(prediction[0]), prediction[1], 0, duration,
                                                          start_label="N", end_label="N")
    intervals, labels, estimated = mir_eval.util.merge_labeled_intervals(*ref, p_intervals, p_labels)
    length = np.diff(intervals, axis=1).ravel()
    truth, estimate = qualities(labels), qualities(estimated)
    exact = (mir_eval.chord.root(labels, estimated) == 1) & (truth == estimate)
    seventh_ref = np.isin(truth, list(SEVENTHS))
    seventh_pred = np.isin(estimate, list(SEVENTHS)) & (truth != "X")
    triads = np.isin(truth, ("maj", "min", "dim"))
    hits = float(length[exact & seventh_ref].sum())
    result = {"seventh_precision": [hits, float(length[seventh_pred].sum())],
              "seventh_recall": [hits, float(length[seventh_ref].sum())],
              "triad_to_seventh": [float(length[triads & seventh_pred].sum()), float(length[triads].sum())],
              "triad_to_dominant": [float(length[triads & (estimate == "7")].sum()), float(length[triads].sum())],
              "reference_coverage": [float(length[truth != "X"].sum()), duration]}
    written_roots = (label.partition(":")[0] for label in labels)
    roots = np.array([FLATS.get(root, root) for root in written_roots])
    for root in NAMES:
        mask = (truth == "7") & (roots == root)
        result["dominant_" + root] = [float(length[exact & mask].sum()), float(length[mask].sum())]
    for kind in SEVENTHS:
        mask = truth == kind
        result["recall_" + kind] = [float(length[exact & mask].sum()), float(length[mask].sum())]
    return result


def guitarset(root, scratch, split):
    audio = sorted(root.glob("*_comp_mic.wav"))
    if len(audio) != 180:
        raise ValueError(f"Expected all 180 GuitarSet comping tracks, found {len(audio)}")
    for path in audio:
        if path.name.startswith("00_") != (split == "development"):
            continue
        duration = decode(path, scratch, 1800)
        annotation = root / (path.stem.removesuffix("_mic") + ".jams")
        yield path.stem, duration, reference(annotation, duration)


def guitar_solos(root, scratch):
    # These isolated lead parts omit the backing chords. Test robustness to missing notes separately.
    with ZipFile(root / "audio_mono-mic.zip") as audio, ZipFile(root / "annotation.zip") as labels:
        files = sorted(n for n in audio.namelist() if re.fullmatch(r"0[0-5]_[^/]+_solo_mic[.]wav", n))
        if len(files) != 180:
            raise ValueError("Expected all 180 GuitarSet solo recordings")
        for name in files:
            source = scratch.with_name("solo.wav")
            annotation = scratch.with_name("solo.jams")
            source.write_bytes(audio.read(name))
            annotation.write_bytes(labels.read(name.removesuffix("_mic.wav") + ".jams"))
            duration = decode(source, scratch, 1800)
            yield Path(name).stem, duration, reference(annotation, duration)


def winterreise(archive, scratch):
    with archive.open("rb") as stream:
        if file_digest(stream, "md5").hexdigest() != SOURCE_MD5:
            raise ValueError("The archive does not match the official SWD v2.1 checksum")
    with ZipFile(archive) as source:
        members = sorted(item for item in source.namelist() if re.fullmatch(
            r"01_RawData/audio_wav/Schubert_D911-\d\d_(?:HU33|SC06)\.wav", item))
        if len(members) != 48:
            raise ValueError(f"Expected both 24-song performances, found {len(members)} files")
        original = scratch.with_name("original.wav")
        for member in members:
            with source.open(member) as stream, original.open("wb") as disk:
                shutil.copyfileobj(stream, disk)
            duration = decode(original, scratch, 1800)
            name = Path(member).stem
            yield name, duration, swd_reference(source, name, duration)


def mirex(root, scratch):
    for name, hashes in MIREX_TRACKS.items():
        annotation, audio = root / f"{name}.json", root / f"{name}.mp3"
        for path, expected in zip((annotation, audio), hashes):
            with path.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError(f"Unrecognized MIREX demo revision for {path.name}")
        document = json.loads(annotation.read_text(encoding="utf-8"))
        if document["id"] != name or document["audio_offset"] != 0 or document["license"] != "CC BY-NC 4.0":
            raise ValueError(f"Unexpected MIREX demo metadata for {name}")
        duration = decode(audio, scratch, 1800)
        if abs(duration - document["duration"]) > .10:
            raise ValueError(f"Unexpected MIREX demo audio length for {name}")
        starts, ends, labels = zip(*document["reference"])
        ref = mir_eval.util.adjust_intervals(np.column_stack((starts, ends)), list(labels), 0, duration,
                                             start_label="N", end_label="N")
        yield name, duration, ref


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--split", choices=("development", "held-out", "solo", "winterreise", "mirex", "producer",
                                            "electronic-dev", "electronic-held-out"), required=True)
    defaults = tuple(profile for profile in PROFILES if profile not in {*VIEWS, "dominant-focus", *CONTEXT_PROFILES})
    parser.add_argument("--profiles", nargs="+", choices=tuple(PROFILES), default=defaults)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    logs = defaultdict(list)
    started = perf_counter()
    with TemporaryDirectory() as directory:
        wav = Path(directory) / "decoded.wav"
        if args.split == "mirex":
            tracks = mirex(args.dataset, wav)
        elif args.split == "solo":
            tracks = guitar_solos(args.dataset, wav)
        elif args.split == "winterreise":
            tracks = winterreise(args.dataset, wav)
        elif args.split.startswith("electronic-"):
            tracks = electronic(args.split, wav)
        elif args.split == "producer":
            tracks = producer_tracks(args.dataset, wav)
        else:
            tracks = guitarset(args.dataset, wav, args.split)
        for name, duration, ref in tracks:
            for profile, row in analyze(wav, duration, ref, args.profiles):
                logs[profile].append(dict(row, file=name))
            print(name, flush=True)
    output = {
        "split": args.split, "analysis_seconds": perf_counter() - started, "mir_eval": mir_eval.__version__,
        "models": {profile: {"bonus_weight": PROFILES[profile], "summary": aggregate(rows), "tracks": rows}
                   for profile, rows in logs.items()},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print({profile: row["summary"]["majmin"]["value"] for profile, row in output["models"].items()})


if __name__ == "__main__":
    main()
