"""FFmpeg commands are compiled from validated presets, never from model text."""

import json
import os
import subprocess
import time
from pathlib import Path

from .config import settings
from .contracts import StoryPlan

FORMATS = "mov,matroska,webm,avi,mp3,wav,flac,ogg,mpeg,mpegts"

# Keep only the selected picture and sound. MOV timecode can otherwise be
# recreated as a data stream by the MP4 muxer, even with explicit stream maps.
_MP4_PRIVACY = ["-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1", "-write_tmcd", "0"]


def run(args: list[str], timeout: int = 900, *, env=None, cwd=None):
    control = os.getenv("VMERGER_RUN_DIR")
    with subprocess.Popen(
        args,
        env=env,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as result:
        expires = time.monotonic() + timeout
        try:
            while True:
                try:
                    output, _ = result.communicate(timeout=0.5 if control else timeout)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= expires:
                        raise TimeoutError("Media operation timed out") from None
                    if control and (Path(control) / "cancel").exists():
                        raise ValueError("Cancelled") from None
        finally:
            if result.poll() is None:
                result.kill()
                result.communicate()
    if result.returncode:
        # FFmpeg diagnostics can contain paths and metadata; keep them out of API errors.
        raise ValueError(f"Media command failed ({Path(args[0]).stem}, exit {result.returncode})")
    return output


def probe(path: Path, *, export=False) -> dict:
    data = json.loads(
        run(
            [
                settings().ffprobe_bin,
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                FORMATS,
                # Do not collect embedded tags, filenames or camera location data.
                "-show_entries",
                "format=duration:stream=codec_type,width,height:stream_disposition=attached_pic",
                "-of",
                "json",
                str(path),
            ],
            30,
        )
    )
    # Album artwork is reported as a video stream even in an MP3.
    video = next(
        (
            x
            for x in data["streams"]
            if x["codec_type"] == "video" and not x.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = next((x for x in data["streams"] if x["codec_type"] == "audio"), None)
    duration = float(data["format"].get("duration", 0))
    limit = settings().max_output_seconds + 0.25 if export else settings().max_asset_seconds
    if not 0 < duration:
        raise ValueError("Could not read the recording length. Check the file or convert it to MP4.")
    if duration > limit:
        kind = "Export" if export else "Source"
        raise ValueError(f"{kind} is {duration:.1f} seconds long. The limit is {limit:g} seconds.")
    if not video and not audio:
        raise ValueError("No supported media streams")
    if video and (video["width"] > 7680 or video["height"] > 4320):
        raise ValueError(f"Video is {video['width']} × {video['height']}. Maximum size is 7680 × 4320.")
    return {
        "duration_us": round(duration * 1_000_000),
        "width": video["width"] if video else None,
        "height": video["height"] if video else None,
        "has_audio": bool(audio),
        "kind": "video" if video else "audio",
    }


def command(*, decoder_threads: int = 2) -> list[str]:
    return [
        settings().ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-threads",
        str(decoder_threads),
    ]


def _seek_input(source: Path, start: float) -> tuple[list[str], float]:
    # AVCHD transport streams may seek to a non-keyframe. Decode some lead-in
    # before the cut so both streams have data at the requested timestamp.
    lead = min(start, 2.0)
    args = ["-protocol_whitelist", "file,pipe", "-format_whitelist", FORMATS]
    if start > lead:
        args += ["-ss", str(start - lead)]
    return args + ["-i", str(source)], lead


def camera_poster(source: Path):
    """Decode a small local preview of an AVCHD transport stream."""
    data = run(
        command()
        + [
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            "mpegts",
            "-i",
            str(source),
            "-map",
            "0:V:0",
            "-frames:v",
            "1",
            "-vf",
            "bwdif=mode=send_frame:deint=interlaced,scale=960:540:force_original_aspect_ratio=decrease",
            "-map_metadata",
            "-1",
            "-threads",
            "1",
            "-q:v",
            "4",
            "-c:v",
            "mjpeg",
            "-f",
            "image2pipe",
            "pipe:1",
        ],
        timeout=12,
    )
    if not data.startswith(b"\xff\xd8") or len(data) > 1024 * 1024:
        raise ValueError("No camera preview available")
    return data


def proxy(source: Path, target: Path):
    run(
        command()
        + [
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            FORMATS,
            "-i",
            str(source),
            "-map",
            "0:V:0",
            "-map",
            "0:a:0?",
            "-vf",
            "bwdif=mode=send_frame:deint=interlaced,fps=2,scale=320:-2",
            "-c:v",
            "libx264",
            "-b:v",
            "100k",
            "-maxrate",
            "120k",
            "-bufsize",
            "240k",
            "-c:a",
            "aac",
            "-ac",
            "1",
            "-b:a",
            "24k",
            *_MP4_PRIVACY,
            "-movflags",
            "+faststart",
            str(target),
        ]
    )
    if target.stat().st_size > 14 * 1024 * 1024:
        raise ValueError("Analysis proxy exceeds inline provider limit")


EFFECTS = {
    "none": "null",
    "warm": "colorbalance=rs=0.04:bs=-0.03",
    "monochrome": "hue=s=0",
    "night": "hqdn3d=2:1.5:3:2,eq=gamma=1.6:gamma_weight=0.8:saturation=1.025",
    "fade": "fade=t=in:st=0:d=0.2",
}


def sample_sources(directory: Path):
    paths = []
    for label, color, tone in [("A", "red", 220), ("B", "lime", 0), ("C", "blue", 880), ("D", "yellow", 440)]:
        path = directory / f"{label} - {'green' if label == 'B' else color}.mp4"
        args = command() + ["-f", "lavfi", "-i", f"color=c={color}:s=640x360:r=30:d=4"]
        if tone:
            args += [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={tone}:sample_rate=48000:duration=4",
                "-c:a",
                "aac",
            ]
        run(args + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", "4", str(path)])
        paths.append(path)
    return paths


def sample_frames(source: Path, duration: float, count: int):
    """Bounded JPEG samples with source timestamps; never claim audio support."""
    if not 0 < duration <= settings().max_asset_seconds or not 2 <= count <= 24:
        raise ValueError("Invalid frame sampling budget")
    for i in range(count):
        timestamp = duration * (i + 0.5) / count
        inputs, lead = _seek_input(source, timestamp)
        jpeg = run(
            command()
            + inputs
            + [
                "-ss",
                str(lead),
                "-frames:v",
                "1",
                "-vf",
                "bwdif=mode=send_frame:deint=interlaced,scale=512:512:force_original_aspect_ratio=decrease",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-q:v",
                "5",
                "pipe:1",
            ],
            timeout=30,
        )
        if not jpeg or len(jpeg) > 1024 * 1024:
            raise ValueError("Frame sample is missing or too large")
        yield timestamp, jpeg


def render(
    plan: StoryPlan, paths: dict[str, Path], assets: dict, directory: Path, progress=None
) -> tuple[Path, float]:
    if plan.montage:
        from .film import render_film

        return render_film(plan, paths, assets, directory, progress)
    parts = []
    for i, clip in enumerate(plan.clips):
        source = paths[str(clip.asset_id)]
        output = directory / f"part-{i:03}.mp4"
        duration = clip.end - clip.start
        inputs, lead = _seek_input(source, clip.start)
        args = command() + inputs
        has_audio = assets[str(clip.asset_id)]["metadata"].get("has_audio", False)
        if not has_audio:
            args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        args += [
            "-t",
            str(duration),
            "-map",
            "0:V:0",
            "-map",
            "0:a:0" if has_audio else "1:a:0",
            "-vf",
            f"trim=start={lead},setpts=PTS-{lead}/TB,"
            "bwdif=mode=send_field:deint=interlaced,fps=30:start_time=0,"
            "scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            "pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1," + EFFECTS[clip.effect],
            "-af",
            f"aresample=48000:first_pts=0,atrim=start={lead},asetpts=PTS-{lead}/TB,apad",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-ar",
            "48000",
            *_MP4_PRIVACY,
            str(output),
        ]
        run(args)
        parts.append(output)
        if progress:
            progress(f"Encoded clip {i + 1} of {len(plan.clips)}", 0.2 + 0.5 * (i + 1) / len(plan.clips))
    listing = directory / "concat.txt"
    # Only generated basenames enter the concat manifest; user filenames never reach it.
    listing.write_text("\n".join(f"file '{p.name}'" for p in parts), encoding="utf-8")
    joined = directory / "joined.mp4"
    run(command() + ["-f", "concat", "-safe", "1", "-i", str(listing), "-c", "copy", str(joined)])
    output = directory / "output.mp4"
    if plan.music_asset_id:
        run(
            command()
            + [
                "-i",
                str(joined),
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                FORMATS,
                "-stream_loop",
                "-1",
                "-i",
                str(paths[str(plan.music_asset_id)]),
                "-filter_complex",
                f"[1:a]volume={plan.music_gain}[music];"
                "[0:a][music]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]",
                "-map",
                "0:v:0",
                "-map",
                "[a]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                *_MP4_PRIVACY,
                "-movflags",
                "+faststart",
                str(output),
            ]
        )
    else:
        run(command() + ["-i", str(joined), "-c", "copy", "-movflags", "+faststart", str(output)])
    if progress:
        progress("Checking video and sound", 0.8)
    # Complete decode catches corruption beyond the header. Publication follows this check.
    run(command() + ["-xerror", "-i", str(output), "-f", "null", "-"])
    info = probe(output, export=True)
    expected = sum(c.end - c.start for c in plan.clips)
    actual = info["duration_us"] / 1_000_000
    if abs(actual - expected) > max(0.25, len(plan.clips) / 30 + 0.1):
        raise ValueError("Rendered duration differs from validated plan")
    return output, actual
