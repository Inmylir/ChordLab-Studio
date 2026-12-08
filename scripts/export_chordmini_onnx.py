"""Offline export of the two reviewed ChordMini checkpoints."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

COMMIT = "aa6e3a8d7b017f082fd2aaff9329d5c26af49c03"
CHECKPOINTS = {
    "btc-cl": ("btc_model_best.pth", "e0a12ca6d881f81e01dfb459b4836ec7dac8d8f87b0170a412b5807256b3a1fc"),
    "chordnet-2e1d": ("2e1d_model_best.pth", "ecc3de5e7b5b4affdd8e903106e11c24440631e5f43cf22d2a5975b3f160229a"),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def export(base, kind, output, quantize):
    import onnxruntime as ort
    import torch
    import yaml

    filename, checksum = CHECKPOINTS[kind]
    checkpoint_path = base / "checkpoints" / filename
    if digest(checkpoint_path) != checksum:
        raise ValueError("Checkpoint digest mismatch")
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    state = checkpoint["model_state_dict"]
    cfg = yaml.safe_load((base / "config" / "ChordMini.yaml").read_text(encoding="utf-8"))
    sys.path.insert(0, str(base))
    from src.models.btc_model import BTC_model
    from src.models.chord_net import ChordNet
    from src.models.common.checkpoint_loading import _infer_chordnet
    from types import SimpleNamespace

    if kind == "btc-cl":
        network = BTC_model(cfg["model"])
    else:
        # Match the authors' inference loader for this exact checkpoint.
        network = ChordNet(**_infer_chordnet(state, SimpleNamespace(**cfg)))
    network.load_state_dict(state, strict=True)
    network.eval()
    torch.set_num_threads(1)
    torch.backends.mha.set_fastpath_enabled(False)

    class Logits(torch.nn.Module):
        def __init__(self, network):
            super().__init__()
            self.network = network

        def forward(self, signal):
            result = self.network(signal)
            return result[0] if isinstance(result, tuple) else result

    model = Logits(network).eval()
    window = cfg["model"]["seq_len"]
    width = cfg["model"]["feature_size"]
    num_labels = cfg["model"]["num_chords"]
    labels = [checkpoint["idx_to_chord"][i] for i in range(num_labels)]
    if len(set(labels)) != num_labels or {"X", "N"} - set(labels):
        raise ValueError("Unexpected checkpoint labels")
    stats = checkpoint["normalization"]
    mean, std = float(stats["mean"]), float(stats["std"])
    if not np.isfinite(mean) or not np.isfinite(std) or std <= 0:
        raise ValueError("Invalid checkpoint normalization")
    files = [(output / f"{kind}.onnx", False)]
    inputs = np.random.default_rng(52).standard_normal((6, 1, window, width), dtype=np.float32)
    with torch.no_grad():
        torch.onnx.export(model, (torch.from_numpy(inputs[0]),), files[0][0], opset_version=17, dynamo=False,
                          input_names=["features"], output_names=["logits"])
        expected = np.concatenate([model(torch.from_numpy(point)).numpy() for point in inputs])
    if quantize:
        from onnxruntime.quantization import QuantType, quantize_dynamic
        destination = output / f"{kind}-int8.onnx"
        quantize_dynamic(files[0][0], destination, weight_type=QuantType.QInt8,
                         op_types_to_quantize=["MatMul", "Gemm"])
        files.append((destination, True))
    for path, int8 in files:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
        actual = np.concatenate([session.run(None, {"features": point})[0] for point in inputs])
        agreement = float(np.mean(actual.argmax(-1) == expected.argmax(-1)))
        max_abs = float(np.max(abs(actual - expected)))
        if not int8:
            np.testing.assert_allclose(actual, expected, rtol=3e-4, atol=2e-4)
        if agreement < (.96 if int8 else .998):
            raise ValueError(f"Insufficient conversion agreement for {kind}: {agreement}")
        source = {"version": path.stem, "upstream": "https://github.com/ptnghia-j/ChordMini",
                  "upstream_commit": COMMIT, "upstream_sha256": checksum, "onnx_sha256": digest(path),
                  "mean": mean, "std": std, "labels": labels,
                  "top1_agreement": agreement, "max_absolute_error": max_abs}
        path.with_suffix(".json").write_text(json.dumps(source, indent=2) + "\n", encoding="utf8")
        print(path.name, agreement, max_abs, digest(path), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repository", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--int8", action="store_true")
    args = parser.parse_args()
    base = args.repository.resolve()
    actual = subprocess.check_output(["git", "-C", str(base), "rev-parse", "HEAD"], text=True).strip()
    if actual != COMMIT:
        raise ValueError("Unexpected upstream revision")
    if subprocess.check_output(["git", "-C", str(base), "status", "--porcelain", "--untracked-files=all"], text=True):
        raise ValueError("Use a clean checkout of the reviewed upstream revision")
    args.output.mkdir(parents=True, exist_ok=True)
    for kind in CHECKPOINTS:
        export(base, kind, args.output, args.int8)


if __name__ == "__main__":
    main()
