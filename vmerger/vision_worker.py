"""Local still-image descriptors for edit decisions. Read only worker-created RGB files."""

import json
import sys
from pathlib import Path


def main():
    folder = Path(sys.argv[1])
    sys.path.insert(0, str(folder / "dsp"))
    import numpy as np
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3
    opts.inter_op_num_threads = 1
    opts.enable_cpu_mem_arena = False
    model = ort.InferenceSession(
        str(folder / "dinov2-small.onnx"), sess_options=opts, providers=["CPUExecutionProvider"]
    )
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    with Path(sys.argv[2]).open("rb") as source:
        while packet := source.read(224 * 224 * 3 * 4):
            rgb = np.frombuffer(packet, dtype=np.uint8).reshape(-1, 224, 224, 3)
            x = ((rgb.astype(np.float32) / 255 - mean) / std).transpose(0, 3, 1, 2)
            tokens = model.run(None, {"pixel_values": x})[0]
            embeds = tokens[:, 0, :]
            embeds /= np.linalg.norm(embeds, axis=-1, keepdims=True).clip(min=1e-8)
            for vec in embeds:
                print(json.dumps([round(float(t), 6) for t in vec], allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
