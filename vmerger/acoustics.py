"""Temporary timing observations. No speech, speaker vectors or images in the project plan."""

import json
import os
import sys
import tempfile
from pathlib import Path

from . import media, offline_runtime


def available(folder):
    try:
        return all(
            (folder / f).is_file() and not (folder / f).is_symlink()
            for f in (
                "dsp/numpy/__init__.py",
                "dsp/onnxruntime/__init__.py",
                "yamnet.onnx",
                "campplus_zh_en.onnx",
            )
        )
    except OSError:
        return False


def classify(folder, root, requests):
    if not requests or not available(folder):
        return []
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        tmp = Path(tmp).resolve()
        manifest = tmp / "inputs.json"
        manifest.write_text(json.dumps(requests), encoding="utf-8")
        env = offline_runtime._env(tmp)
        env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        try:
            raw = media.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-B",
                    str(Path(__file__).with_name("acoustic_worker.py").resolve()),
                    str(folder.resolve()),
                    str(manifest),
                ],
                timeout=1800,
                env=env,
                cwd=tmp,
            )
            result = [json.loads(row) for row in raw.splitlines() if row]
            return result if len(result) == len(requests) else []
        except (ValueError, OSError, TimeoutError) as exc:
            if (
                str(exc) == "Cancelled"
                or os.getenv("VMERGER_RUN_DIR")
                and (Path(os.environ["VMERGER_RUN_DIR"]) / "cancel").exists()
            ):
                raise
            return []


def annotate(folder, root, sources, report):
    picked = [s for s in sources.values() if s.windows[0].sound]
    requests = [(str(s.windows[0].sound.resolve()), [(x.start, x.end) for x in s.lines]) for s in picked]
    data = classify(folder, root, requests)
    for s, row in zip(picked, data):
        s.turns = tuple(row["turns"])
        s.reactions = tuple(tuple(item) for item in row["reactions"])
    if report is not None:
        report["acoustics"] = len(data)
        report["turns"] = sum(len(s.turns) for s in picked)
        report["reactions"] = sum(len(s.reactions) for s in picked)


def hints(w, source):
    cues = []
    for i, line in enumerate(w.lines, 1):
        if any(abs(t - line.start) < 0.2 for t in source.turns):
            cues.append(f"possible speaker change at line {i}")
        if any(line.start <= t <= line.end + 0.55 for t, _, _ in source.reactions):
            cues.append(f"possible reaction by line {i}")
    if not cues and any(w.start <= t < w.end for t, _, _ in source.reactions):
        cues.append("possible nonverbal reaction")
    return "\nAudio hints, fallible: " + ", ".join(cues[:8]) if cues else ""


def vocals(folder, path):
    if not available(folder):
        return ()
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        wav = Path(tmp) / "vocals.wav"
        media.run(
            media.command()
            + media._seek_input(path, 0)[0]
            + ["-map", "0:a:0", "-vn", "-t", "600", "-ac", "1", "-ar", "16000", str(wav)]
        )
        result = classify(folder, Path(tmp), [(str(wav.resolve()), None)])
    return tuple(result[0]["vocals"]) if result else ()
