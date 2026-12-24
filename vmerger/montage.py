"""Choose non-overlapping moments in source order. The model never writes filters or timestamps."""

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from pydantic import Field

from .contracts import MAX_CLIPS, TALK_STYLES, Clip, StoryPlan, StrictModel, check_music
from .jobs import EditError
from .signals import Signals


@dataclass(frozen=True)
class Rhythm:
    shot: float
    conversation: float
    chapter: int
    voice_weight: float
    brief: str


STYLES = {
    "friends": Rhythm(
        3.9,
        10.8,
        38,
        1.5,
        (
            "A warm travel diary with friends. Establish place, follow the journey and keep callbacks. "
            "Prioritize a real setup, reply, awkward pause, laughter and the reaction together. "
            "Alternate exchanges with scenery and music breaks. Let the goodbye land."
        ),
    ),
    "highlights": Rhythm(
        2.5,
        5.2,
        25,
        0.3,
        (
            "A lively highlight reel. Open on action, keep short complete reactions and distinctive movement. "
            "Use musical changes to separate events and avoid repeated views."
        ),
    ),
    "cinematic": Rhythm(
        6.6,
        9.2,
        52,
        0.12,
        (
            "A scenic, unhurried film. Prefer stable wide shots, details, natural ambience and a quiet ending. "
            "Keep only the most revealing exchanges."
        ),
    ),
    "vlog": Rhythm(
        4.3,
        17,
        50,
        1.8,
        "Follow the narrator. Keep questions, full replies and concrete details of each place.",
    ),
    "party": Rhythm(
        2.15,
        4.2,
        19,
        0.17,
        "Build momentum with dancing, cheering, movement and cuts on strong musical beats.",
    ),
    "memories": Rhythm(
        6.1, 13, 57, 0.95, "Choose candid gestures, shared looks, quiet conversations and a gentle farewell."
    ),
    "extended": Rhythm(
        4.8,
        25,
        60,
        2.1,
        "Keep secondary stories and context around the jokes. Protect long exchanges and revisit running jokes.",
    ),
}

VOICES = {
    "friends": 0.54,
    "vlog": 0.64,
    "extended": 0.72,
    "party": 0.13,
    "memories": 0.39,
    "cinematic": 0.15,
    "highlights": 0.26,
}
MUSIC = {
    "friends": "korean",
    "highlights": "trap",
    "cinematic": "cinematic",
    "vlog": "lofi",
    "party": "house",
    "memories": "acoustic",
    "extended": "hip hop",
}


@dataclass(frozen=True)
class Moment:
    key: str
    start: float
    end: float
    quality: float
    voice: float
    text: str = ""
    highlight: bool = False
    recording: bool = False
    chapter: str = ""
    anchor: bool = False
    energy: float = 0.5
    talking: bool = False
    entry_light: float | None = None
    exit_light: float | None = None
    soften: bool = False

    @property
    def length(self):
        return self.end - self.start


class Selection(StrictModel):
    # A compact vocabulary keeps even a 15 minute story within the model's output budget.
    title: str = Field(min_length=1, max_length=140)
    summary: str = Field(max_length=1000)
    favorites: list[int] = Field(default_factory=list, max_length=80)
    exclude: list[int] = Field(default_factory=list, max_length=120)


def _quantile(values, q):
    return values[int((len(values) - 1) * q)]


def _pause(levels, t, lo, hi):
    """Look for a local minimum without wandering into a neighbouring exchange."""
    t = min(hi, max(lo, t))
    left = max(0, math.ceil(lo * 10), round(t * 10) - 11)
    right = min(len(levels), math.floor(hi * 10), round(t * 10) + 11)
    if left >= right:
        return t

    def cost(i):
        return max(levels[max(0, i - 1) : i + 1]) + 0.55 * abs(i - t * 10)

    return min(range(left, right + 1), key=cost) / 10


def local_moments(key: str, duration: float, signal: Signals) -> list[Moment]:
    # Divide long takes into distinct opportunities, moving boundaries into pauses.
    count = max(1, round(duration / 15))
    moments = []
    start = 0.0
    for i in range(count):
        cut = duration * (i + 1) / count
        end = duration if i == count - 1 else _pause(signal.levels, cut, cut - 1, cut + 1)
        visual = signal.pictures[int(start) : math.ceil(end)]
        levels = sorted(signal.levels[round(start * 10) : round(end * 10)])
        quality = sum(visual) / len(visual) if visual else 0.45
        voice = 0.0
        if levels:
            quiet, loud = _quantile(levels, 0.18), _quantile(levels, 0.88)
            # Modulation is evidence of foreground sound, not a transcription.
            if loud > -47:
                active = sum(x >= quiet + 4.5 for x in levels) / len(levels)
                voice = min(1.0, max(0.0, (loud - quiet - 4.5) / 11)) * min(1, active * 3.5)
        if end - start >= 0.25:
            moments.append(Moment(key, start, end, quality, voice))
        start = end
    return moments


def observed_moments(scenes: list[dict], assets: dict) -> list[Moment]:
    """Keep full transcript ranges. Split only long visual observations into shorter candidates."""
    out = []
    for row in scenes:
        key = str(row["asset_id"])
        if key not in assets or assets[key]["kind"] != "video":
            continue
        start = max(0.0, row["start_us"] / 1e6)
        end = min(row["end_us"], assets[key]["duration_us"]) / 1e6
        if end - start < 0.25:
            continue
        desc = row["description"].strip()
        text = row["search_text"].strip()
        speech = text.removeprefix(desc).strip()
        joke = re.search(r"сме[хш]|хохо|шут|прикол|анекдот|реакци|laugh|joke|banter|reaction", desc, re.I)
        weak = re.search(r"размыт|тряск|засвеч|blurr|shaky|overexposed", desc, re.I)
        quality = (0.28 if weak else 0.92) + (0.64 if joke else 0)
        n = 1 if speech else max(1, round((end - start) / 14))
        for i in range(n):
            out.append(
                Moment(
                    key,
                    start + (end - start) * i / n,
                    start + (end - start) * (i + 1) / n,
                    quality,
                    1.0 if speech else 0.0,
                    desc[:140] + (" | " + speech[:180] if speech else ""),
                )
            )
    order = {k: i for i, k in enumerate(assets)}
    return sorted(out, key=lambda x: (order[x.key], x.start))


def ranked(moments, rhythm, favorites=(), exclude=()):
    """Round-robin by source before taking multiple angles of the same event."""
    excluded = set(exclude)
    priority = set(favorites)
    by_source = defaultdict(list)
    for i, m in enumerate(moments):
        if i not in excluded:
            by_source[m.key].append(i)

    def score(i):
        m = moments[i]
        # Very short fragments and empty black pictures are a last resort.
        return (i in priority, m.quality + rhythm.voice_weight * m.voice + min(1, m.length / 3) - 1)

    order = []
    for indexes in by_source.values():
        for rank, i in enumerate(sorted(indexes, key=score, reverse=True)):
            m = moments[i]
            bad = m.quality < 0.18 and m.voice < 0.5
            order.append((i not in priority, bad, rank, -score(i)[1], i))
    return [entry[-1] for entry in sorted(order)]


def catalog(moments, style):
    # Always reserve space for late sources, including the trip home.
    chosen = sorted(ranked(moments, STYLES[style])[:240])
    source_numbers = {k: n for n, k in enumerate(dict.fromkeys(m.key for m in moments), 1)}
    return [
        {
            "id": i,
            "source": source_numbers[moments[i].key],
            "at": round(moments[i].start, 2),
            "seconds": round(moments[i].length, 2),
            "speech": bool(moments[i].voice),
            "evidence": moments[i].text,
        }
        for i in chosen
    ]


def check_selection(selection, catalog_rows):
    known = {row["id"] for row in catalog_rows}
    if not set(selection.favorites + selection.exclude) <= known:
        raise EditError("The director referenced an unknown scene. Try a new selection.")
    if set(selection.favorites) & set(selection.exclude):
        raise EditError("A scene cannot be both kept and excluded.")


def resolve_tracks(options, assets):
    if options.tracks is not None:
        check_music(options.tracks, assets)
        return options
    pool = [k for k, a in assets.items() if a["kind"] == "audio" and a["metadata"].get("license_confirmed")]
    hints = {
        "friends": r"hip.?hop|rap|swing|korean|рэп|коре|groove|trap",
        "highlights": r"trap|dance|house|electro|pop|rock",
        "cinematic": r"piano|lofi|jazz|ambient|acoustic|cinematic",
        "party": r"dance|house|electro|trap|club",
        "vlog": r"lofi|hip.?hop|jazz|funk",
        "memories": r"acoustic|ambient|piano|lofi",
        "extended": r"hip.?hop|swing|groove|korean|rap",
    }
    pool.sort(key=lambda k: not re.search(hints[options.style], assets[k]["original_name"], re.I))
    return options.model_copy(update={"tracks": [UUID(k) for k in pool[:6]]})


def _diary_order(order, moments, options, favorites):
    """Allocate complete conversations and scenery by chapter, including long continuous takes."""
    budget = options.target_seconds * VOICES[options.style]
    occupied = defaultdict(list)
    seconds = defaultdict(float)
    head = []

    def reserve(i):
        m = moments[i]
        if any(m.start < b and m.end > a for a, b in occupied[m.key]):
            return False
        occupied[m.key].append((m.start, m.end))
        seconds[m.chapter] += m.length if m.voice else min(m.length, STYLES[options.style].shot)
        return True

    for i in order:
        if i in favorites and reserve(i):
            head.append(i)
            if moments[i].voice:
                budget -= moments[i].length
    # Compare complete exchanges across the film. A recording that runs
    # for ten minutes can contain several distinct events in different chapters.
    spoken = [i for i in order if i not in favorites and moments[i].voice and moments[i].quality >= 0.25]

    def connection(i):
        m = moments[i]
        # An establishing line followed by a reaction can be worth a second
        # shot from the same camera. Don't give a bonus to unrelated takes.
        return 0.9 if any(0 <= max(a - m.end, m.start - b) <= 25 for a, b in occupied[m.key]) else 0

    def score(i):
        m = moments[i]
        return (
            m.quality
            + 0.35 * m.highlight
            + 0.2 * (m.text == "joke")
            - 0.055 * seconds[m.chapter]
            + connection(i)
            - 0.07 * max(0, m.length - 9)
        )

    while budget > 0 and spoken and len(head) < MAX_CLIPS:
        i = max(spoken, key=score)
        spoken.remove(i)
        m = moments[i]
        if m.length > options.target_seconds or (m.length > budget and not m.highlight and head):
            continue
        if reserve(i):
            head.append(i)
            budget -= m.length
    views = []
    seen = set()
    for i in order:
        m = moments[i]
        if m.voice or i in favorites or m.quality < 0.18:
            continue
        at = seconds[m.chapter]
        if reserve(i):
            views.append((m.key in seen, at, -m.quality, i))
            seen.add(m.key)
    chosen = head + [i for *_, i in sorted(views)]
    used = set(chosen)
    return chosen + [i for i in order if i not in used]


def _balance(order, moments, options, favorites):
    """Reserve time for the journey between conversations, even with noisy recordings."""
    if (
        options.review
        and options.style in TALK_STYLES
        and len(moments) >= 3
        and all(m.chapter for m in moments)
    ):
        return _diary_order(order, moments, options, favorites)
    share = 0.53 if options.style == "friends" else VOICES[options.style]
    allowance = share * options.target_seconds
    head, rest, deferred = [], [], []
    for i in order:
        m = moments[i]
        if m.voice >= (0.62 if options.style in TALK_STYLES else 0.82):
            duration = m.length if m.text else min(STYLES[options.style].conversation, m.length)
            # In a short diary, allow one standout exchange to finish across the
            # dialogue budget. The hard project limit is still enforced in compose.
            finish = options.style in TALK_STYLES and m.highlight and allowance > 0
            if i not in favorites and duration > allowance and head and not finish:
                deferred.append(i)
                continue
            allowance -= duration
            head.append(i)
        else:
            rest.append(i)
    return [i for i in order if i in favorites] + [i for i in head + rest + deferred if i not in favorites]


def _window(m, length, signal, dialogue):
    if m.length <= length + 0.001:
        return m.start, m.end
    if not signal:
        center = m.start + m.length / 2
        return center - length / 2, center + length / 2

    # Compare one-second positions rather than cutting every source from its first frame.
    def strength(start):
        frames = signal.pictures[int(start) : math.ceil(start + length)]
        levels = signal.levels[round(start * 10) : round((start + length) * 10)]
        quality = sum(frames) / max(1, len(frames))
        voice = sum(max(-50, x) + 50 for x in levels) / max(1, len(levels)) / 25
        return quality + (voice if dialogue else 0) - 0.14 * (start == m.start)

    start = max((m.start + i for i in range(int(m.length - length) + 1)), key=strength)
    if dialogue:
        start = _pause(signal.levels, start, m.start, m.end - length)
        end = _pause(signal.levels, start + length, start + max(0.25, length - 1), m.end)
        return start, end
    return start, start + length


def _ending(signal, first, last, length, fallback):
    """Prefer a consistently clear closing shot with time before the camera is put away."""
    if not signal or not signal.pictures or last - first < length + 1.5:
        return fallback

    def quality(at):
        # A 1 Hz sample represents the midpoint of its second. A few milliseconds
        # into the next second should not promote a different shot.
        samples = signal.pictures[math.ceil(at - 0.5) : math.ceil(at + length - 0.5)]
        if not samples:
            return -1
        return min(samples) * 0.55 + sum(samples) / len(samples) * 0.45

    candidates = range(math.ceil(first + 0.5), math.floor(last - length - 1) + 1)
    best = max(candidates, key=quality, default=fallback)
    return best if quality(best) > quality(fallback) + 0.04 else fallback


def _light_change(before, after):
    if before is None or after is None:
        return False
    gap = abs(before - after)
    return gap >= 70 or (min(before, after) <= 42 and gap >= 48)


def timeline_summary(clips, style):
    """Count what survived the final pass, including footage used only as a cutaway."""
    keys = {c.asset_id for c in clips}
    keys.update(v.asset_id for c in clips for v in c.cutaways if v.asset_id)
    sources = "source" if len(keys) == 1 else "sources"
    cuts = "cut" if len(clips) == 1 else "cuts"
    seconds = sum(c.end - c.start for c in clips)
    return f"{style.title()} · {len(keys)} {sources} · {len(clips)} {cuts} · {seconds:.1f} s"


def compose(title, options, moments, *, signals=None, beats=None, selection=None, trace=None):
    """Compile one story. Allocate in frames, keeping both source order and hard bounds."""
    rhythm = STYLES[options.style]
    fps = 50 if options.full_hd else 30
    total = options.target_seconds * fps
    minimum = math.ceil(fps / 4)
    remaining = total
    favorites = set(selection.favorites) if selection else {i for i, m in enumerate(moments) if m.anchor}
    order = ranked(moments, rhythm, favorites, selection.exclude if selection else ())
    available = sum(moments[i].length for i in order)
    if not order:
        raise EditError("No usable scenes. Add longer videos or include more moments.")
    tracks = options.tracks or []
    beats = beats or {}
    signals = signals or {}
    used = defaultdict(list)
    chosen = {}
    # Expand takes for small projects or long requests. Never loop footage to meet a target.
    requested = min(options.target_seconds, available)
    stretch = max(1, requested / max(1, min(len(order), MAX_CLIPS)) / rhythm.shot)
    for i in _balance(order, moments, options, favorites):
        if remaining < minimum or len(chosen) >= MAX_CLIPS:
            break
        m = moments[i]
        if any(m.start < b and m.end > a for a, b in used.get(m.key, ())):
            continue
        dialogue = m.voice >= (0.62 if options.style in TALK_STYLES else 0.82)
        whole_exchange = bool(m.text and m.voice)
        duration = min(
            m.length,
            max(
                (rhythm.conversation if dialogue else rhythm.shot) * (0.88 + 0.07 * (i % 5)),
                rhythm.shot * stretch,
            ),
        )
        if whole_exchange or available <= options.target_seconds:
            duration = m.length
        if whole_exchange and round(duration * fps) > remaining:
            continue
        start, end = _window(m, duration, signals.get(m.key), dialogue)
        if remaining < round((end - start) * fps) and dialogue and chosen:
            continue
        frames = min(remaining, math.floor((end - start) * fps + 1e-6))
        if frames < minimum:
            continue
        if chosen and remaining < 1.65 * fps:
            # Share a short tail between two visual shots. Never shorten a spoken exchange.
            floor = math.ceil(1.65 * fps)
            donor = next(
                (c for c in reversed(chosen.values()) if not c[2] and c[1] + frames >= 2 * floor), None
            )
            if dialogue or donor is None or end - start < floor / fps:
                continue
            transfer = min((donor[1] - frames) // 2, math.floor((end - start) * fps) - frames)
            donor[1] -= transfer
            frames += transfer
            remaining += transfer
        if frames < (end - start) * fps - 1:
            start += ((end - start) - frames / fps) / 2
        chosen[i] = [start, frames, dialogue]
        used[m.key].append((m.start, m.end))
        remaining -= frames

    if not chosen:
        raise EditError("The requested length cannot fit a complete exchange. Increase the duration.")
    # Put unused time back into eligible handles, never duplicate a range or add a tiny final cut.
    for i in sorted(chosen, key=lambda k: chosen[k][2]):
        if not remaining:
            break
        m = moments[i]
        start, frames, voice = chosen[i]
        extra = min(remaining, math.floor(m.length * fps + 1e-6) - frames)
        if extra > 0:
            chosen[i][:2] = [max(m.start, min(start, m.end - (frames + extra) / fps)), frames + extra]
            remaining -= extra

    clips = []
    elapsed = chapter_at = chapter_no = track_at = 0
    ordered = sorted(chosen)
    if trace is not None:
        trace.extend(ordered)
    last_section = ""
    last_fade = 0
    for pos, index in enumerate(ordered):
        m = moments[index]
        start, frames, voice = chosen[index]
        ceiling = m.end
        if pos == len(ordered) - 1 and not voice and not selection and m.key in signals:
            first = clips[-1].end if clips and str(clips[-1].asset_id) == m.key else 0
            last = max(x.end for x in moments if x.key == m.key)
            start = _ending(signals[m.key], first, last, frames / fps, start)
            ceiling = last
        chapter = ""
        if m.chapter:
            if m.chapter != last_section:
                chapter = last_section = m.chapter
                chapter_no += 1
                if chapter_no % 2:
                    track_at = elapsed
        elif not clips or (
            elapsed - chapter_at >= rhythm.chapter * fps
            and total - remaining - elapsed > fps * 5
            and str(clips[-1].asset_id) != m.key
        ):
            chapter_no += 1
            chapter = f"Chapter {chapter_no:02d}"
            chapter_at = elapsed
            if chapter_no % 2:
                track_at = elapsed
        # Round scenery cut points to the local beat grid, carrying any difference into
        # the next non-dialogue shot only when it has enough source handles.
        if tracks and not voice and pos + 1 < len(ordered):
            period = beats.get(str(tracks[((chapter_no - 1) // 2) % len(tracks)]))
            nxt = ordered[pos + 1]
            if period and not chosen[nxt][2]:
                beat = period * fps
                boundary = elapsed - track_at + frames
                delta = round(round(boundary / beat) * beat) - boundary
                after = chosen[nxt][1] - delta
                if (
                    min(frames + delta, after) >= fps
                    and start + (frames + delta) / fps <= m.end
                    and chosen[nxt][0] + after / fps <= moments[nxt].end
                ):
                    frames += delta
                    chosen[nxt][1] = after
        # A 30 fps frame is a repeating decimal in microseconds. Round the running
        # clock so individual half-microsecond errors cannot exceed the hard limit.
        micros = round((elapsed + frames) * 1e6 / fps) - round(elapsed * 1e6 / fps)
        begin = round(start * 1e6)
        finish = min(round(ceiling * 1e6), begin + micros)
        # A short dip helps separate dark and daylight scenes. Keep a run
        # of ordinary action cuts intact and avoid rapid repeated fades.
        dip = bool(
            pos
            and not chapter
            and elapsed - last_fade >= fps * 5
            and (m.soften or _light_change(moments[ordered[pos - 1]].exit_light, m.entry_light))
        )
        if chapter or dip:
            last_fade = elapsed
        effect = "warm" if options.style in ("cinematic", "memories") else "none"
        # A visible but underexposed conversation can still have useful
        # detail. Keep genuinely covered lenses on the recording treatment.
        if (
            options.review
            and options.style in TALK_STYLES
            and voice
            and not m.recording
            and m.entry_light is not None
            and m.exit_light is not None
            and 1 < max(m.entry_light, m.exit_light) < 18
        ):
            effect = "night"
        clips.append(
            Clip(
                dip=dip,
                asset_id=m.key,
                start=begin / 1e6,
                end=finish / 1e6,
                effect=effect,
                focus="recording"
                if m.recording
                else "dialogue"
                if voice
                else "music"
                if m.talking and tracks
                else "scenery",
                chapter=chapter,
            )
        )
        elapsed += frames
    summary = timeline_summary(clips, options.style)
    if selection and selection.summary:
        summary += " · " + selection.summary
    return StoryPlan(
        title=selection.title if selection else title,
        summary=summary,
        clips=clips,
        montage=options,
        music_gain=0.19,
    )
