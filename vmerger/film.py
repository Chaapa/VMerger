"""Frame-aligned picture cuts, sample-aligned location audio and a ducked score."""

from array import array
from pathlib import Path
from shutil import copyfileobj

from . import cards, continuity, dialogue, media, mix_review, offline_runtime, postflight
from .config import settings
from .contracts import StoryPlan

RATE = 48000
RAW = ["-f", "s16le", "-ar", str(RATE), "-ac", "2"]
SAFE_INPUT = ["-protocol_whitelist", "file,pipe", "-format_whitelist", media.FORMATS]


def _encoder(fps):
    # Probe the actual device once per full-resolution job. An encoder listed by FFmpeg
    # can still be unavailable on this machine or with the installed driver.
    if fps == 50:
        hardware = [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p5",
            "-tune",
            "hq",
            "-profile:v",
            "high",
            "-rc",
            "vbr",
            "-b:v",
            "0",
            "-cq",
            "18",
            "-maxrate",
            "32M",
            "-bufsize",
            "48M",
            "-bf",
            "3",
        ]
        try:
            media.run(
                media.command()
                + ["-f", "lavfi", "-i", "color=s=1920x1080:r=50:d=0.1", *hardware, "-f", "null", "-"],
                20,
            )
            return hardware
        except ValueError as exc:
            if str(exc) == "Cancelled":
                raise
    return ["-c:v", "libx264", "-threads", "5", "-preset", "veryfast", "-crf", "20"]


def _viewfinder(directory, seconds):
    """A fixed recording indicator for dialogue captured with a nearly covered lens."""
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Rec,Consolas,54,&H00F3F8FC,&H00FFFFFF,&H60080808,&H99181010,-1,0,0,0,100,100,2,0,1,1.8,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def clock(tenth):
        return f"0:{tenth // 600:02}:{tenth // 10 % 60:02}.{tenth % 10}0"

    with (directory / "rec.ass").open("w", encoding="utf-8") as file:
        file.write(header)
        for i in range(round(seconds * 10) + 1):
            prefix = f"Dialogue: 0,{clock(i)},{clock(i + 1)},Rec,,0,0,0,,"
            print(prefix + r"{\pos(1645,108)}" + "0" + clock(i)[:-1], file=file)
            print(prefix + r"{\pos(223,108)}REC", file=file)
            if i % 10 < 7:
                print(prefix + r"{\pos(132,106)\1c&H4545FF&\fs65}●", file=file)


def _part(
    source,
    target,
    pcm,
    clip,
    has_audio,
    fps,
    frames,
    opening,
    closing,
    has_score,
    encoder,
    *,
    clean_voice=False,
    stabilize=False,
    title_style="off",
    place_number=0,
    paths=None,
    repair=None,
):
    recording = clip.focus == "recording" and has_audio
    caption = cards.draw(target.parent / "card.ass", clip, frames / fps, title_style, place_number)
    if recording or caption:
        source, target, pcm = source.resolve(), target.resolve(), pcm.resolve()
    width, height = (1920, 1080) if fps == 50 else (1280, 720)
    inputs, lead = media._seek_input(source, clip.start)
    seconds = frames / fps
    samples = frames * RATE // fps
    vf = (
        f"trim=start={lead},setpts=PTS-{lead}/TB,"
        f"bwdif=mode=send_field:deint=interlaced,fps={fps}:start_time=0,"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,"
        f"tpad=stop_mode=clone:stop_duration=0.35,trim=end_frame={frames},"
        f"eq=contrast=1.025:gamma=1.025:saturation=1.07,{media.EFFECTS[clip.effect]}"
    )
    if clip.edit == "detail" and not recording:
        vf += f",crop=trunc(iw*.90/2)*2:trunc(ih*.90/2)*2,scale={width}:{height},setsar=1"
    if (stabilize or repair == "shake") and not recording:
        vf += ",deshake=rx=16:ry=16:edge=mirror"
    if repair == "dark":
        vf += ",hqdn3d=2:1.5:3:2,eq=gamma=1.48:gamma_weight=0.82"
    if repair == "static":
        vf += (
            f",scale={width * 2}:{height * 2},zoompan=z='1+0.052*on/{frames}':"
            f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={width}x{height}:fps={fps},setsar=1"
        )
    fade = min(seconds / 4, 0.22)
    fades = ",ass=card.ass" if caption else ""
    if opening:
        fades += f",fade=in:d={fade}"
    if closing:
        fades += f",fade=out:st={seconds - fade}:d={fade}"
    video = ["-map", "0:V:0", "-an", "-vf", vf + fades]
    if clip.cutaways:
        # Seek each replacement independently. All dialogue still comes from 0:a:0.
        graph = f"[0:V:0]{vf}[base0];"
        for i, view in enumerate(clip.cutaways, 1):
            donor = paths[str(view.asset_id)].resolve() if view.asset_id else source
            other, skip = media._seek_input(donor, view.start)
            inputs += ["-threads", "2", "-t", str(skip + view.seconds + 0.35), *other]
            at = round(view.offset * fps)
            stop = min(frames, round((view.offset + view.seconds) * fps))
            # fps sets one time-base tick per frame. Use the insert's timestamps and EOF
            # for both boundaries, since older overlays count n from the first shared frame.
            graph += (
                f"[{i}:V:0]trim=start={skip},setpts=PTS-STARTPTS,"
                f"bwdif=mode=send_field:deint=interlaced,fps={fps}:start_time=0,"
                f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,"
                f"eq=contrast=1.025:gamma=1.025:saturation=1.07,{media.EFFECTS[clip.effect]},"
                f"tpad=stop_mode=clone:stop_duration=0.35,trim=end_frame={stop - at},"
                f"setpts=PTS+{at}[insert{i}];"
                f"[base{i - 1}][insert{i}]overlay=eof_action=pass"
            )
            graph += f"[base{i}];" if i < len(clip.cutaways) else f"{fades}[composite]"
        video = ["-filter_complex_threads", "2", "-filter_complex", graph, "-map", "[composite]", "-an"]
    elif recording:
        _viewfinder(target.parent, seconds)
        graph = (
            f"[0:V:0]{vf}{fades},ass=rec.ass[picture];"
            f"[0:a:0]aresample={RATE}:first_pts=0,atrim=start={lead}:duration={seconds},asetpts=PTS-STARTPTS,"
            f"aformat=channel_layouts=mono,highpass=f=95,showwaves=s={width // 4}x{height // 8}:"
            f"mode=cline:rate={fps}:colors=0xFFDE80:scale=sqrt:draw=full,"
            f"format=rgba,colorkey=0x000000:0.1:0.05,scale={width // 2}:{height // 8}[wave];"
            "[picture][wave]overlay=x=(W-w)/2:y=H*0.8:eof_action=pass[recording]"
        )
        video = ["-filter_complex_threads", "2", "-filter_complex", graph, "-map", "[recording]", "-an"]
    args = media.command() + [
        "-t",
        str(lead + seconds + 0.35),
        *inputs,
        *video,
        *encoder,
        "-g",
        str(2 * fps),
        "-video_track_timescale",
        str(1000 * fps),
        *media._MP4_PRIVACY,
        str(target),
    ]
    if has_audio:
        # Keep speech near the foreground. Attenuate scenery only when music is present.
        gain = {"scenery": 0.18, "music": 0.025}.get(clip.focus, 1.0) if has_score else 1.0
        cleaning = (
            "afftdn=nr=8:nf=-38:tn=1," if clean_voice and clip.focus in ("dialogue", "recording") else ""
        )
        af = (
            f"aresample={RATE}:first_pts=0,atrim=start={lead}:duration={seconds},asetpts=PTS-STARTPTS,"
            f"highpass=f=75,{cleaning}dynaudnorm=f=150:g=7:p=0.85:m=6:r=0.13:b=1,volume={gain},"
            f"apad=whole_len={samples},atrim=end_sample={samples},"
            f"afade=in:d=0.035,afade=out:st={seconds - 0.065}:d=0.065"
        )
        args += ["-map", "0:a:0", "-vn", "-af", af, *RAW, str(pcm)]
    if recording or caption:
        media.run(args, cwd=target.parent)
    else:
        media.run(args)
    if not has_audio:
        with pcm.open("wb") as stream:
            stream.truncate(samples * 4)
    if pcm.stat().st_size != samples * 4:
        raise ValueError("Unexpected location audio length")


def _level_cue(path, directory):
    """Measure integrated loudness on the chosen excerpt, then apply one gain to preserve dynamics."""
    import math

    values = media.run(
        media.command()
        + [
            *RAW,
            "-i",
            str(path),
            "-af",
            "ebur128=metadata=1,ametadata=mode=print:key=lavfi.r128.I:file=-",
            "-f",
            "null",
            "-",
        ]
    )
    line = next((x for x in reversed(values.splitlines()) if x.startswith(b"lavfi.r128.I=")), None)
    if not line:
        return
    loudness = float(line.split(b"=")[1])
    if not math.isfinite(loudness) or loudness < -44:
        return
    change = max(-8, min(6, -15.5 - loudness))
    if abs(change) < 0.35:
        return
    dest = directory / "balanced.pcm"
    media.run(
        media.command()
        + [
            *RAW,
            "-i",
            str(path),
            "-af",
            f"volume={change:.3f}dB,alimiter=limit=0.93:level=false:latency=true",
            *RAW,
            str(dest),
        ]
    )
    if dest.stat().st_size == path.stat().st_size:
        dest.replace(path)


def _score(cues, paths, assets, directory, starts=None, *, balance=False):
    """Continue returning tracks at their previous position. Blend only the overlap in memory."""
    bed = directory / "music.pcm"
    cue = directory / "cue.pcm"
    cursors = {}
    with bed.open("w+b") as output:
        for index, (at, key) in enumerate(cues[:-1]):
            length = cues[index + 1][0] - at
            overlap = min(RATE, at, length // 2)
            offset = (starts or {}).get(at, cursors.get(key, 0))
            duration = assets[key]["duration_us"] / 1e6
            count = length + overlap
            # A song can finish inside the final fade by less than a second.
            # Let the pad cover the tail instead of restarting its intro.
            tail = offset + count - round(duration * RATE)
            fade_end = index == len(cues) - 2 and 0 < tail <= min(RATE, length // 4)
            loop = [] if fade_end else ["-stream_loop", "-1"]
            media.run(
                media.command()
                + [
                    *SAFE_INPUT,
                    *loop,
                    "-i",
                    str(paths[key]),
                    "-map",
                    "0:a:0",
                    "-vn",
                    "-af",
                    f"aresample={RATE},atrim=start_sample={offset}:end_sample={offset + count},"
                    f"asetpts=PTS-STARTPTS,apad=whole_len={count},atrim=end_sample={count}",
                    *RAW,
                    str(cue),
                ]
            )
            cursors[key] = (offset + count) % max(1, round(duration * RATE))
            if cue.stat().st_size != count * 4:
                raise ValueError("Unexpected music length")
            if balance:
                _level_cue(cue, directory)
            with cue.open("rb") as stream:
                if overlap:
                    output.seek((at - overlap) * 4)
                    before = array("h", output.read(overlap * 4))
                    after = array("h", stream.read(overlap * 4))
                    for i, sample in enumerate(after):
                        before[i] += round((sample - before[i]) * (i // 2) / overlap)
                    output.seek((at - overlap) * 4)
                    output.write(before)
                copyfileobj(stream, output)
    return bed


def _check(output, expected, plan=None):
    info = media.probe(output, export=True)
    actual = info["duration_us"] / 1e6
    if not info["has_audio"] or info["kind"] != "video" or abs(actual - expected) > 0.1:
        raise ValueError("Export does not match the planned video and sound")
    args = media.command() + [
        "-xerror",
        "-reinit_filter",
        "0",
        "-i",
        str(output),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-f",
        "null",
        "-",
    ]
    inspect = plan and plan.montage.mastered
    if inspect:
        args += [
            "-map",
            "0:v:0",
            "-an",
            "-vf",
            "fps=4,scale=64:36,format=gray",
            "-frames:v",
            str(round(expected * 4) + 1),
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    frames = media.run(args, 1800)
    if inspect and (times := continuity.picture_warnings(plan, frames)):
        with (output.parent / "mix-review.txt").open("a", encoding="ascii") as f:
            f.write(" Check dark or rotated footage at " + ", ".join(times) + ".")
    return output, actual


def _credits(plan):
    return ["-metadata", "description=" + plan.montage.credits] if plan.montage.credits else []


def render_film(plan: StoryPlan, paths: dict, assets: dict, directory: Path, progress=None):
    fps = 50 if plan.montage.full_hd else 30
    playlist = plan.soundtrack() if plan.music_gain else []
    encoder = _encoder(fps)
    directed = any(clip.cue is not None for clip in plan.clips)
    lines, chapters, cues = [], [], []
    starts = {}
    location, pcm = directory / "location.pcm", directory / "take.pcm"
    elapsed = 0.0
    frames = 0
    places = 0
    recipes = []

    def fade_before(clip):
        return (bool(clip.chapter) and not clip.continuous) or clip.dip

    with location.open("wb") as stream:
        for i, clip in enumerate(plan.clips):
            key = str(clip.asset_id)
            last = i == len(plan.clips) - 1
            if not i or clip.chapter:
                if playlist and directed and (not i or clip.cue):
                    key_for_chapter = playlist[(clip.cue or 1) - 1]
                    if not cues or cues[-1][1] != key_for_chapter or clip.music_start:
                        cues.append((frames * RATE // fps, key_for_chapter))
                        if clip.music_start:
                            starts[frames * RATE // fps] = round(clip.music_start * RATE)
                elif playlist and not directed and (not i or (len(playlist) > 1 and len(chapters) % 2 == 0)):
                    cues.append((frames * RATE // fps, playlist[len(cues) % len(playlist)]))
                chapters.append((frames, clip.chapter or "Chapter 01"))
            elapsed += clip.end - clip.start
            count = round(elapsed * fps) - frames
            places += int(clip.role in ("place", "return"))
            path = directory / f"part-{i:03}.mp4"
            recipe = dict(
                source=paths[key],
                clip=clip,
                has_audio=assets[key]["metadata"].get("has_audio"),
                fps=fps,
                frames=count,
                opening=not i or fade_before(clip),
                closing=last or fade_before(plan.clips[i + 1]),
                has_score=bool(playlist),
                encoder=encoder,
                clean_voice=plan.montage.clean_voice,
                stabilize=plan.montage.stabilize,
                title_style=plan.montage.title_style,
                place_number=places,
                paths=paths,
            )
            recipes.append(recipe)
            _part(target=path, pcm=pcm, **recipe)
            lines.extend([f"file '{path.name}'", f"duration {count / fps:.6f}"])
            with pcm.open("rb") as take:
                copyfileobj(take, stream)
            frames += count
            if progress:
                progress(f"Encoded clip {i + 1} of {len(plan.clips)}", 0.2 + 0.49 * (i + 1) / len(plan.clips))
    samples = frames * RATE // fps
    audition = None
    control = None
    if plan.montage.mastered and plan.montage.full_review and settings().edit_mode == "on_device":
        folder = settings().local_models_dir.resolve()
        if offline_runtime.ready(folder):
            audition = dialogue.prepare(plan, location, folder, progress)
    listing = directory / "concat.txt"
    listing.write_text("\n".join(lines) + "\n", encoding="ascii")
    # Chapter titles are text records, never filenames or filter expressions.
    metadata = directory / "chapters.txt"
    records = [";FFMETADATA1"]
    for index, (at, title) in enumerate(chapters):
        end = chapters[index + 1][0] if index + 1 < len(chapters) else frames
        title = " ".join(title.replace("\0", "").split())
        for char in "\\;#=":
            title = title.replace(char, "\\" + char)
        records.extend(["[CHAPTER]", f"TIMEBASE=1/{fps}", f"START={at}", f"END={end}", "title=" + title])
    metadata.write_text("\n".join(records) + "\n", encoding="utf-8")
    args = media.command() + [
        "-f",
        "concat",
        "-safe",
        "1",
        "-i",
        str(listing),
        *RAW,
        "-i",
        str(location),
        "-f",
        "ffmetadata",
        "-i",
        str(metadata),
    ]
    mix = "[1:a]"
    if playlist:
        if progress:
            progress("Mixing music and location sound", 0.71)
        bed = _score(
            [*cues, (samples, None)],
            paths,
            assets,
            directory,
            starts,
            balance=plan.montage.cut_style != "off" or plan.montage.use_collection,
        )
        args += [*RAW, "-i", str(bed)]
        tail = min(2, frames / fps / 4)
        prepare, music = "", "[3:a]"
        if plan.montage.mastered:
            control = directory / "speech-gain.pcm"
            mix_review.envelope(plan, samples, control)
            args += ["-f", "f32le", "-ar", str(mix_review.HZ), "-ac", "1", "-i", str(control)]
            prepare = (
                "[4:a]aresample=48000:filter_size=4,pan=stereo|c0=c0|c1=c0,"
                "apad=whole_len={0},atrim=end_sample={0}[gain];"
                "[3:a][gain]amultiply[scored];"
            ).format(samples)
            music = "[scored]"
        mix = (
            f"{prepare}[1:a]asplit=2[location][side];"
            f"{music}volume={plan.music_gain * 3},afade=in:d={min(0.5, tail)},"
            f"afade=out:st={frames / fps - tail}:d={tail}[music];"
            "[music][side]sidechaincompress=threshold=0.025:ratio=5:attack=18:release=450[bed];"
            "[location][bed]amix=inputs=2:duration=first:normalize=0,"
        )
    mix += (
        f"alimiter=limit=0.84:level=false:latency=true,apad=whole_len={samples},atrim=end_sample={samples}[a]"
    )
    output = directory / "output.mp4"

    def encode(target, *, audio_only=False):
        if audio_only:
            media.run(
                args
                + [
                    "-filter_complex",
                    mix,
                    "-map",
                    "[a]",
                    "-vn",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "224k",
                    "-map_metadata",
                    "-1",
                    "-map_chapters",
                    "-1",
                    str(target),
                ],
                1800,
            )
            return
        media.run(
            args
            + [
                "-filter_complex",
                mix,
                "-map",
                "0:v:0",
                "-map",
                "[a]",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "224k",
                "-map_metadata",
                "2",
                "-map_metadata:s",
                "-1",
                "-map_chapters",
                "2",
                "-write_tmcd",
                "0",
                *_credits(plan),
                "-movflags",
                "+faststart",
                str(target),
            ],
            1800,
        )

    encode(output)
    listen = []
    if audition is not None:
        listen = dialogue.review(plan, *audition, folder, output, samples, control, encode, progress)
    elif playlist and plan.montage.mastered and settings().edit_mode == "on_device":
        folder = settings().local_models_dir.resolve()
        if offline_runtime.ready(folder):
            checked, missed = mix_review.listen(plan, output, frames / fps, folder, progress)
            replaced = 0
            if missed:
                if progress:
                    progress("Checking a quieter mix against the first export", 0.78)
                trial = directory / "remix.mp4"
                mix_review.envelope(plan, samples, control, retry={x[0] for x in missed})
                encode(trial)
                if mix_review.improved(trial, missed, folder):
                    trial.replace(output)
                    replaced = len(missed)
                else:
                    trial.unlink()
            (directory / "mix-review.txt").write_text(
                f"Whisper checked {checked} excerpts. Lowered music in {replaced}.", encoding="ascii"
            )
    if plan.montage.story_mode != "classic" and settings().edit_mode == "on_device":

        def redo(index, target, issue):
            _part(target=target, pcm=pcm, repair=issue, **recipes[index])

        postflight.review(
            plan,
            output,
            listing,
            frames / fps,
            redo,
            settings().local_models_dir.resolve(),
            progress,
            listen=listen,
        )
    if progress:
        progress("Checking the complete film", 0.82)
    return _check(output, frames / fps, plan)


def phone_copy(master: Path, seconds: float, plan: StoryPlan):
    output = master.with_name("phone.mp4")
    media.run(
        media.command(decoder_threads=6)
        + [
            "-i",
            str(master),
            "-t",
            str(seconds),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-vf",
            "fps=25,scale=854:480:flags=lanczos,setsar=1,format=yuv420p",
            # Colour or field-order changes between cameras can restart
            # the filter graph. Keep the output clock uniform across them.
            "-r:v",
            "25",
            "-fps_mode:v",
            "cfr",
            "-c:v",
            "libx264",
            "-threads",
            "5",
            "-preset",
            "fast",
            "-profile:v",
            "high",
            "-level:v",
            "3.1",
            "-b:v",
            "740k",
            "-maxrate",
            "1450k",
            "-bufsize",
            "2900k",
            "-g",
            "50",
            "-c:a",
            "aac",
            "-b:a",
            "112k",
            "-ac",
            "2",
            "-ar",
            "48000",
            *media._MP4_PRIVACY,
            *_credits(plan),
            "-movflags",
            "+faststart",
            str(output),
        ],
        1800,
    )
    return _check(output, seconds)
