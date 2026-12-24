"""Locally audition the speech most likely to be masked in an encoded mix."""

import math
import re
import sys
from array import array
from difflib import SequenceMatcher

from . import media, offline_runtime, signals

HZ = 100
RATE = 48000
RAW = ["-f", "s16le", "-ar", str(RATE), "-ac", "2"]


def spans(plan):
    fps = 50 if plan.montage.full_hd else 30
    elapsed = previous = 0
    for i, clip in enumerate(plan.clips):
        elapsed += clip.end - clip.start
        stop = round(elapsed * fps) / fps
        if clip.focus in ("recording", "dialogue"):
            yield i, previous, stop
        previous = stop


def envelope(plan, samples, path, *, retry=()):
    """Lead the first word and hold through pauses. Music-only passages stay at unity."""
    gain = array("f", [1.0]) * (math.ceil(samples * HZ / RATE) + 2)
    creative = plan.montage.cut_style != "off"
    attack, release_time = (110, 165) if creative else (35, 80)
    previous = None
    for i, a, b in spans(plan):
        if plan.montage.full_review:
            floor = 0.025 if i in retry else 0.045 if plan.clips[i].focus == "recording" else 0.13
        else:
            floor = 0.09 if i in retry or plan.clips[i].focus == "recording" else 0.42
        if creative and plan.clips[i].pause_score:
            floor = 0
        begin, end = round(a * HZ), round(b * HZ)
        # A two-second gap is a breath, not a new musical verse. Interpolate
        # smoothly between floors, and open the mix fully on longer runs.
        if previous is not None and plan.montage.story_mode != "classic":
            stop, low = previous
            width = begin - stop
            if 0 < width < 9 * HZ:
                release = max(0, (width / HZ - 1.6) / 7.4)
                ceiling = 0.18 + 0.82 * release**1.6
                for t in range(stop, min(begin, len(gain))):
                    u = (t - stop) / width
                    base = low + (floor - low) * (3 - 2 * u) * u * u
                    gain[t] = min(gain[t], base + (ceiling - base) * math.sin(math.pi * u) ** 2)
        previous = end, floor
        for t in range(max(0, begin - attack), min(len(gain), end + release_time)):
            u = max((begin - t) / attack, (t - end) / release_time, 0)
            gain[t] = min(gain[t], floor + (1 - floor) * (u * u * (3 - 2 * u)))
    if sys.byteorder != "little":
        gain.byteswap()
    path.write_bytes(gain.tobytes())


def _auditions(plan, directory, seconds):
    """Pick a difficult passage from each part of the film, using both actual stems."""
    sections = min(6, max(1, math.ceil(seconds / 120)))
    best = {}
    with (directory / "location.pcm").open("rb") as live, (directory / "music.pcm").open("rb") as music:
        for i, a, b in spans(plan):
            if b - a < 3 or plan.clips[i].focus == "recording":
                continue
            width = min(b - a, 12)
            for start in dict.fromkeys((a, b - width)):
                levels = []
                for f in (live, music):
                    f.seek(round(start * RATE) * 4)
                    levels.append(signals.power(f.read(round(width * RATE) * 4), RATE // 2))
                diffs = [y - x for x, y in zip(*levels) if -42 < x < -8 and y > -39]
                if len(diffs) < 6:
                    continue
                section = min(sections - 1, int(start * sections / seconds))
                score = sum(diffs) / len(diffs)
                if section not in best or best[section][0] < score:
                    best[section] = (score, i, start, width)
    return [best[k][1:] for k in sorted(best)]


def _words(path, raw, start, duration, directory, folder):
    wav = directory / "audition.wav"
    media.run(
        media.command()
        + [
            *(RAW if raw else []),
            "-ss",
            str(start),
            "-i",
            str(path),
            "-t",
            str(duration),
            "-map",
            "0:a:0",
            "-vn",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-af",
            "highpass=f=95",
            str(wav),
        ]
    )
    rows = offline_runtime.transcribe(folder, wav)
    text = " ".join(x["text"] for x in rows)
    return re.findall(r"\w+", text.casefold().replace("ё", "е"))


def _recall(ref, heard):
    return sum(x.size for x in SequenceMatcher(None, ref, heard, autojunk=False).get_matching_blocks()) / len(
        ref
    )


def listen(plan, movie, seconds, folder, progress):
    """Recognition agreement is a warning, not a verdict on a joke or a speaker."""
    directory = movie.parent
    cases = _auditions(plan, directory, seconds)
    missed = []
    compared = 0
    for n, (i, start, duration) in enumerate(cases, 1):
        if progress:
            progress(
                f"Whisper · listening to the export · {n} of {len(cases)}", 0.74 + 0.035 * n / len(cases)
            )
        ref = _words(directory / "location.pcm", True, start, duration, directory, folder)
        if len(set(ref)) < 5:
            continue
        heard = _words(movie, False, start, duration, directory, folder)
        before = _recall(ref, heard)
        compared += 1
        if before < 0.70:
            missed.append((i, start, duration, ref, before))
    return compared, missed


def improved(trial, missed, folder):
    """Reject the entire retry on any regression. Never loop or regenerate dialogue."""
    gains = []
    for _, start, duration, ref, before in missed:
        after = _recall(ref, _words(trial, False, start, duration, trial.parent, folder))
        gains.append(after - before)
    return bool(gains) and min(gains) >= 0 and max(gains) >= 0.10
