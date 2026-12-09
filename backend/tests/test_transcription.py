import numpy as np

from app.transcription import frame_sample_positions


def test_clock_tracks_audio_samples_when_model_windows_are_trimmed():
    from basic_pitch.constants import ANNOT_N_FRAMES, AUDIO_N_SAMPLES, FFT_HOP

    positions = frame_sample_positions(20, ANNOT_N_FRAMES)
    retained = ANNOT_N_FRAMES - 30
    actual_stride = AUDIO_N_SAMPLES - 30 * FFT_HOP
    assert positions[0] == 0
    assert positions[retained - 1] == (retained - 1) * FFT_HOP
    np.testing.assert_array_equal(positions[::retained], np.arange(20) * actual_stride)
    assert np.all(np.diff(positions) > 0)
