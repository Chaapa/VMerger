"""Compare every spoken passage with its source. Retry only music under weak lines."""

import hashlib
import json
import math
import re
import shutil
import tempfile
import wave
from collections import defaultdict
from pathlib import Path

from . import media, mix_review, offline_runtime, signals

DEEP_FILTER = "deep-filter-0.5.6-x86_64-pc-windows-msvc.exe"
DIGEST = "75e11fa16445f560cb6b021521ddb89e89270d13b83089705d98776f58fd7915"
RATE = mix_review.RATE


def filter_ready(folder):
    exe = folder / DEEP_FILTER
    try:
        if not exe.is_file() or exe.is_symlink() or exe.stat().st_size != 26912256:
            return False
        with exe.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest() == DIGEST
    except OSError:
        return False


def passages(plan):
    """Cover both ends, including REC and very short phrases. Do not span a picture cut."""
    for i, a, b in mix_review.spans(plan):
        count = max(1, math.ceil((b - a) / 22))
        width = (b - a) / count
        for n in range(count):
            yield i, max(a, a + n * width - 0.30), min(b, a + (n + 1) * width + 0.30)


def _transcripts(folder, files, *, timed=False):
    """One Whisper load per batch. Only local monotonically numbered files."""
    if not files:
        return []
    args = [
        str(folder / offline_runtime.ASR),
        "-m",
        str(folder / offline_runtime.WHISPER),
        "-l",
        "ru",
        "-bs",
        "3",
        "-t",
        "4",
        "-oj",
    ]
    for file in files:
        args += ["-of", file.stem, "-f", file.name]
    root = files[0].parent
    media.run(args, timeout=900, env=offline_runtime._env(root), cwd=root)
    result = []
    for file in files:
        rows = json.loads(file.with_suffix(".json").read_bytes())["transcription"]
        if timed:
            result.append(rows)
            continue
        text = " ".join(x["text"] for x in rows)
        result.append(re.findall(r"\w+", text.casefold().replace("ё", "е")))
    return result


def recognize(path, folder, cuts):
    out = {}
    if not cuts:
        return out
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        tmp = Path(tmp).resolve()
        source = tmp / "stem.wav"
        media.run(
            media.command()
            + [
                *(mix_review.RAW if path.suffix == ".pcm" else []),
                "-i",
                str(path),
                "-map",
                "0:a:0",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-af",
                "highpass=f=95",
                str(source),
            ]
        )
        with wave.open(str(source), "rb") as reader:
            for start in range(0, len(cuts), 24):
                batch = cuts[start : start + 24]
                files = []
                for j, (_, a, b) in enumerate(batch):
                    reader.setpos(round(a * 16000))
                    samples = reader.readframes(round(b * 16000) - round(a * 16000))
                    file = tmp / f"part{start + j:03d}.wav"
                    with wave.open(str(file), "wb") as w:
                        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                        w.writeframes(samples.ljust(32000, b"\0"))
                    files.append(file)
                out.update(zip(batch, _transcripts(folder, files), strict=True))
    return out


def _enhance(plan, location, folder):
    """Pad before inference so delay compensation never trims the end of the last word."""
    trial = location.with_name("enhanced.pcm")
    shutil.copyfile(location, trial)
    allowed = set()
    with tempfile.TemporaryDirectory(dir=trial.parent) as tmp:
        root = Path(tmp).resolve()
        output = root / "clean"
        output.mkdir()
        entries = []
        with location.open("rb") as src:
            for i, a, b in mix_review.spans(plan):
                if b - a < 1 or b - a > 180:
                    continue
                at = round(a * RATE) * 4
                size = round(b * RATE) * 4 - at
                src.seek(at)
                name = f"line{i:03d}.wav"
                with wave.open(str(root / name), "wb") as w:
                    w.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
                    w.writeframes(src.read(size) + b"\0" * (RATE * 4 // 5))
                entries.append((name, i, at, size))
        if not entries:
            return trial, allowed
        for j in range(0, len(entries), 32):
            media.run(
                [
                    str(folder / DEEP_FILTER),
                    "-D",
                    "-a",
                    "12",
                    "-o",
                    "clean",
                    *(name for name, *_ in entries[j : j + 32]),
                ],
                timeout=1800,
                env=offline_runtime._env(root),
                cwd=root,
            )
        with trial.open("r+b") as out, location.open("rb") as src:
            for name, i, at, size in entries:
                with wave.open(str(output / name), "rb") as w:
                    if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 2, 2):
                        continue
                    data = w.readframes(size // 4)
                if len(data) != size:
                    continue
                src.seek(at)
                before = signals.power(src.read(size), RATE // 5)
                after = signals.power(data, RATE // 5)
                if max(after) < max(before) - 8 or max(after) < -45:
                    continue
                out.seek(at)
                out.write(data)
                allowed.add(i)
    return trial, allowed


def acceptable(reference, heard, allowed):
    good = set(allowed)
    verified = set()
    for cut, words in reference.items():
        i = cut[0]
        if i not in good or not words:
            continue
        overlap = mix_review._recall(words, heard.get(cut, []))
        if overlap < 0.9:
            good.discard(i)
        elif len(set(words)) >= 3:
            verified.add(i)
    return good & verified


def prepare(plan, location, folder, progress):
    cuts = list(passages(plan))
    if not cuts:
        return {}, 0
    if progress:
        progress(f"Whisper · checking all {len(cuts)} speech passages", 0.694)
    original = recognize(location, folder, cuts)
    if not plan.montage.clean_voice or not filter_ready(folder):
        return original, 0
    if progress:
        progress("DeepFilterNet · comparing speech with the original", 0.70)
    try:
        trial, candidates = _enhance(plan, location, folder)
        cleaned = recognize(trial, folder, [c for c in cuts if c[0] in candidates])
        accepted = acceptable(original, cleaned, candidates)
    except (ValueError, OSError, TimeoutError, wave.Error) as exc:
        if str(exc) == "Cancelled":
            raise
        return original, 0
    with location.open("r+b") as dst, trial.open("rb") as src:
        for i, a, b in mix_review.spans(plan):
            if i in accepted:
                start = round(a * RATE) * 4
                src.seek(start)
                dst.seek(start)
                dst.write(src.read(round(b * RATE) * 4 - start))
    # Keep one fixed reference across noise reduction and the music mix.
    return original, len(accepted)


def scores(reference, heard):
    return {
        k: mix_review._recall(words, heard[k])
        for k, words in reference.items()
        if k in heard and len(set(words)) >= 3
    }


def choose(initial, retry):
    """One bad alternate does not block a good adjustment elsewhere."""
    gains = defaultdict(list)
    for k, before in initial.items():
        # A missing result cannot vouch for the rest of the same exchange.
        gains[k[0]].append(retry[k] - before if k in retry else -1)
    return {i for i, row in gains.items() if min(row) >= -1e-6 and max(row) >= 0.10 - 1e-6}


def review(plan, ref, count, folder, movie, samples, control, encode, progress):
    if not ref:
        return []
    if progress:
        progress("Whisper · checking every spoken scene in the export", 0.75)
    first = scores(ref, recognize(movie, folder, list(ref)))
    weak = {i for (i, _, _), ratio in first.items() if ratio < 0.80}
    accepted = set()
    if weak and control is not None:
        if progress:
            progress("Rechecking the quieter soundtrack under the affected dialogue", 0.78)
        trial = movie.with_name("quieter.m4a")
        mix_review.envelope(plan, samples, control, retry=weak)
        encode(trial, audio_only=True)
        check = [c for c in first if c[0] in weak]
        retry = scores(ref, recognize(trial, folder, check))
        accepted = choose(first, retry)
        if accepted:
            mix_review.envelope(plan, samples, control, retry=accepted)
            encode(movie)
            # The audio trial had a different set of ducked scenes. Check the actual
            # delivery file once, including transitions to unmodified neighbours.
            if progress:
                progress("Whisper · verifying the final soundtrack", 0.785)
            first = scores(ref, recognize(movie, folder, list(ref)))
    unclear = sorted((ratio, a) for (_, a, _), ratio in first.items() if ratio < 0.7)
    summary = (
        f"Whisper checked {len(set(c[0] for c in ref))} dialogue clips ({len(ref)} passages, "
        f"{len(first)} with enough words). Cleaned {count}. Lowered music in {len(accepted)}."
    )
    if unclear:
        times = [f"{int(a) // 60:02}:{int(a) % 60:02}" for _, a in unclear[:6]]
        summary += f" Low word agreement in {len(unclear)} passages. Listen at " + ", ".join(times) + "."
    (movie.parent / "mix-review.txt").write_text(summary, encoding="ascii")
    # Keep every suspect time for navigation, never the words or the transcript.
    return sorted({int(a) for _, a in unclear})
