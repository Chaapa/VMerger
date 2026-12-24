"""Small, local-only picture and sound measurements for the automatic editor."""

import math
import sys
from array import array
from dataclasses import dataclass
from pathlib import Path

from . import media


@dataclass
class Signals:
    # Picture quality at 1 Hz, band-limited sound levels at 10 Hz. No media or transcript.
    pictures: list[float]
    levels: list[float]


def power(pcm: bytes, window: int) -> list[float]:
    samples = array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    result = []
    for pos in range(0, len(samples), window):
        chunk = samples[pos : pos + window]
        result.append(10 * math.log10(1e-9 + math.sumprod(chunk, chunk) / len(chunk) / 32768**2))
    return result


def _quality(gray: bytes) -> list[float]:
    result = []
    last = None
    size = 32 * 18
    for index in range(0, len(gray) - size + 1, size):
        pixels = gray[index : index + size]
        mean = sum(pixels) / size
        contrast = math.sqrt(max(0, math.sumprod(pixels, pixels) / size - mean**2))
        motion = sum(abs(a - b) for a, b in zip(pixels, last)) / size if last else 10
        # Prefer legible subjects with movement over a capped lens, a flash or a whip pan.
        light = min(1.0, mean / 48, (255 - mean) / 46)
        score = light * min(1, contrast / 32) + min(0.35, motion / 40) - max(0, motion - 42) / 64
        result.append(round(max(0, score), 3))
        last = pixels
    return result


def scan(path: Path, asset: dict, directory: Path) -> Signals:
    gray = directory / "scan.gray"
    inputs, _ = media._seek_input(path, 0)
    duration = str(asset["duration_us"] / 1e6)
    args = (
        media.command()
        + inputs
        + [
            "-map",
            "0:V:0",
            "-an",
            "-t",
            duration,
            "-vf",
            "fps=1:start_time=0,scale=32:18:flags=area,format=gray",
            "-f",
            "rawvideo",
            str(gray),
        ]
    )
    if asset["metadata"].get("has_audio"):
        args += [
            "-map",
            "0:a:0",
            "-vn",
            "-t",
            duration,
            "-af",
            "aresample=8000:first_pts=0,highpass=f=180,lowpass=f=3200",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "s16le",
            "pipe:1",
        ]
    pcm = media.run(args)
    return Signals(_quality(gray.read_bytes()), power(pcm, 800))


def tempo(path: Path) -> float | None:
    """Estimate a beat interval from rhythmic onsets, declining uncertain matches."""
    inputs, _ = media._seek_input(path, 0)
    pcm = media.run(
        media.command()
        + inputs
        + [
            "-map",
            "0:a:0",
            "-vn",
            "-t",
            "64",
            "-af",
            "lowpass=f=190",
            "-ar",
            "4000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "pipe:1",
        ]
    )
    return period(power(pcm, 40))


def period(levels: list[float]) -> float | None:
    """Return seconds per beat given bass levels in 10 ms bins."""
    if len(levels) < 400:
        return None
    onsets = [min(18.0, max(0.0, b - max(a, -50))) for a, b in zip(levels, levels[2:])]
    energy = math.sumprod(onsets, onsets)
    if energy < 5:
        return None

    def correlation(n):
        return math.sumprod(onsets[n:], onsets[:-n]) / energy

    value, lag = max((correlation(n) + 0.55 * correlation(2 * n), n) for n in range(36, 82))
    return lag / 100 if value > 0.42 else None
