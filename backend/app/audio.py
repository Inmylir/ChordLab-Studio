import math
import os
import shutil
import subprocess
from hashlib import md5
from pathlib import Path
from time import monotonic

RATE = 22050
BLOCK_SAMPLES = RATE * 30
FFMPEG_SUBTYPES = {"wav", "mp3", "flac", "m4a", "mp4", "aac", "ogg", "aiff", "aif"}
ALLOWED_SUBTYPES = FFMPEG_SUBTYPES | {"ncm"}
PCM = {"wav", "aiff", "aif"}


class AudioError(ValueError):
    pass


def ffmpeg_path() -> str:
    binary = os.getenv("CHORDLAB_FFMPEG") or shutil.which("ffmpeg")
    if binary:
        return binary
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()


def signature_ok(path: Path, suffix: str) -> bool:
    with path.open("rb") as stream:
        header = stream.read(32)
    if suffix in {"m4a", "mp4"}:
        return header[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide")
    if suffix == "ncm":
        from .ncm import SIGNATURE

        return len(header) >= 14 and header.startswith(SIGNATURE)
    return {
        "wav": header[:4] in (b"RIFF", b"RF64", b"RIFX") and header[8:12] == b"WAVE",
        "flac": header[:4] == b"fLaC",
        "mp3": header[:3] == b"ID3" or len(header) >= 2 and header[0] == 255 and header[1] & 224 == 224,
        "aac": len(header) >= 2 and header[0] == 255 and header[1] & 246 == 240 or header[:4] == b"ADIF",
        "ogg": header[:4] == b"OggS",
        "aiff": header[:4] == b"FORM" and header[8:12] in (b"AIFF", b"AIFC"),
        "aif": header[:4] == b"FORM" and header[8:12] in (b"AIFF", b"AIFC"),
    }.get(suffix, False)


def run_ffmpeg(source: Path, target: Path, args: list[str], timeout: int = 180, demux: str | None = None) -> None:
    demuxers = {"wav": "wav", "aif": "aiff", "aiff": "aiff", "mp3": "mp3", "flac": "flac",
                "m4a": "mov", "mp4": "mov", "aac": "aac", "ogg": "ogg"}
    selected = ["-f", demuxers[demux]] if demux in demuxers else []
    command = [
        ffmpeg_path(), "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror", "-y",
        "-protocol_whitelist", "file", "-max_alloc", "67108864", "-threads", "1",
        *selected, "-i", str(source), "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
        "-threads", "1", "-filter_threads", "1", *args, str(target),
    ]
    try:
        result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                timeout=timeout, check=False)
        if result.returncode:
            raise AudioError("AUDIO_DECODE_FAILED")
    except subprocess.TimeoutExpired as exc:
        raise AudioError("AUDIO_DECODE_TIMEOUT") from exc


def decode(source: Path, target: Path, max_seconds: int, suffix: str | None = None) -> float:
    import soundfile as sf

    suffix = suffix or source.suffix.lower().lstrip(".")
    if suffix not in FFMPEG_SUBTYPES or not signature_ok(source, suffix):
        raise AudioError("AUDIO_FORMAT_INVALID")
    run_ffmpeg(source, target, ["-t", str(max_seconds + 1), "-ac", "1", "-ar", str(RATE),
                               "-c:a", "pcm_s16le"], demux=suffix)
    info = sf.info(target)
    if info.frames > max_seconds * RATE:
        raise AudioError("AUDIO_TOO_LONG")
    if info.frames < RATE // 4:
        raise AudioError("AUDIO_TOO_SHORT")
    return info.frames / RATE


def playback(source: Path, target: Path, duration: float, suffix: str) -> None:
    run_ffmpeg(source, target, ["-t", f"{duration:.6f}", "-ac", "2", "-ar", "44100",
                               "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart"], demux=suffix)


def recover_flac(source: Path, target: Path, max_seconds: int, checkpoint) -> None:
    """Repack the decoded stream only if it matches the original STREAMINFO."""
    import soundfile as sf

    with source.open("rb") as stream:
        header = stream.read(42)
    if (len(header) != 42 or header[:4] != b"fLaC" or header[4] & 127 or
            header[5:8] != b"\x00\x00\x22" or header[26:42] == bytes(16)):
        raise AudioError("AUDIO_DECODE_FAILED")
    fields = int.from_bytes(header[18:26], "big")
    rate, channels = fields >> 44, ((fields >> 41) & 7) + 1
    bits, frames = ((fields >> 36) & 31) + 1, fields & ((1 << 36) - 1)
    subtype = {8: "PCM_S8", 16: "PCM_16", 24: "PCM_24"}.get(bits)
    if not (rate and frames and subtype):
        raise AudioError("AUDIO_DECODE_FAILED")
    if frames > rate * max_seconds:
        raise AudioError("AUDIO_TOO_LONG")

    digest = md5(usedforsecurity=False)
    remaining = frames
    deadline = monotonic() + 180
    try:
        with sf.SoundFile(source) as original:
            if (original.format, original.samplerate, original.channels, original.subtype) != ("FLAC", rate, channels, subtype):
                raise AudioError("AUDIO_DECODE_FAILED")
            with sf.SoundFile(target, "w", samplerate=rate, channels=channels, subtype=subtype, format="FLAC") as clean:
                while remaining:
                    checkpoint()
                    if monotonic() > deadline:
                        raise AudioError("AUDIO_DECODE_TIMEOUT")
                    samples = original.read(min(65536, remaining), dtype="int32", always_2d=True)
                    if not len(samples):
                        raise AudioError("AUDIO_DECODE_FAILED")
                    # libsndfile left-aligns PCM in int32. STREAMINFO hashes the
                    # original signed, interleaved and byte-aligned samples.
                    packed = (samples >> (32 - bits)).astype("<i4", copy=False).view("uint8").reshape(-1, 4)
                    digest.update(packed[:, :bits // 8].tobytes())
                    clean.write(samples)
                    remaining -= len(samples)
    except sf.LibsndfileError as exc:
        raise AudioError("AUDIO_DECODE_FAILED") from exc
    if digest.digest() != header[26:42]:
        raise AudioError("AUDIO_DECODE_FAILED")


def prepare(source: Path, mono: Path, preview: Path | None, max_seconds: int, suffix: str, checkpoint):
    if suffix == "ncm":
        from .ncm import NcmError, unpack

        if shutil.disk_usage(mono.parent).free < source.stat().st_size:
            raise AudioError("DISK_LOW")
        try:
            source = unpack(source, mono.parent, checkpoint)
        except NcmError as error:
            raise AudioError(str(error)) from error
        suffix = source.suffix[1:]

    def render(input_path):
        duration = decode(input_path, mono, max_seconds, suffix)
        if preview is not None:
            playback(input_path, preview, duration, suffix)
        return duration

    try:
        return render(source), source
    except AudioError as error:
        if suffix != "flac" or str(error) != "AUDIO_DECODE_FAILED":
            raise
        recovered = mono.with_name("recovered.flac")
        recover_flac(source, recovered, max_seconds, checkpoint)
    return render(recovered), recovered


def peaks(path: Path, buckets: int = 12000) -> dict:
    import numpy as np
    import soundfile as sf

    frames = sf.info(path).frames
    hop = max(1, math.ceil(frames / buckets))
    result = []
    with sf.SoundFile(path) as audio:
        for block in audio.blocks(blocksize=hop * 256, dtype="float32"):
            full = (len(block) // hop) * hop
            if full:
                groups = block[:full].reshape(-1, hop)
                result.extend(np.round(np.column_stack((groups.min(1), groups.max(1))), 4).tolist())
            if full != len(block):
                result.append([round(float(block[full:].min()), 4), round(float(block[full:].max()), 4)])
    return {"peaks": result, "step": hop / RATE}
