import numpy as np
import pytest
import soundfile as sf

from app.audio import AudioError, RATE, prepare, recover_flac


@pytest.mark.parametrize("subtype", ["PCM_S8", "PCM_16", "PCM_24"])
def test_flac_with_invalid_trailer_preserves_complete_pcm(tmp_path, subtype):
    source = tmp_path / "source.flac"
    samples = np.random.default_rng(2).integers(-2**30, 2**30, (23055, 2), dtype=np.int32)
    sf.write(source, samples, RATE, subtype=subtype)
    expected, _ = sf.read(source, dtype="int32")
    with source.open("ab") as stream:
        stream.write(bytes(32768) + b"not a FLAC frame")

    checked = tmp_path / "checked.flac"
    recover_flac(source, checked, 30, lambda: None)
    decoded, rate = sf.read(checked, dtype="int32")
    assert rate == RATE
    np.testing.assert_array_equal(decoded, expected)
    mono, preview = tmp_path / "mono.wav", tmp_path / "preview.m4a"
    duration, _ = prepare(source, mono, preview, 30, "flac", lambda: None)
    assert duration == len(samples) / RATE
    assert preview.stat().st_size > 0


def test_flac_recovery_rejects_checksum_mismatch(tmp_path):
    source = tmp_path / "source.flac"
    sf.write(source, np.zeros(RATE, dtype=np.int16), RATE)
    encoded = bytearray(source.read_bytes())
    encoded[26] ^= 1
    source.write_bytes(encoded)

    with pytest.raises(AudioError, match="AUDIO_DECODE_FAILED"):
        recover_flac(source, tmp_path / "excluded.flac", 30, lambda: None)
