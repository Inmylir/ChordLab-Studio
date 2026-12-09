"""Optional CPU Demucs runs in a short-lived child before MIDI inference."""
from contextlib import ExitStack
from hashlib import file_digest
from importlib.util import find_spec
import os
import shutil
from pathlib import Path
import subprocess
import sys

from .audio import AudioError, run_ffmpeg

MODEL_SHA256 = "8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4"
MODEL_ID = "demucs-4.0.1-htdemucs-955717e8"
STEMS = ("drums", "bass", "other", "vocals")
PITCHED_STEMS = ("bass", "other", "vocals")
MAX_SECONDS = 600


def checkpoint_path():
    value = os.getenv("CHORDLAB_DEMUCS_CHECKPOINT")
    return Path(value) if value else None


def available():
    path = checkpoint_path()
    return path is not None and path.is_file() and find_spec("demucs") is not None


def model_from_disk(path):
    from fractions import Fraction
    import numpy as np
    import torch
    from demucs.htdemucs import HTDemucs
    from demucs.states import load_model

    with path.open("rb") as file:
        if file_digest(file, "sha256").hexdigest() != MODEL_SHA256:
            raise AudioError("SEPARATION_CHECKSUM_INVALID")
    # The pinned package stores its architecture and a handful of NumPy scalar hyperparameters.
    approved = [Fraction, HTDemucs, (np.core.multiarray.scalar, "numpy.core.multiarray.scalar"),
                np.dtype, type(np.dtype("float32")), type(np.dtype("float64")), type(np.dtype("int64"))]
    with torch.serialization.safe_globals(approved):
        package = torch.load(path, map_location="cpu", weights_only=True)
    return load_model(package, strict=True).eval()


def separate_wave(input_path, output):
    import numpy as np
    import soundfile as sf
    import torch
    from demucs.apply import apply_model

    torch.set_num_threads(max(1, min(4, int(os.getenv("CHORDLAB_DEMUCS_THREADS", "2")))))
    torch.set_num_interop_threads(1)
    model = model_from_disk(checkpoint_path())
    if set(model.sources) != set(STEMS):
        raise AudioError("SEPARATION_MODEL_INVALID")
    rate = model.samplerate
    step, pad = 30 * rate, 2 * rate
    with sf.SoundFile(input_path) as mix, ExitStack() as stack:
        if mix.samplerate != rate or mix.channels != model.audio_channels:
            raise AudioError("SEPARATION_INPUT_INVALID")
        writers = [
            stack.enter_context(sf.SoundFile(output / f"{name}.wav", "w", rate, mix.channels, subtype="FLOAT"))
            for name in model.sources
        ]
        for position in range(0, mix.frames, step):
            low, high = max(0, position - pad), min(mix.frames, position + step + pad)
            mix.seek(low)
            stereo = mix.read(high - low, dtype="float32", always_2d=True)
            source = torch.from_numpy(stereo.T.copy())
            mean = source.mean()
            scale = source.std(unbiased=False)
            begin, length = position - low, min(step, mix.frames - position)
            if scale.item() < 1e-8:
                estimates = np.zeros((len(STEMS), length, mix.channels), dtype="float32")
            else:
                with torch.inference_mode():
                    separated = apply_model(model, ((source - mean) / scale)[None], device="cpu",
                                            split=True, shifts=0, overlap=.25, progress=False)[0]
                estimates = (separated[:, :, begin:begin + length] * scale + mean / len(STEMS)).numpy().transpose(0, 2, 1)
            for writer, estimate in zip(writers, estimates):
                writer.write(estimate)


def run(source, workspace, suffix, duration):
    if not available():
        raise AudioError("SEPARATION_UNAVAILABLE")
    if duration > MAX_SECONDS:
        raise AudioError("SEPARATION_TOO_LONG")
    # Four FLOAT stereo outputs, one FLOAT stereo input and mono transcriptions.
    if shutil.disk_usage(workspace).free < duration * 44100 * 8 * 6 + 128 * 1024**2:
        raise AudioError("DISK_LOW")
    target = workspace / "demucs"
    target.mkdir()
    input_audio = target / "mix.wav"
    run_ffmpeg(source, input_audio, ["-ar", "44100", "-ac", "2", "-c:a", "pcm_f32le"], demux=suffix)
    result = subprocess.run([sys.executable, "-m", "app.separation", str(input_audio), str(target)],
                            check=False, stdin=subprocess.DEVNULL)
    if result.returncode != 0:
        raise AudioError("SEPARATION_FAILED")
    return {stem: target / f"{stem}.wav" for stem in STEMS}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python -m app.separation INPUT_WAV OUTPUT_DIRECTORY")
    separate_wave(Path(sys.argv[1]), Path(sys.argv[2]))
