"""Convert the pinned BTC checkpoint to ONNX and verify equivalent CPU inference."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import onnxruntime
import torch

from btc import COMMIT, HASHES, model_for


class ChordLogits(torch.nn.Module):
    def __init__(self, network):
        super().__init__()
        self.encoder = network.self_attn_layers
        self.projection = network.output_layer.output_projection

    def forward(self, features):
        encoded, _ = self.encoder(features)
        return self.projection(encoded)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    network, cfg, mean, std, labels = model_for(True)
    model = ChordLogits(network).eval()
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    torch.manual_seed(67)
    points = [torch.randn(1, cfg["model"]["timestep"], cfg["model"]["feature_size"]) for _ in range(4)]
    path = args.output / "btc-large.onnx"
    with torch.inference_mode():
        torch.onnx.export(model, (points[0],), path, opset_version=17, dynamo=False,
                          input_names=["features"], output_names=["logits"])
        session = onnxruntime.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
        for point in points:
            expected = model(point).numpy()
            actual = session.run(None, {"features": point.numpy()})[0]
            np.testing.assert_allclose(expected, actual, atol=9e-5, rtol=2e-5)
            np.testing.assert_array_equal(expected.argmax(-1), actual.argmax(-1))
    manifest = {"version": "btc-large-ismir19-onnx", "upstream_commit": COMMIT,
                "upstream_sha256": HASHES[True], "onnx_sha256": sha256(path.read_bytes()).hexdigest(),
                "mean": mean, "std": std, "labels": [labels[j] for j in range(len(labels))]}
    (args.output / "btc-large.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(manifest["onnx_sha256"])


if __name__ == "__main__":
    main()
