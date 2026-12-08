import numpy as np

from app.chords import STEP
from app.theory import tempo_curve


def test_bounded_tempo_tracking_preserves_a_long_recording_tempo_change():
    duration = 1800
    onset = np.zeros(round(duration / STEP), dtype=np.float32)
    for start, end, speed in ((0, 900, 96), (900, 1800, 130)):
        pulses = np.arange(start, end - .2, 60 / speed)
        onset[np.round(pulses / STEP).astype(int)] = 1
    curve = tempo_curve(onset)
    assert curve.shape == onset.shape
    assert abs(np.median(curve[:round(800 / STEP)]) - 96) < 5
    assert abs(np.median(curve[round(1000 / STEP):]) - 130) < 6
