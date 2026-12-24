"""Local media checks. No camera footage or service credentials are test fixtures."""

import json
import os
import shutil
from pathlib import Path
from uuid import uuid4

import pytest

from vmerger import media
from vmerger.config import settings
from vmerger.contracts import StoryPlan, validate_plan


def test_probe_requests_only_required_fields(tmp_path, monkeypatch):
    source = tmp_path / "camera.mov"

    def fake_probe(args, timeout):
        assert args[args.index("-show_entries") + 1] == (
            "format=duration:stream=codec_type,width,height:stream_disposition=attached_pic"
        )
        assert "-show_format" not in args and "-show_streams" not in args
        assert args[args.index("-protocol_whitelist") + 1] == "file,pipe"
        assert args[-1] == str(source)
        return b'{"streams":[{"codec_type":"audio"}],"format":{"duration":"2.75"}}'

    monkeypatch.setattr(media, "run", fake_probe)
    assert media.probe(source)["duration_us"] == 2_750_000


def test_music_with_embedded_album_art_stays_audio(tmp_path):
    if not shutil.which(settings().ffmpeg_bin) or not shutil.which(settings().ffprobe_bin):
        pytest.skip("Requires FFmpeg and ffprobe")
    track = tmp_path / "music.mp3"
    media.run(
        media.command()
        + [
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-f",
            "lavfi",
            "-i",
            "color=size=100x100:duration=0.1",
            "-map",
            "0:a",
            "-map",
            "1:v",
            "-c:v",
            "mjpeg",
            "-frames:v",
            "1",
            "-disposition:v",
            "attached_pic",
            str(track),
        ]
    )
    info = media.probe(track)
    assert info["kind"] == "audio" and info["has_audio"]
    assert info["width"] is info["height"] is None


@pytest.mark.parametrize("start", [0.0, 0.8, 8.25])
def test_camera_seek_keeps_local_input_policy(tmp_path, start):
    source = tmp_path / "День 1 (камера).MTS"
    args, lead = media._seek_input(source, start)
    assert args[:4] == ["-protocol_whitelist", "file,pipe", "-format_whitelist", media.FORMATS]
    assert args[-2:] == ["-i", str(source)]
    seek = float(args[args.index("-ss") + 1]) if "-ss" in args else 0
    assert seek >= 0 and 0 <= lead <= 2
    assert seek + lead == pytest.approx(start)


@pytest.mark.parametrize("suffix", [".MTS", ".mov"])
def test_camera_streams_start_on_time_without_source_tags(tmp_path, suffix):
    """Seek inside a GOP and verify video timestamps separately from audio duration."""
    if not shutil.which(settings().ffmpeg_bin) or not shutil.which(settings().ffprobe_bin):
        pytest.skip("Requires FFmpeg and ffprobe")
    source = tmp_path / f"Камера 1{suffix}"
    container = (
        ["-c:a", "ac3", "-f", "mpegts"]
        if suffix == ".MTS"
        else ["-c:a", "pcm_s16le", "-timecode", "01:00:00:00", "-metadata", "comment=private-fixture"]
    )
    media.run(
        media.command()
        + [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=50:duration=5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=5",
            "-vf",
            "tinterlace=mode=interleave_top",
            "-c:v",
            "libx264",
            "-x264-params",
            "tff=1:keyint=25:min-keyint=25:scenecut=0",
            *container,
            str(source),
        ]
    )
    check_camera_cut(source, tmp_path)
    if suffix == ".mov":
        proxy = tmp_path / "preview.mp4"
        media.proxy(source, proxy)
        check_public_streams(proxy)


@pytest.mark.skipif(not os.getenv("VMERGER_CAMERA_FIXTURE"), reason="Optional local camera recording")
def test_local_camera_recording(tmp_path):
    """Set VMERGER_CAMERA_FIXTURE to a local recording at least four seconds long."""
    source = Path(os.environ["VMERGER_CAMERA_FIXTURE"])
    assert source.is_file()
    check_camera_cut(source, tmp_path)


def check_camera_cut(source, tmp_path):
    info = media.probe(source)
    key = str(uuid4())
    assets = {key: {**info, "metadata": info}}
    plan = StoryPlan(
        title="Camera cuts",
        summary="",
        clips=[
            {"asset_id": key, "start": 2.24, "end": 3.24},
            {"asset_id": key, "start": 0.36, "end": 1.36},
        ],
    )
    expected = validate_plan(plan, assets, 5)
    output, _ = media.render(plan, {key: source}, assets, tmp_path)
    video, audio = check_public_streams(output)
    assert video["field_order"] == "progressive"
    assert abs(float(video["start_time"]) - float(audio["start_time"])) < 1 / 30
    assert int(video["nb_frames"]) == round(expected * 30)
    assert float(audio["duration"]) == pytest.approx(expected, abs=0.05)


def check_public_streams(output):
    data = json.loads(
        media.run(
            [
                settings().ffprobe_bin,
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                str(output),
            ]
        )
    )
    streams = data["streams"]
    assert [s["codec_type"] for s in streams] == ["video", "audio"]
    for item in [*streams, data["format"]]:
        assert not {"comment", "timecode"}.intersection(item.get("tags", {}))
    return streams


def test_phone_clock_stays_uniform_across_camera_colour_changes(tmp_path):
    from vmerger import film

    if not shutil.which(settings().ffmpeg_bin) or not shutil.which(settings().ffprobe_bin):
        pytest.skip("Requires FFmpeg and ffprobe")

    # An odd frame count before a change of video parameters can leave
    # a gap when the fps filter is reinitialized by the decoder.
    for index, (frames, colour) in enumerate([(59, "bt709"), (41, "smpte170m")]):
        media.run(
            media.command()
            + [
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=320x180:r=50",
                "-frames:v",
                str(frames),
                "-colorspace",
                colour,
                "-color_primaries",
                colour,
                "-color_trc",
                colour,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                str(tmp_path / f"c{index}.mp4"),
            ]
        )
    files = tmp_path / "join.txt"
    files.write_text("file 'c0.mp4'\nfile 'c1.mp4'\n", encoding="ascii")
    master = tmp_path / "master.mp4"
    media.run(
        media.command()
        + [
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            str(files),
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=330:sample_rate=48000:duration=2",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            str(master),
        ]
    )
    plan = StoryPlan.model_validate(
        {
            "title": "two cameras",
            "summary": "",
            "montage": {"tracks": []},
            "clips": [{"asset_id": str(uuid4()), "start": 0, "end": 2}],
        }
    )
    small, seconds = film.phone_copy(master, 2, plan)
    packets = json.loads(
        media.run(
            [
                settings().ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "packet=pts_time,duration_time",
                "-of",
                "json",
                str(small),
            ]
        )
    )["packets"]
    assert sorted(float(packet["pts_time"]) for packet in packets) == pytest.approx(
        [i / 25 for i in range(50)]
    )
    assert all(float(packet["duration_time"]) == 0.04 for packet in packets)
    assert seconds == pytest.approx(2, abs=0.01)
