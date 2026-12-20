import numpy as np
import pytest

from app import btc_onnx
from app.chord_postprocess import SEVENTHS, refine_sevenths


@pytest.mark.parametrize("quality", list(SEVENTHS))
def test_seventh_requires_persistent_tone_and_preserves_core(quality):
    core, intervals, extension = SEVENTHS[quality]
    labels = ["C" if core == "maj" else "C:" + core, "C:" + quality, "D:sus4", "N"]
    logits = np.full((48, len(labels)), -4., dtype=np.float32)
    baseline = np.repeat([0, 0, 2], 16)
    logits[np.arange(len(baseline)), baseline] = 2
    logits[:32, 1] = 1.2
    chroma = np.zeros((len(baseline), 12), dtype=np.float32)
    chroma[:, intervals] = .4
    chroma[4, extension] = .44
    chroma[16:, extension] = .44

    path = refine_sevenths(logits, labels, baseline, chroma, .093)
    assert (path[:14] == 0).all()
    assert (path[18:30] == 1).all()
    assert (path[32:] == 2).all()
    assert (logits[:32, 1] == np.float32(1.2)).all()


def test_electronic_prediction_marks_inference_and_preserves_raw(monkeypatch):
    labels = ["C", "C:maj7", "X", "N"]
    logits = np.tile([2., 1.2, -4., -4.], (24, 1)).astype(np.float32)
    monkeypatch.setattr(btc_onnx, "experimental_logits", lambda *args: (logits.copy(), labels))
    duration = 24 * btc_onnx.FEATURE_STEP
    chroma = np.zeros((140, 12), dtype=np.float32)
    chroma[:, [0, 4, 7, 11]] = .5
    bass = np.zeros_like(chroma)
    bass[:, 4] = 1

    optimized, raw = btc_onnx.predict(None, duration, bass=bass, variant="electronic", chroma=chroma)
    assert raw[0]["chord"] == "C" and raw[0]["inferred_fields"] == []
    assert optimized[0]["chord"] == "Cmaj7/E"
    assert optimized[0]["inferred_fields"] == ["quality", "bass"]
    assert optimized[0]["confidence_type"] == "uncalibrated_model_softmax"

    unsmoothed, _ = btc_onnx.predict(None, duration, bass=bass, variant="electronic", chroma=chroma, smooth=False)
    assert unsmoothed == raw


def test_dominant_focus_recovers_flat_seventh_and_requires_stronger_major_seventh():
    labels = ["C", "C:7", "C:maj7", "N"]
    logits = np.tile([2., 1.65, 1.65, -3.], (48, 1)).astype(np.float32)
    baseline = np.zeros(48, dtype=np.int16)
    chroma = np.zeros((48, 12), dtype=np.float32)
    chroma[:, [0, 4, 7]] = .5
    chroma[:24, 10] = .175
    chroma[24:, 11] = .255

    previous = refine_sevenths(logits, labels, baseline, chroma, .093)
    focused = refine_sevenths(logits, labels, baseline, chroma, .093, dominant_focus=True)
    assert (previous[2:22] == 0).all() and (previous[26:46] == 2).all()
    assert (focused[2:22] == 1).all() and (focused[26:46] == 0).all()


@pytest.mark.parametrize("context", ["contextual", "short", "guarded"])
@pytest.mark.parametrize("root", range(12))
def test_resolution_needs_audio_evidence_across_keys(root, context):
    from app.chord_symbols import NAMES

    name = NAMES[root]
    labels = [name, name + ":7", NAMES[(root + 5) % 12] + ":min", "N"]
    path = np.repeat([0, 2], 20)
    logits = np.full((40, 4), -5., dtype=np.float32)
    logits[np.arange(40), path] = 3
    logits[:20, 1] = -.1
    chroma = np.zeros((40, 12), dtype=np.float32)
    chroma[:20, (root + np.array([0, 4, 7])) % 12] = .4
    seventh = (root + 10) % 12
    chroma[4, seventh] = .4
    assert np.array_equal(refine_sevenths(logits, labels, path, chroma, .093, context=context), path)

    chroma[:20, seventh] = .26
    chroma[5:7, seventh] = 0
    corrected = refine_sevenths(logits, labels, path, chroma, .093, context=context)
    assert (corrected[:18] == 1).all()
    assert (corrected[20:] == 2).all()
    assert np.array_equal(refine_sevenths(logits, labels, path, chroma, .093), path)


def test_short_engine_is_opt_in_and_preserves_original(monkeypatch):
    from app.contracts import Options

    assert Options().engine == "multiview"
    variant = Options(engine="electronic-short").engine
    labels = ["G", "G:7", "C:min", "X", "N"]
    logits = np.full((40, 5), -5., dtype=np.float32)
    logits[:20, 0] = 3
    logits[:20, 1] = -.1
    logits[20:, 2] = 3
    chroma = np.zeros((250, 12), dtype=np.float32)
    chroma[:, [7, 11, 2]] = .4
    chroma[:, 5] = .26
    monkeypatch.setattr(btc_onnx, "experimental_logits", lambda *args: (logits.copy(), labels))
    duration = 40 * btc_onnx.FEATURE_STEP
    original, _ = btc_onnx.predict(None, duration, variant="electronic", chroma=chroma)
    optimized, raw = btc_onnx.predict(None, duration, variant=variant, chroma=chroma)
    assert original[0]["chord"] == raw[0]["chord"] == "G"
    assert optimized[0]["chord"] == "G7"
    assert optimized[0]["inferred_fields"]
