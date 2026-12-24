"""Reproduce a private, paired local montage trial. Run from the checkout with -m."""

import argparse
import hashlib
import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import psutil

from vmerger import (
    acoustics,
    continuity,
    contracts,
    film,
    media,
    montage,
    offline_ai,
    offline_runtime,
    screenplay,
    signals,
)
from vmerger.config import settings

EXTENSIONS = {".mts", ".m2ts", ".mp4", ".mov", ".mkv", ".avi", ".webm"}
BRIEF = "Собери короткую историю. Сохрани законченные реплики и реакции. Чередуй разговоры и виды."
ARMS = ("local", "device")


def local_tools():
    """CLI only. The comparison needs local executables and models, never a service login."""
    app = Path(__file__).resolve().parents[1]
    os.environ.setdefault("VMERGER_ENV_FILE", str(app / ".env.example"))
    os.environ.setdefault("LOCAL_MODELS_DIR", str(app / ".local/offline-ai"))
    for base in (app / "tools", app / ".local/tools"):
        ffmpeg = next((base / "ffmpeg").glob("*/bin/ffmpeg.exe"), None)
        if ffmpeg:
            os.environ.setdefault("FFMPEG_BIN", str(ffmpeg))
            os.environ.setdefault("FFPROBE_BIN", str(ffmpeg.with_name("ffprobe.exe")))
            break


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def sample_indices(size, count):
    """Include both ends. Use integer arithmetic so selections agree across platforms."""
    if size < 1 or count < 0:
        raise ValueError("Provide videos and a nonnegative sample size")
    if not count or count >= size:
        return list(range(size))
    if count == 1:
        return [size // 2]
    return [(2 * i * (size - 1) + count - 1) // (2 * (count - 1)) for i in range(count)]


def inventory(source, count):
    cfg = settings()
    files = sorted(
        (p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS),
        key=lambda p: p.relative_to(source).as_posix().casefold(),
    )
    ranks = sample_indices(len(files), count)
    if len(ranks) > cfg.max_project_assets:
        raise ValueError("Sample exceeds max_project_assets")
    assets, paths = {}, {}
    for i in ranks:
        path = files[i]
        if not path.resolve().is_relative_to(source) or path.stat().st_size > cfg.max_upload_mb * 2**20:
            raise ValueError(f"Check file {i + 1} against the import limits")
        info = media.probe(path)
        if info["kind"] != "video" or info["duration_us"] < 250000:
            raise ValueError(f"Invalid source at position {i + 1}")
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        key = str(UUID(digest[:32]))
        if key in assets:
            raise ValueError(f"Duplicate video at position {i + 1}")
        assets[key] = dict(
            info,
            id=key,
            object_key=key,
            metadata={"has_audio": info["has_audio"]},
            sha256=digest,
            ordinal=i + 1,
            bytes=path.stat().st_size,
        )
        paths[key] = path
    return len(files), assets, paths


@contextmanager
def resources():
    """Sample summed RSS, which includes shared pages, not GPU memory."""
    parent = psutil.Process()
    stop = threading.Event()
    peak = {"rss_mib": 0}

    def monitor():
        while not stop.is_set():
            try:
                processes = [parent, *parent.children(recursive=True)]
                total = 0
                for proc in processes:
                    try:
                        total += proc.memory_info().rss
                    except psutil.Error:
                        continue
                peak["rss_mib"] = max(peak["rss_mib"], round(total / 2**20))
            except psutil.Error:
                pass
            stop.wait(1)

    worker = threading.Thread(target=monitor, daemon=True)
    worker.start()
    try:
        yield peak
    finally:
        stop.set()
        worker.join()


def plan_movie(device, options, assets, paths, root, progress):
    observations, report = {}, {}
    folder = settings().local_models_dir.resolve()
    if device:
        moments = offline_ai.analyze(
            assets,
            root,
            options,
            BRIEF,
            progress=progress,
            download=lambda key, target: shutil.copyfile(paths[key], target),
            report=report,
            observations=observations,
        )
        story = montage.compose("Sample", options, moments)
        draft_summary = story.summary
        continuity.finish(story, observations, report, root, folder, progress)
        screenplay.apply(story, observations, report)
        report["cue_beats"] = {}
        screenplay.establish(story, observations, report, root, folder, progress)
        story.summary = montage.timeline_summary(story.clips, options.style) + story.summary.removeprefix(
            draft_summary
        )
    else:
        measures, moments = {}, []
        for i, (key, a) in enumerate(assets.items()):
            progress(f"Picture and sound {i + 1}/{len(assets)}")
            measures[key] = signals.scan(paths[key], a, root)
            moments.extend(montage.local_moments(key, a["duration_us"] / 1e6, measures[key]))
        story = montage.compose("Sample", options, moments, signals=measures)
    # Export timing only. Frames, waveforms, prompts and transcript text stay out of reports.
    spans = {key: [[line.start, line.end] for line in src.lines] for key, src in observations.items()}
    return story, spans


def run_arm(arm, trial, folder, assets, paths):
    device = arm == "device"
    cfg = settings()
    options = contracts.Montage(
        style="friends",
        target_seconds=trial["seconds"],
        tracks=[],
        full_hd=False,
        phone_copy=False,
        model=trial["model"] if device else None,
        review=device,
        mastered=device,
        full_review=device,
        story_mode="story" if device else "classic",
        title_style="off",
        cut_style="auto" if device else "off",
    )
    original = cfg.edit_mode
    cfg.edit_mode = "on_device" if device else "local_edit"
    start = time.monotonic()

    def progress(stage, *_):
        print(arm, round(time.monotonic() - start, 1), stage, flush=True)

    try:
        with TemporaryDirectory(dir=folder) as temp, resources() as peak:
            root = Path(temp)
            story, spans = plan_movie(device, options, assets, paths, root, progress)
            seconds = contracts.validate_plan(story, assets, cfg.max_output_seconds)
            planned = time.monotonic()
            movie, duration = film.render_film(story, paths, assets, root, progress)
            end = time.monotonic()
            review = root / "picture-review.json"
            row = {
                "arm": arm,
                "trial": contracts.canonical_hash(trial),
                "plan": story.model_dump(mode="json"),
                "speech_intervals": spans,
                "planned_s": seconds,
                "actual_s": duration,
                "planning_s": round(planned - start, 2),
                "render_s": round(end - planned, 2),
                "elapsed_s": round(end - start, 2),
                "peak_rss_mib": peak["rss_mib"],
                "review": json.loads(review.read_bytes()) if review.exists() else None,
            }
            with movie.open("rb") as f:
                row["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
            movie.replace(folder / f"{arm}.mp4")
            save(folder / f"{arm}.json", row)
            progress(f"Ready, {duration:.2f} s")
    finally:
        cfg.edit_mode = original


def compare(source, out, *, count=10, seconds=60, model="4b", arms=ARMS):
    source, out = source.resolve(strict=True), out.resolve()
    if not source.is_dir() or out.is_relative_to(source) or source.is_relative_to(out):
        raise ValueError("Use separate source and output folders")
    if not 1 <= seconds <= min(3600, settings().max_output_seconds):
        raise ValueError("Invalid target duration")
    total, assets, paths = inventory(source, count)
    out.mkdir(parents=True, exist_ok=True)
    lab = settings().local_models_dir.resolve()
    trial = {
        "protocol": 1,
        "available": total,
        "assets": assets,
        "seconds": seconds,
        "model": model,
        "audio_models": acoustics.available(lab),
        "visual_model": (lab / "dinov2-small.onnx").is_file(),
    }
    manifest = out / "trial.json"
    if manifest.exists() and json.loads(manifest.read_bytes()) != trial:
        raise ValueError("New input or different settings. Use a fresh output directory")
    save(manifest, trial)
    print("Selected", len(paths), "of", total, "recordings", flush=True)
    for arm in arms:
        result = out / f"{arm}.json"
        movie = out / f"{arm}.mp4"
        if result.exists() or movie.exists():
            if not (result.exists() and movie.exists()):
                raise ValueError("Incomplete prior run. Choose a new output directory")
            saved = json.loads(result.read_bytes())
            with movie.open("rb") as f:
                if (
                    saved["trial"] != contracts.canonical_hash(trial)
                    or saved["sha256"] != hashlib.file_digest(f, "sha256").hexdigest()
                ):
                    raise ValueError("Existing output does not match the trial")
            print("Already completed", arm, flush=True)
            continue
        if arm == "device" and not offline_runtime.ready(lab):
            raise ValueError("Install the on-device runtime before running the AI comparison")
        run_arm(arm, trial, out, assets, paths)


def main():
    local_tools()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--count", type=int, default=10, help="Evenly spaced full videos, 0 for all")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--model", choices=("2b", "4b", "8b"), default="4b")
    parser.add_argument("--arm", choices=ARMS)
    args = parser.parse_args()
    compare(
        args.source,
        args.out,
        count=args.count,
        seconds=args.seconds,
        model=args.model,
        arms=[args.arm] if args.arm else ARMS,
    )


if __name__ == "__main__":
    main()
