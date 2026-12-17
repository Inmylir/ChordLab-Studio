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


@pytest.mark.parametrize("size", [1, 108, 109, 153, 162, 163, 401, 475])
def test_dense_views_share_windows_without_changing_tail_or_time(size):
    features = np.arange(size, dtype=np.float32)[:, None]
    starts = []

    def infer(window):
        starts.append(window[0, 0])
        return window + np.arange(len(window), dtype=np.float32)[:, None]

    expected = (overlap_logits(features, infer) + overlap_logits(features, infer, hop=18)) * .5
    expected_windows = set(starts)
    starts.clear()
    actual = overlap_logits(features, infer, extra_hop=18)
    np.testing.assert_array_equal(actual, expected)
    assert len(starts) == len(expected_windows) and set(starts) == expected_windows


def test_triad_pooling_only_shares_same_root_and_core():
    from app.btc_onnx import triad_evidence
    labels = ["Db", "C#:maj7", "Db:7", "Db:min", "Db:dim", "F", "X", "N"]
    scores = np.zeros((3, len(labels)), dtype=np.float32)
    bonus = triad_evidence(scores, labels)
    np.testing.assert_allclose(bonus[:, :3], np.log(3))
    np.testing.assert_array_equal(bonus[:, 3:], 0)
