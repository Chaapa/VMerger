"""Reusable local visual matching. Descriptors never leave the scratch directory."""

import hashlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path

from . import media, offline_runtime

DIGEST = "3afdc8bc63b50558d6e5770f5b799bb82455c2311183a2de43803f343a29d917"


def installed(folder):
    file = folder / "dinov2-small.onnx"
    try:
        return (
            not file.is_symlink()
            and file.is_file()
            and file.stat().st_size == 24451943
            and all((folder / "dsp" / s / "__init__.py").is_file() for s in ("numpy", "onnxruntime"))
        )
    except OSError:
        return False


def cell(clip, sources):
    point = (clip.start + clip.end) / 2
    w = min(sources[str(clip.asset_id)].windows, key=lambda x: abs((x.start + x.end) / 2 - point))
    return w.sheet, min(5, max(0, int(6 * (point - w.start) / (w.end - w.start))))


def descriptors(clips, sources, root, folder):
    if not clips or not installed(folder):
        return {}
    with (folder / "dinov2-small.onnx").open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != DIGEST:
            return {}
    cells = {id(c): cell(c, sources) for c in clips}
    unique = list(dict.fromkeys(cells.values()))
    with tempfile.TemporaryDirectory(dir=root) as work:
        wd = Path(work).resolve()
        source = wd / "pages.mjpeg"
        frames = wd / "frames.rgb"
        with frames.open("wb") as stream:
            for i in range(0, len(unique), 24):
                batch = unique[i : i + 24]
                with source.open("wb") as out:
                    for page, _ in batch:
                        out.write(page.read_bytes())

                def offset(divide):
                    return "+".join(
                        f"{(144 * (k // 3) if divide else 256 * (k % 3))}*eq(n\\,{j})"
                        for j, (_, k) in enumerate(batch)
                    )

                vf = f"crop=256:144:{offset(False)}:{offset(True)},scale=-2:256:flags=bicubic,crop=224:224,format=rgb24"
                rgb = media.run(
                    media.command()
                    + [
                        "-f",
                        "mjpeg",
                        "-i",
                        str(source),
                        "-vf",
                        vf,
                        "-threads",
                        "1",
                        "-f",
                        "rawvideo",
                        "pipe:1",
                    ]
                )
                if len(rgb) != len(batch) * 224 * 224 * 3:
                    return {}
                stream.write(rgb)
        env = offline_runtime._env(wd)
        env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        try:
            raw = media.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-B",
                    str(Path(__file__).with_name("vision_worker.py").resolve()),
                    str(folder.resolve()),
                    str(frames),
                ],
                timeout=1200,
                cwd=wd,
                env=env,
            )
            rows = [json.loads(line) for line in raw.splitlines() if line]
            if len(rows) != len(unique) or any(
                len(row) != 384 or not all(math.isfinite(x) for x in row) for row in rows
            ):
                return {}
            lookup = dict(zip(unique, rows, strict=True))
            return {k: lookup[v] for k, v in cells.items()}
        except (ValueError, OSError, TimeoutError) as exc:
            if str(exc) == "Cancelled" or (
                os.getenv("VMERGER_RUN_DIR") and (Path(os.environ["VMERGER_RUN_DIR"]) / "cancel").exists()
            ):
                raise
            return {}
