"""Compare repeated musical passages and model weighting against the deployed multi-window engine."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import mir_eval
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.special import softmax

from app.btc_onnx import (FEATURE_STEP, canonical_labels, compose_segments, experimental_logits,
                          load_model, refine_bass, triad_evidence)
from app.chord_postprocess import blend, temporal_path
from app.chords import STEP, extract
from app.chord_symbols import lab_label
from app.theory import keys, rhythm
from benchmark import aggregate, metrics
from chord_decoder import electronic, guitarset, mirex, producer_tracks, seventh_metrics, winterreise


def recurrence_delta(matrix, chroma, bass, step, cutoff=.86):
    """Match short sequences of chroma and low notes, excluding adjacent frames."""
    n = len(matrix)
    gap = round(1.5 / step)
    delta = np.zeros_like(matrix)
    if not 0 <= cutoff < 1:
        raise ValueError("cutoff must be in [0, 1)")
    if n <= max(gap+1, 7):
        return delta
    idx = np.minimum(np.rint(np.arange(n) * step / STEP).astype(int), len(chroma)-1)
    x = np.concatenate([chroma[idx], bass[idx]], axis=1).astype(np.float32)
    x = gaussian_filter1d(x, 1, axis=0, mode='nearest')
    x = np.maximum(x - x.mean(axis=1, keepdims=True), 0)
    context = np.concatenate([x[np.clip(np.arange(n)+j, 0, n-1)] for j in (-3, 0, 3)], axis=1)
    context /= np.maximum(np.linalg.norm(context, axis=1, keepdims=True), 1.e-6)
    # Keep per-block temporary memory bounded even at the 30 minute upload limit.
    for start in range(0, n, 96):
        end = min(start + 96, n)
        sim = context[start:end] @ context.T
        for row, center in enumerate(range(start, end)):
            sim[row, max(0,center-gap):center+gap+1] = 0
        best = np.argpartition(sim, -8, axis=1)[:, -8:]
        strength = np.maximum(0, (np.take_along_axis(sim, best, axis=1)-cutoff)/(1-cutoff))
        weight = strength**2
        weight /= np.maximum(1., weight.sum(axis=1, keepdims=True))
        delta[start:end] = ((matrix[best]-matrix[start:end,None]) * weight[:,:,None]).sum(axis=1)
    return delta


def root_delta(matrix, delta, labels, mix):
    """Borrow evidence only for root choice, preserving every local within-root margin."""
    groups = {}
    for i, label in enumerate(labels):
        groups.setdefault(label.split(":")[0], []).append(i)
    adjusted = matrix.copy()
    for columns in groups.values():
        local = matrix[:, columns]
        updated = local + mix * delta[:, columns]
        adjusted[:, columns] += (updated.max(axis=1) - local.max(axis=1))[:, None]
    return adjusted


def analyze(wav, duration, ref, profiles):
    features = extract(wav, "standard")
    beats, regions = rhythm(features, duration)["beats"], keys(features, duration)[1]
    primary, labels = experimental_logits(wav, True, False, lambda: None, "btc-large", multiview=True)
    load_model.cache_clear()
    other, names = experimental_logits(wav, True, False, lambda: None, "btc-cl-int8", multiview=True)
    load_model.cache_clear()
    for ratio in sorted({int(p.split('-')[0]) for p in profiles}):
        base = blend(primary.copy(), canonical_labels(labels), other, canonical_labels(names), ratio/100)
        base = base[:int(np.ceil(duration / FEATURE_STEP))]
        deltas = {}
        for profile in profiles:
            w, mix, *threshold = map(int, profile.removesuffix('r').split('-'))
            if w != ratio:
                continue
            cutoff = threshold[0] / 100 if threshold else .86
            if mix and cutoff not in deltas:
                deltas[cutoff] = recurrence_delta(base, features.chroma, features.bass, FEATURE_STEP, cutoff)
            if profile.endswith('r') and mix:
                logits = root_delta(base, deltas[cutoff], labels, mix/100)
            else:
                logits = base + mix/100 * deltas[cutoff] if mix else base
            path = temporal_path(logits + .35*triad_evidence(logits, labels), labels, FEATURE_STEP, beats, regions)
            rows = compose_segments(path,softmax(logits,axis=1),labels,FEATURE_STEP,duration,profile)
            rows = refine_bass(rows, features.bass)
            pred = ([(r["start"],r["end"]) for r in rows], [lab_label(r["chord"]) for r in rows])
            scores = metrics(ref,pred,duration)
            scores.update(seventh_metrics(ref,pred,duration))
            yield profile, scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset",type=Path)
    parser.add_argument("split",choices=["development","held-out","electronic-dev","electronic-held-out","mirex","producer","winterreise"])
    parser.add_argument("output",type=Path)
    parser.add_argument("profiles",nargs="+",help="Primary model and recurrence weights in percent, optional similarity threshold then r for root-only, e.g. 55-25-86r")
    args=parser.parse_args()
    logs={p:[] for p in args.profiles}
    started=perf_counter()
    with TemporaryDirectory() as folder:
        wav=Path(folder)/"decoded.wav"
        if args.split.startswith("electronic-"):
            tracks=electronic(args.split,wav)
        elif args.split in ("development","held-out"):
            tracks=guitarset(args.dataset,wav,args.split)
        else:
            tracks={"mirex":mirex,"producer":producer_tracks,"winterreise":winterreise}[args.split](args.dataset,wav)
        for name,duration,ref in tracks:
            for profile,scores in analyze(wav,duration,ref,args.profiles):
                logs[profile].append(dict(file=name,duration=duration,metrics=scores))
            print(name,flush=True)
    result={"split":args.split,"mir_eval":mir_eval.__version__,"seconds":perf_counter()-started,
            "models":{k:{"summary":aggregate(v),"tracks":v} for k,v in logs.items()}}
    args.output.write_text(json.dumps(result,indent=2),encoding="utf8")


if __name__=="__main__":
    main()
