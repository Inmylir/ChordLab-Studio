import numpy as np

from recurrence import STEP, recurrence_delta, root_delta


def test_exclude_neighbors_and_silence():
    n = round(1.5 / STEP) + 1
    short = np.eye(n, dtype=np.float32)
    features = np.ones((n, 12), dtype=np.float32)
    features[:, 0] = 3
    assert not recurrence_delta(short, features, features, STEP).any()
    assert not recurrence_delta(np.eye(100), features * 0, features * 0, STEP).any()


def test_only_distant_frames_and_bounded_weights():
    # One-hot logits identify exactly which frames contributed.
    n = 135
    notes = np.zeros((n, 12))
    notes[:, 2] = 1
    matrix = np.eye(n)
    delta = recurrence_delta(matrix, notes, notes, STEP)
    i, j = np.where(delta > 0)
    assert len(i) and (np.abs(i-j) > round(1.5 / STEP)).all()
    assert (matrix + delta).min() > -1e-5
    np.testing.assert_allclose((matrix + delta).sum(axis=1), 1, atol=1e-5)


def test_local_quality_order_preserved():
    base = np.array([[3., 1., 4., 0.], [1., 3., 0., 0.]])
    update = np.array([[-3., 9., 0., 0.], [8., -3., 0., 0.]])
    result = root_delta(base, update, ['G:maj', 'G:7', 'A:min', 'N'], .25)
    np.testing.assert_allclose(result[:, 0]-result[:, 1], [2., -2.])
    np.testing.assert_allclose(result[:, 2:], base[:, 2:])
    assert result[0, 0] != base[0, 0]
