"""Isolated optional audio classifier. It only reads local mono 16 kHz PCM and timing pairs."""

import json
import sys
import wave
from pathlib import Path


def session(ort, path):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


def filterbank(np):
    # 80 triangular Mel bands, 25 ms windows, 10 ms shift, 512 point FFT.
    hz = np.arange(257) * (16000 / 512)
    bins = np.linspace(np.log1p(20 / 700), np.log1p(8000 / 700), 82)
    distances = (np.log1p(hz / 700)[:, None] - bins[None, 1:-1]) / (bins[1] - bins[0])
    return np.maximum(0, 1 - np.abs(distances)).astype(np.float32)


def voice(np, model, wavelet, mel):
    frames = np.lib.stride_tricks.sliding_window_view(wavelet, 400)[::160].copy()
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= 0.97 * frames[:, :-1]
    frames[:, 0] *= 0.03
    frames *= np.hanning(400) ** 0.85
    power = np.abs(np.fft.rfft(frames, n=512, axis=1)) ** 2
    x = np.log(np.maximum(power @ mel, 1.192e-7)).astype(np.float32)
    x -= x.mean(axis=0, keepdims=True)
    vector = model.run(None, {"x": x[None, :, :]})[0].reshape(-1)
    return vector / max(1e-8, float(np.linalg.norm(vector)))


def analyze(np, yam, camp, mel, path, spans):
    with wave.open(str(path), "rb") as src:
        if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, 16000):
            raise ValueError("Expected 16 kHz mono PCM")
        samples = np.frombuffer(src.readframes(601 * 16000), dtype="<i2").astype(np.float32) / 32768
    scores = []
    # Keep one context hop at each block boundary. Discard its artificial padded prediction.
    for i in range(0, len(samples), 7680 * 48):
        part = samples[i : i + 7680 * 49]
        if len(part) < 4000:
            break
        if spans is not None:
            # Normalise the analysis input only. Quiet microphones often hide laughter.
            rms = float(np.sqrt(np.mean(part * part)))
            part = np.clip(part * min(6.0, 0.085 / max(rms, 0.005)), -1.0, 1.0)
        prediction = yam.run(["output_0"], {"waveform": part})[0][:48]
        scores.extend(prediction)
    if not scores:
        return {"reactions": [], "turns": [], "vocals": []}
    scores = np.asarray(scores)
    if spans is None:
        singing = scores[:, 24:32].max(axis=1)
        vocals = np.maximum(singing, scores[:, 0] * scores[:, 132])
        return {
            "vocals": [
                round(float(np.max(vocals[int(t / 0.48) : int((t + 1) / 0.48)])), 3)
                for t in range(int(len(vocals) * 0.48))
            ]
        }
    reactions = []
    for i, row in enumerate(scores):
        laugh = float(row[13:19].max())
        shout = float(max(row[6:12].max(), row[61]))
        nearby = scores[max(0, i - 1) : i + 2, 13:19].max(axis=1)
        if laugh >= 0.09 or (laugh >= 0.035 and sum(nearby >= 0.018) >= 2) or shout >= 0.25:
            at = round(0.48 * (i + 1), 2)
            hit = [at, "laugh" if laugh >= 0.035 else "cheer", round(max(laugh, shout), 3)]
            if reactions and at - reactions[-1][0] <= 1.5:
                if hit[2] > reactions[-1][2]:
                    reactions[-1] = hit
            else:
                reactions.append(hit)
    # Anonymous changes only. Never return or store speaker vectors. Adjacent short
    # phrases are noisy estimates, so avoid assigning persistent identities.
    turns = []
    prev, end = None, -10
    for a, b in spans[:180]:
        if b - a < 0.82:
            continue
        x = samples[round(a * 16000) : round(min(a + 3.4, b) * 16000)]
        region = scores[max(0, int(a / 0.48) - 1) : int(b / 0.48) + 1, 0]
        if len(x) < 12000 or not len(region) or region.max() < 0.18:
            continue
        vec = voice(np, camp, x, mel)
        if prev is not None and -0.3 <= a - end < 3.2 and float(prev @ vec) < 0.24:
            turns.append(round(a, 2))
        prev, end = vec, b
    return {"reactions": reactions, "turns": turns}


def main():
    folder = Path(sys.argv[1])
    sys.path.insert(0, str(folder / "dsp"))
    import numpy as np
    import onnxruntime as ort

    entries = json.loads(Path(sys.argv[2]).read_bytes())
    yam = session(ort, folder / "yamnet.onnx")
    camp = session(ort, folder / "campplus_zh_en.onnx") if any(s for _, s in entries) else None
    mel = filterbank(np)
    for path, spans in entries:
        print(json.dumps(analyze(np, yam, camp, mel, path, spans), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
