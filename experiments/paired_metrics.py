"""Verify exported footage and measure a matched pair without grading its story."""

import argparse
import csv
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from vmerger import contracts, media, montage, signals
from vmerger.config import settings

from .pairs import ARMS, local_tools, save


def overlaps(ranges):
    """Total reused seconds, including multiple visits to a nested interval."""
    total = 0.0
    for parts in ranges.values():
        frontier = 0
        for start, end in sorted(parts):
            total += max(0, min(frontier, end) - start)
            frontier = max(frontier, end)
    return total


def cut_metrics(story, timings, available):
    ranges = defaultdict(list)
    screen = Counter()
    lengths = []
    alerts = []
    elapsed = 0
    heard = 0
    previous = None

    def inside(clip, t):
        return any(a + 0.2 < t < b - 0.2 for a, b in timings.get(str(clip.asset_id), ()))

    for clip in story.clips:
        key = str(clip.asset_id)
        length = clip.end - clip.start
        lengths.append(length)
        ranges[key].append((clip.start, clip.end))
        screen[key] += length
        # A low risk count can also mean the editor excluded most speech.
        cursor = clip.start
        for a, b in sorted(timings.get(key, ())):
            heard += max(0, min(clip.end, b) - max(cursor, a))
            cursor = max(cursor, b)
        for v in clip.cutaways:
            owner = str(v.asset_id or clip.asset_id)
            ranges[owner].append((v.start, v.start + v.seconds))
            screen[key] -= v.seconds
            screen[owner] += v.seconds
        if previous is not None:
            continuous = previous.asset_id == clip.asset_id and abs(previous.end - clip.start) <= 0.001
            if not continuous and (inside(previous, previous.end) or inside(clip, clip.start)):
                alerts.append(round(elapsed * 30) / 30)
        previous = clip
        elapsed += length
    joins = len(lengths) - 1
    speech_available = bool(joins and any(timings.values()))
    return {
        "clips": len(lengths),
        "joins": joins,
        "sources": len(ranges),
        "coverage_pct": round(100 * len(ranges) / available, 1),
        "largest_source_pct": round(100 * max(screen.values()) / elapsed, 1),
        "median_clip_s": round(statistics.median(lengths), 2),
        "reuse_s": round(overlaps(ranges), 6),
        "inserts": sum(len(c.cutaways) for c in story.clips),
        "speech_s": round(heard, 2) if any(timings.values()) else None,
        "speech_risk": len(alerts) if speech_available else None,
        "speech_risk_pct": round(100 * len(alerts) / joins, 1) if speech_available else None,
        "listen_s": [round(t, 3) for t in alerts],
    }


def long_runs(flags, hz, minimum=1):
    results = []
    start = None
    for i, flag in enumerate([*flags, False]):
        if flag and start is None:
            start = i
        if not flag and start is not None:
            if i - start >= hz * minimum:
                results.append({"at": start / hz, "duration": (i - start) / hz})
            start = None
    return results


def recording_overlap(story, assets, dark):
    """Match the renderer's REC overlay to the same 5 Hz grid as the dark spans."""
    cursor = 0.0
    coverage = []
    for clip in story.clips:
        start = cursor
        cursor += clip.end - clip.start
        if clip.focus == "recording" and not clip.cutaways and assets[str(clip.asset_id)]["has_audio"]:
            coverage.append((round(start * 5), round(cursor * 5)))
    ticks = 0
    for span in dark:
        first = round(5 * span["at"])
        last = first + round(5 * span["duration"])
        n = sum(max(0, min(b, last) - max(a, first)) for a, b in coverage)
        span["recording_s"] = n / 5
        ticks += n
    return ticks / 5


def signal_check(path, *, pictures=None):
    """Decode both tracks fully. Flag sustained darkness or quiet for human review."""
    with TemporaryDirectory(dir=path.parent) as temp:
        pcm = Path(temp) / "levels.pcm"
        gray = media.run(
            media.command()
            + [
                "-xerror",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(path),
                "-map",
                "0:v:0",
                "-vf",
                "fps=5,scale=64:36:flags=area,format=gray",
                "-threads",
                "1",
                "-f",
                "rawvideo",
                "pipe:1",
                "-map",
                "0:a:0",
                "-ac",
                "1",
                "-ar",
                "8000",
                "-f",
                "s16le",
                str(pcm),
            ],
            timeout=1800,
        )
        audio = pcm.read_bytes()
        if not gray or not audio:
            raise ValueError("Empty decoded stream")
        levels = signals.power(audio[: len(audio) // 1600 * 1600], 800)
        size = 64 * 36
        dark = long_runs(
            (sum(x < 20 for x in gray[i : i + size]) >= 0.9 * size for i in range(0, len(gray), size)), 5
        )
        quiet = long_runs((x < -50 for x in levels), 10)
        return {
            **(pictures(gray) if pictures else {}),
            "dark_s": round(sum(r["duration"] for r in dark), 1),
            "quiet_s": round(sum(r["duration"] for r in quiet), 1),
            "dark": dark,
            "quiet": quiet,
        }


def inspect_movie(path, expected, target, *, pictures=None):
    # Read the streams separately. Container duration alone can conceal a truncated track.
    meta = json.loads(
        media.run(
            [
                settings().ffprobe_bin,
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-show_entries",
                "stream=codec_type,codec_name,duration,width,height,avg_frame_rate,nb_frames,channels,sample_rate",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    (video,) = [s for s in meta["streams"] if s["codec_type"] == "video"]
    (audio,) = [s for s in meta["streams"] if s["codec_type"] == "audio"]
    observations = signal_check(path, pictures=pictures)
    correct = (
        (video["codec_name"], video["width"], video["height"]) == ("h264", 1280, 720)
        and Fraction(video["avg_frame_rate"]) == 30
        and (audio["codec_name"], audio["channels"], int(audio["sample_rate"])) == ("aac", 2, 48000)
    )
    duration = float(video["duration"])
    frames_off = abs(int(video["nb_frames"]) - round(expected * 30))
    stream_gap = abs(float(audio["duration"]) - duration)
    return {
        "decode_ok": True,
        **observations,
        "profile_ok": correct,
        "frames_error": frames_off,
        "stream_delta_ms": round(stream_gap * 1000, 2),
        "video_s": round(duration, 3),
        "target_error_s": round(abs(duration - target), 6),
        "duration_ok": abs(duration - expected) <= 1 / 30 + 0.000001
        and frames_off <= 1
        and stream_gap <= 0.100001,
        "file_mib": round(path.stat().st_size / 2**20, 2),
    }


def audit(folder):
    trial = json.loads((folder / "trial.json").read_bytes())
    records = {arm: json.loads((folder / f"{arm}.json").read_bytes()) for arm in ARMS}
    assets = trial["assets"]
    timings = records["device"]["speech_intervals"]
    if set(timings) != set(assets):
        raise ValueError("Both arms require speech observations from the same input sample")
    rows = []
    for arm, record in records.items():
        if record["trial"] != contracts.canonical_hash(trial) or record["arm"] != arm:
            raise ValueError("Mismatched paired run")
        path = folder / f"{arm}.mp4"
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != record["sha256"]:
                raise ValueError("The export has changed since rendering")
        story = contracts.StoryPlan.model_validate(record["plan"])
        opts = story.montage
        if (
            not opts
            or (opts.style, opts.target_seconds, opts.full_hd, opts.tracks, opts.title_style)
            != ("friends", trial["seconds"], False, [], "off")
            or opts.mastered != (arm == "device")
        ):
            raise ValueError("Output settings differ from the benchmark protocol")
        planned = contracts.validate_plan(story, assets, 3600)
        video = inspect_movie(path, planned, trial["seconds"])
        video["dark_recording_s"] = recording_overlap(story, assets, video["dark"])
        cuts = cut_metrics(story, timings, len(assets))
        integrity = video["profile_ok"] and video["duration_ok"] and cuts["reuse_s"] <= 0.001
        review = record.get("review")
        rows.append(
            {
                "dataset": folder.name,
                "output_sha256": record["sha256"],
                "arm": arm,
                "model": opts.model,
                "assets": len(assets),
                "available": trial["available"],
                "input_s": round(sum(a["duration_us"] for a in assets.values()) / 1e6, 3),
                "target_s": trial["seconds"],
                "integrity_ok": integrity,
                "target_ok": video["target_error_s"] <= 1,
                "summary": montage.timeline_summary(story.clips, opts.style),
                **video,
                **cuts,
                **{key: record[key] for key in ("planning_s", "render_s", "elapsed_s", "peak_rss_mib")},
                "wall_per_output_s": round(record["elapsed_s"] / video["video_s"], 2),
                "privacy_flags": review["warnings"] if review else None,
                "reviewed_frames": review["frames"] if review else None,
                "audio_checks": review.get("listen", []) if review else None,
                "picture_checks": review.get("check", []) if review else None,
            }
        )
    return rows


def write_metrics(root, rows):
    save(root / "metrics.json", rows)
    columns = [k for k in rows[0] if not any(isinstance(row[k], (dict, list)) for row in rows)]
    with (root / "metrics.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main():
    local_tools()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    folders = sorted(p.parent for p in args.root.glob("*/trial.json"))
    if not folders:
        parser.error("No trial folders")
    rows = [row for folder in folders for row in audit(folder)]
    write_metrics(args.root, rows)
    for row in rows:
        print(
            row["dataset"],
            row["arm"],
            row["summary"],
            "integrity",
            row["integrity_ok"],
            "target",
            row["target_ok"],
            "speech risk",
            row["speech_risk"],
            "/",
            row["joins"],
        )
    if not all(row["integrity_ok"] and row["target_ok"] for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
