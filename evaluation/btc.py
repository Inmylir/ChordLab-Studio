"""Optional benchmark adapter for the pinned upstream BTC implementation."""
from functools import lru_cache
from hashlib import sha256
from itertools import groupby
import os
from pathlib import Path
import sys

import librosa
import numpy as np
import soundfile as sf

COMMIT = "2682317be668032e6e4b269ded36adaa2ad57df0"
HASHES = {False: "71c2c5db17e8c43b8a9a9da5db36ef2d667158c07a214eba16344c154c00bf54",
          True: "1673d23f8f9a55ae7f9e8b80a51da616debb22675b8d8b67ea6ce0ef37b0ab51"}


@lru_cache(maxsize=2)
def model_for(large):
    import torch
    import yaml
    root = Path(os.environ.get("CHORDLAB_BTC_SOURCE", ".local/btc")).resolve()
    sys.path.insert(0, str(root))
    from btc_model import BTC_model
    from utils.mir_eval_modules import idx2chord, idx2voca_chord

    torch.set_num_threads(1)
    checkpoint = root / "test" / ("btc_model_large_voca.pt" if large else "btc_model.pt")
    if sha256(checkpoint.read_bytes()).hexdigest() != HASHES[large]:
        raise ValueError("BTC checkpoint is not the reviewed upstream artifact.")
    config = yaml.safe_load((root / "run_config.yaml").read_text())
    config["model"]["num_chords"] = 170 if large else 25
    # Original release uses NumPy scalars alongside tensors. Load only the pinned artifact.
    try:
        with torch.serialization.safe_globals([np.core.multiarray.scalar, np.dtype,
                                               type(np.dtype(np.float64)), type(np.dtype(np.float32))]):
            state = torch.load(checkpoint, map_location="cpu", weights_only=True)
    except Exception as exc:
        raise RuntimeError("Could not decode weights with the restricted loader") from exc
    np.float = float
    try:
        network = BTC_model(config=config["model"])
    finally:
        del np.float
    network.load_state_dict(state["model"])
    return network.eval(), config, float(state["mean"]), float(state["std"]), idx2voca_chord() if large else idx2chord


def predict(wav, duration, large):
    import torch
    network, config, mean, std, dictionary = model_for(large)
    y, sr = sf.read(wav, dtype="float32")
    length = config["model"]["timestep"]
    window = config["mp3"]["inst_len"]
    hop = config["feature"]["hop_length"]
    n_bins = config["feature"]["n_bins"]
    bins_per_octave = config["feature"]["bins_per_octave"]
    labels = []
    # The upstream checkpoint uses exactly 108 frames per full ten-second block.
    with torch.inference_mode():
        for offset in range(0, len(y), int(sr * window)):
            chunk = y[offset:offset + int(sr * window)]
            cqt = librosa.cqt(chunk, sr=sr, n_bins=n_bins, bins_per_octave=bins_per_octave, hop_length=hop)
            feature = ((np.log(np.abs(cqt.T) + 1e-6) - mean) / std).astype(np.float32)
            valid = min(length, len(feature))
            padded = np.pad(feature[:length], ((0, max(0, length - len(feature))), (0, 0)))
            encoded, _ = network.self_attn_layers(torch.from_numpy(padded[None, :, :]))
            prediction, _ = network.output_layer(encoded)
            labels.extend(dictionary[int(index)] for index in prediction.squeeze().numpy()[:valid])
    result = []
    cursor = 0
    step = window / length
    for symbol, frames in groupby(labels):
        end = cursor + sum(1 for _ in frames)
        if cursor * step < duration:
            result.append((cursor * step, min(duration, end * step), symbol))
        cursor = end
    if result and result[-1][1] < duration:
        start, _, symbol = result[-1]
        result[-1] = (start, duration, symbol)
    return result
