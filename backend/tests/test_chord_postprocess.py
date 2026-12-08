import numpy as np
import pytest

from app.chord_postprocess import blend, overlap_logits, temporal_path


@pytest.mark.parametrize("size", [8, 108, 109, 475])
def test_overlap_add_recovers_frame_identity(size):
    features = np.arange(size * 2, dtype=np.float32).reshape(size, 2)
    actual = overlap_logits(features, lambda window: window)
    np.testing.assert_allclose(actual, features, rtol=1e-6)
    assert actual.dtype == np.float32


def test_decoder_preserves_strong_one_frame_away_from_weak_glitch():
    raw = np.array([[4, 0], [4, 0], [2, 2.3], [4, 0], [0, 9], [4, 0]], dtype=np.float32)
    path = temporal_path(raw, ["C", "G"], .1, smoothing=0, switch_cost=1.1, key_weight=0)
    assert path.tolist() == [0, 0, 0, 0, 1, 0]


def test_beat_bias_breaks_tie_without_snapping_timestamps():
    raw = np.array([[5, 0], [5, 0], [0, 0], [0, 5], [0, 5]], dtype=np.float32)
    path = temporal_path(raw, ["C", "G"], .1, beat_events=[{"time": .2, "downbeat": True}],
                         smoothing=0, switch_cost=2, key_weight=0)
    assert path.tolist() == [0, 0, 1, 1, 1]


def test_vocabulary_alignment_is_checked_before_blending():
    primary = np.array([[1, 3, 0]], dtype=np.float32)
    other = np.array([[9, 0, 3]], dtype=np.float32)
    mixture = blend(primary, ["N", "C", "F"], other, ["C", "F", "N"])
    np.testing.assert_allclose(mixture, [[1.9, 5.7, 0]], atol=1e-6)
    with pytest.raises(ValueError):
        blend(primary, ["N", "C", "F"], other, ["C", "D", "N"])


def test_fusion_aligns_enharmonic_spellings_and_retains_unknown():
    from app.btc_onnx import canonical_labels

    assert canonical_labels(["C#:min", "F#", "N", "X"]) == ["C#m", "F#", "N", "X"]
    assert canonical_labels(["Db:min", "Gb", "N", "X"]) == ["C#m", "F#", "N", "X"]
