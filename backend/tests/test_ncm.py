from hashlib import sha256
from struct import pack

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
import pytest

from app.audio import AudioError, prepare
from app.db import ROOT
from app.ncm import NcmError, unpack
from app.worker import claim, process_job
from test_pipeline import API, client, samples, upload


def container(payload: bytes, *, reserved_cover: bool) -> bytes:
    key = sha256(b"ChordLab NCM fixture").digest()
    pad = padding.PKCS7(128).padder()
    encrypt = Cipher(algorithms.AES(b"hzHRAmso5kInbaxW"), modes.ECB()).encryptor()
    wrapped = encrypt.update(pad.update(b"neteasecloudmusic" + key) + pad.finalize()) + encrypt.finalize()
    permutation = bytearray(range(256))
    second = 0
    for first in range(256):
        second = (second + permutation[first] + key[first % len(key)]) % 256
        permutation[first], permutation[second] = permutation[second], permutation[first]
    encrypted_audio = bytearray(payload)
    for position in range(len(encrypted_audio)):
        first = (position + 1) % 256
        second = (first + permutation[first]) % 256
        encrypted_audio[position] ^= permutation[(permutation[first] + permutation[second]) % 256]
    image = b"test cover"
    frame = image.ljust(161, b"\x00") if reserved_cover else image
    tags = b"unused tags"
    return (b"CTENFDAM\x01\x70" + pack("<I", len(wrapped)) + bytes(b ^ 100 for b in wrapped)
            + pack("<I", len(tags)) + tags + bytes(5)
            + pack("<II", len(frame) if reserved_cover else 0, len(image)) + frame + encrypted_audio)


@pytest.mark.parametrize("suffix,reserved_cover", [("flac", True), ("mp3", False)])
def test_uploaded_ncm_prepares_audio(client, samples, suffix, reserved_cover, tmp_path):
    original = (samples / f"test.{suffix}").read_bytes()
    recording = tmp_path / f"{suffix}.ncm"
    recording.write_bytes(container(original, reserved_cover=reserved_cover))
    staged = upload(client, recording)
    stored = ROOT / "audio" / staged["audio_id"]
    duration, extracted = prepare(stored, tmp_path / "mono.wav", tmp_path / "play.m4a", 30, "ncm", lambda: None)
    assert 15.9 <= duration <= 16.1
    assert extracted.suffix == f".{suffix}" and extracted.read_bytes() == original
    assert (tmp_path / "play.m4a").is_file()
    assert stored.read_bytes() == recording.read_bytes()
    assert client.get(f"{API}/uploads/{staged['id']}").status_code == 200


def test_ncm_partial_block_preserves_exact_audio(tmp_path):
    original = b"fLaC" + b"\xaa\xff\x10" * 350_001
    recording = tmp_path / "large.ncm"
    recording.write_bytes(container(original, reserved_cover=True))
    assert unpack(recording, tmp_path, lambda: None).read_bytes() == original


def test_ncm_accepts_mp3_with_no_id3_tag(tmp_path):
    original = b"\xff\xfb\x90\x00" + bytes(1000)
    recording = tmp_path / "untagged.ncm"
    recording.write_bytes(container(original, reserved_cover=False))
    extracted = unpack(recording, tmp_path, lambda: None)
    assert extracted.suffix == ".mp3" and extracted.read_bytes() == original


@pytest.mark.parametrize("data,code", [
    (b"CTENFDAM\x01\x70" + pack("<I", 0xffffffff), "NCM_INVALID"),
    (b"CTENFDAM\x01\x70" + pack("<I", 32) + bytes(32), "NCM_INVALID"),
    (container(b"fLaC", reserved_cover=False)[:-4], "NCM_INVALID"),
    (container(b"XXXX", reserved_cover=True), "NCM_AUDIO_UNSUPPORTED"),
])
def test_invalid_ncm_is_rejected_before_ffmpeg(data, code, tmp_path):
    recording = tmp_path / "invalid.ncm"
    recording.write_bytes(data)
    with pytest.raises(AudioError, match=code) as failure:
        prepare(recording, tmp_path / "mono.wav", None, 30, "ncm", lambda: None)
    assert isinstance(failure.value.__cause__, NcmError)
    assert list(tmp_path.iterdir()) == [recording]


def test_invalid_ncm_job_reports_failure_and_cleans_up(client, tmp_path):
    recording = tmp_path / "truncated.ncm"
    recording.write_bytes(b"CTENFDAM\x01\x70" + pack("<I", 32) + bytes(3))
    staged = upload(client, recording)
    queued = client.post(API + "/analysis", json={"upload_id": staged["id"], "mode": "quick"})
    assert queued.status_code == 202
    job_id, token = claim()
    assert job_id == queued.json()["id"]
    process_job(job_id, token)
    status = client.get(f"{API}/analysis/{job_id}/status").json()
    assert status["state"] == "failed" and status["error"] == "NCM_INVALID"
    assert not list((ROOT / "inference").glob(f"{job_id}-*"))
    assert not (ROOT / "playback" / f"{staged['audio_id']}.m4a").exists()
