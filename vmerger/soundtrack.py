"""Audition licensed tracks locally, then score continuous runs of chapters."""

import math
from array import array
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from . import media, montage, music_search, signals
from .contracts import check_music


@dataclass(frozen=True)
class Track:
    seconds: float
    energy: float
    density: float
    beat: float | None
    phase: float
    sections: tuple[tuple[float, float, float], ...] = ()
    vocals: tuple[float, ...] = ()


def _clamp(n):
    return min(1.0, max(0.0, n))


def listen(path: Path, seconds: float) -> Track:
    """Analyse bass attacks and the midrange rather than using filenames as a proxy for tempo."""
    inputs, _ = media._seek_input(path, 0)
    pcm = media.run(
        media.command()
        + inputs
        + [
            "-filter_complex",
            "[0:a:0]aresample=4000,aformat=channel_layouts=mono,asplit=2[b][m];"
            "[b]lowpass=f=190[bass];[m]highpass=f=280,lowpass=f=1750[mid];"
            "[bass][mid]join=inputs=2:channel_layout=stereo:map=0.0-FL|1.0-FR[bands]",
            "-map",
            "[bands]",
            "-vn",
            "-t",
            "600",
            "-f",
            "s16le",
            "pipe:1",
        ]
    )
    samples = array("h", pcm)
    low = signals.power(samples[::2].tobytes(), 40)
    mid = signals.power(samples[1::2].tobytes(), 40)
    beat = signals.period(low)
    if not low or max(low + mid) < -55:
        return Track(seconds, 0, 0, None, 0)
    hits = [max(0, min(18, b - max(-50, a))) for a, b in zip(low, low[2:])]
    phase = 0
    if beat:
        stride = round(100 * beat)
        # Accumulate kick strength on the grid to avoid assuming the track starts on beat one.
        onset = max(range(stride), key=lambda j: sum(hits[j::stride]))
        phase = ((onset + 2) % stride) / 100
    spikes = sum(1 for i in range(0, len(hits), 10) if max(hits[i : i + 10]) >= 5)
    pulse = _clamp(spikes * 18 / len(low))
    pace = _clamp((60 / beat - 68) / 95) if beat else pulse * 0.65
    ordered = sorted(mid)
    loud = ordered[int(0.8 * len(ordered))]
    density = sum(x > max(-52, loud - 6) for x in mid) / len(mid)
    energy = 0.40 * pulse + 0.29 * pace + 0.18 * density + 0.13 * _clamp((loud + 35) / 22)
    return Track(seconds, round(energy, 4), round(density, 4), beat, phase, _sections(low, mid, hits, loud))


def _sections(low, mid, hits, loud):
    """One-second profile and a conservative estimate of recurring energetic phrases."""
    rows = []
    for i in range(0, len(low), 100):
        bass = low[i : i + 100]
        body = mid[i : i + 100]
        openness = sum(x > max(-52, loud - 6) for x in body) / len(body)
        attacks = sum(max(hits[j : j + 10], default=0) >= 5 for j in range(i, i + 100, 10)) / 10
        level = _clamp((max(sum(body) / len(body), sum(bass) / len(bass)) - loud + 18) / 21)
        rows.append((round(0.7 * level + 0.3 * attacks, 3), round(openness, 3), attacks))
    # Compare separated eight-second phrases. A constant drone or a silent
    # introduction has neither the energy nor the contour of a hook.
    signatures = {}
    for i in range(0, len(rows) - 7, 2):
        chunk = rows[i : i + 8]
        if sum(s[0] for s in chunk) < 3.2:
            continue
        vector = []
        for band in range(3):
            values = [s[band] for s in chunk]
            mean = sum(values) / 8
            vector.extend(v - mean for v in values)
        norm = math.sqrt(math.sumprod(vector, vector))
        if norm >= 0.25:
            signatures[i] = [x / norm for x in vector]
    peaks = [0.0] * len(rows)
    for i, vector in signatures.items():
        similarity = max(
            (math.sumprod(vector, other) for j, other in signatures.items() if abs(j - i) >= 15), default=0
        )
        if similarity >= 0.72:
            for j in range(i, i + 8):
                peaks[j] = max(peaks[j], round(similarity * rows[j][0], 3))
    return tuple((energy, density, peaks[i]) for i, (energy, density, _) in enumerate(rows))


def _entry(song, clips, prior, moments=()):
    """Compare possible playback positions against the actual voice and picture timeline."""
    length = sum(c.end - c.start for c in clips)
    overlap = min(1, prior, length / 2)
    limit = min(song.seconds, len(song.sections)) - length - overlap
    if limit < 0.5 or length < 2:
        return 0
    points = []
    at = overlap
    for c in clips:
        span = c.end - c.start
        # A peak chosen by the director or a burst of motion is a better
        # place for a recurring phrase than a static cutaway.
        motion = max(
            (
                m.energy
                for m in moments
                if not m.voice
                and m.key == str(c.asset_id)
                and m.start <= c.start + 1e-6
                and m.end >= c.end - 1e-6
            ),
            default=0.5,
        )
        points.append((at, at + span, c.focus, motion))
        at += span

    def score(start):
        total = 0
        for begin, end, focus, motion in points:
            # Weight each second by its exact overlap. The downbeat may be
            # halfway through a bin or a transition into speech.
            a, b = start + begin, start + end
            for j in range(int(a), min(len(song.sections), math.ceil(b))):
                energy, density, hook = song.sections[j]
                if focus in ("recording", "dialogue"):
                    vocal = song.vocals[j] if j < len(song.vocals) else 0
                    value = -1.25 * density - 1.6 * hook - 2.4 * min(1, vocal * 6)
                else:
                    value = (
                        (0.7 * energy + 1.6 * hook) * (1.2 if focus == "music" else 1) * (0.35 + 1.3 * motion)
                    )
                total += max(0, min(j + 1, b) - max(j, a)) * value
        # Avoid a silent lead-in. Once the song has started, favour the
        # whole scene over the loudness of a single opening second.
        first = song.sections[int(start + overlap)][0]
        penalty = max(0, 0.28 - first) if clips[0].focus in ("scenery", "music") else 0
        return total / length - penalty

    # Snap to an observed kick when a reliable pulse exists. Never induce
    # a restart in order to use a highlight later in the track.
    step = song.beat or 1
    first = song.phase if song.beat else 0
    candidates = [0] + [round(first + i * step, 3) for i in range(math.floor((limit - first) / step) + 1)]
    return max(candidates, key=score)


@dataclass(frozen=True)
class Chapter:
    index: int
    length: float
    target: float
    speech: float


def chapters(story, moments):
    energy = {}
    for m in moments:
        energy.setdefault(m.chapter, []).append(m.energy)
    starts = [i for i, c in enumerate(story.clips) if i == 0 or c.chapter]
    result = []
    style = story.montage.style
    for i, start in enumerate(starts):
        clips = story.clips[start : starts[i + 1] if i + 1 < len(starts) else None]
        length = sum(c.end - c.start for c in clips)
        speech = sum(c.end - c.start for c in clips if c.focus in ("dialogue", "recording")) / length
        values = energy.get(clips[0].chapter, [0.5])
        motion = sum(values) / len(values)
        target = (
            0.18
            + 0.82 * motion
            - 0.30 * speech
            + {
                "friends": 0.04,
                "highlights": 0.22,
                "cinematic": -0.18,
                "party": 0.33,
                "vlog": -0.03,
                "memories": -0.13,
                "extended": 0,
            }[style]
        )
        if len(starts) > 1 and i == len(starts) - 1:
            target *= 0.68
        result.append(Chapter(start, length, _clamp(target), speech))
    return result


def preferred(style, brief, assets):
    style = music_search.style_for(brief) or montage.MUSIC[style]
    local = music_search.search(style, online=False)["tracks"]

    def match(a):
        name = a["original_name"].casefold()
        return (
            a["metadata"].get("genre") == style
            or music_search.style_for(name) == style
            or any(t.title.casefold() in name and t.artist.casefold() in name for t in local)
        )

    return {
        key
        for key, a in assets.items()
        if a["kind"] == "audio" and a["metadata"].get("license_confirmed") and match(a)
    }


def sequence(parts, library, preferred_ids, *, genres=None, artists=None):
    """Bounded search over adjacent chapters, different tracks and candidate change points."""
    total = sum(p.length for p in parts)
    valid = {k: t for k, t in library.items() if t.energy > 0 and t.seconds >= 1}
    if not valid:
        return []
    count = min(6, len(valid), len(parts), max(1, math.ceil(total / 150)))
    short = min(t.energy for t in valid.values())
    spread = max(0.15, max(t.energy for t in valid.values()) - short)
    target = total / count
    enough_music = sum(sorted((t.seconds for t in valid.values()), reverse=True)[:count]) >= total + count - 1

    # Compare energy relative to this library. A dense lead competes with dialogue.
    def cost(key, part):
        track = valid[key]
        level = 0.18 + 0.68 * (track.energy - short) / spread if len(valid) > 1 else track.energy
        singing = sum(min(1, v * 6) for v in track.vocals) / len(track.vocals) if track.vocals else 0
        return (
            abs(part.target - level)
            + part.speech * (0.4 * track.density + 0.9 * singing)
            - 0.45 * (key in preferred_ids)
        )

    costs = {k: [cost(k, p) * p.length for p in parts] for k in valid}
    # The number of candidate runs stays bounded even for a large music library.
    runs = []
    for start in range(len(parts)):
        moves = []
        length = 0
        for end in range(start + 1, len(parts) + 1):
            length += parts[end - 1].length
            balance = 0.42 * ((length - target) / target) ** 2

            def price(k):
                repeat = max(0, length + min(start, 1) - valid[k].seconds) / target
                restart = 0.6 if repeat and enough_music else 0
                return sum(costs[k][start:end]) / target + balance + repeat * 4.0 + restart

            moves.append((end, sorted(((price(k), k) for k in valid), key=lambda x: x[0])[:10]))
        runs.append(moves)
    states = {(0, frozenset()): (0.0, [])}
    for step in range(count):
        rest = count - step - 1
        ahead = {}
        for (start, used), (score, plan) in states.items():
            for end, choices in runs[start]:
                if len(parts) - end < rest or (not rest and end != len(parts)):
                    continue
                for extra, key in choices:
                    if key in used:
                        continue
                    if plan and genres:
                        genre = genres.get(key)
                        previous = plan[-1][1]
                        if genre and genre == genres.get(previous):
                            extra += 0.30
                        if artists and artists.get(key) and artists[key] == artists.get(previous):
                            extra += 0.12
                    state = (end, used | {key})
                    if state not in ahead or score + extra < ahead[state][0]:
                        ahead[state] = (score + extra, plan + [(parts[start].index, key)])
        states = dict(sorted(ahead.items(), key=lambda x: x[1][0])[:160])
    return min(states.values(), key=lambda x: x[0])[1]


def _run(clips, i):
    end = next((j for j in range(i + 1, len(clips)) if clips[j].cue), len(clips))
    return clips[i:end]


def _align(story, moments, library):
    """Shift a picture-only boundary inside measured source handles, preserving total time."""
    fps = 50 if story.montage.full_hd else 30
    tracks = story.soundtrack()
    at = 0
    song = None
    prior = 0.0
    for i, c in enumerate(story.clips[:-1]):
        if c.cue:
            song = library[tracks[c.cue - 1]]
            at = c.music_start + min(1, prior, sum(u.end - u.start for u in _run(story.clips, i)) / 2)
        prior += c.end - c.start
        at += c.end - c.start
        following = story.clips[i + 1]
        if (
            not song
            or not song.beat
            or following.cue
            or c.focus not in ("scenery", "music")
            or following.focus not in ("scenery", "music")
        ):
            continue
        pos = at % song.seconds
        delta = round((song.phase + round((pos - song.phase) / song.beat) * song.beat - pos) * fps) / fps
        if not delta or min(c.end - c.start + delta, following.end - following.start - delta) < 1.65:
            continue
        extend = c if delta > 0 else following
        lo = extend.start + min(delta, 0)
        hi = extend.end + max(delta, 0)
        if story.montage.mastered and any(
            (
                other is not extend
                and other.asset_id == extend.asset_id
                and other.start < hi - 1e-6
                and other.end > lo + 1e-6
            )
            or any(
                (v.asset_id or other.asset_id) == extend.asset_id
                and v.start < hi
                and v.start + v.seconds > lo
                for v in other.cutaways
            )
            for other in story.clips
        ):
            continue
        if not any(
            m.key == str(extend.asset_id) and not m.voice and m.start <= lo + 1e-6 and m.end >= hi - 1e-6
            for m in moments
        ):
            continue
        c.end = round(c.end + delta, 6)
        following.start = round(following.start + delta, 6)
        at += delta


def arrange(story, moments, assets, library, brief, *, align=True):
    check_music(list(library), assets)
    preferred_ids = preferred(story.montage.style, story.montage.music_style or brief, assets)
    if story.montage.use_collection:
        from . import musicbank

        wanted = musicbank.style(story.montage, brief)
        if not (preferred_ids & set(library)):
            preferred_ids = {
                k
                for k in library
                if assets[k]["metadata"].get("genre") in musicbank.FAMILIES.get(wanted, ())[:4]
            }
    plan = sequence(
        chapters(story, moments),
        library,
        preferred_ids,
        genres={k: assets[k]["metadata"].get("genre") for k in library}
        if story.montage.use_collection
        else None,
        artists={k: assets[k]["original_name"].partition(" — ")[0] for k in library}
        if story.montage.use_collection
        else None,
    )
    story.montage.tracks = [UUID(key) for _, key in plan]
    for c in story.clips:
        c.cue = None
        c.music_start = 0
    for index, (pos, _) in enumerate(plan, 1):
        story.clips[pos].cue = index
    for pos, key in plan:
        prior = sum(c.end - c.start for c in story.clips[:pos])
        story.clips[pos].music_start = _entry(library[key], _run(story.clips, pos), prior, moments)
    if align:
        _align(story, moments, library)
    return story


def cue_beats(story, library):
    return {i: library[k].beat for i, k in enumerate(story.soundtrack(), 1) if k in library}


def respot(story, moments, library):
    """Re-audition phrase starts after picture and sound changes. Leave cuts on the chosen beat grid."""
    for i, c in enumerate(story.clips):
        if not c.cue:
            continue
        key = story.soundtrack()[c.cue - 1]
        prior = sum(x.end - x.start for x in story.clips[:i])
        c.music_start = _entry(library[key], _run(story.clips, i), prior, moments)
