"""Last pass for new directed edits. Use only in-memory observations and unoccupied source time."""

import re
from collections import Counter
from statistics import median

from . import continuity, cutaways, outtakes, screenplay, studio
from .continuity import _key, _us

_CELEBRATION = re.compile(
    r"\b(?:ура+|поздравля\w*|с (?:праздником|дн[её]м рождения|новым годом)|"
    r"поехали|браво|горько|cheers|happy (?:birthday|new year)|hooray)\b",
    re.I,
)


def _protected(c):
    return c.card or c.chapter or c.cue or c.continuous or c.role or c.cutaways or c.speech_warning


def _crosses(s, t):
    return next((x for x in s.lines if x.start + 0.1 < t < x.end - 0.1), None)


def _reaction(s, lo, hi):
    return any(lo <= t <= hi and confidence >= 0.09 for t, _, confidence in s.reactions)


def _swell(s, at):
    """Require a sustained rise in camera sound rather than a single click at the cut."""
    n = round(at * 20)
    if n < 36 or n + 28 > len(s.levels):
        return False
    before = median(s.levels[n - 36 : n - 12])
    return median(s.levels[n : n + 28]) >= max(-24, before + 5)


def _payoff(c, s):
    near = [x for x in s.lines if x.end >= c.end - 0.85 and x.start <= c.end + 1.05]
    if any(_CELEBRATION.search(x.text) for x in near) or _reaction(s, c.end - 0.25, c.end + 0.85):
        return 2.4
    if _swell(s, c.end):
        return 2.0
    return 0


def _finish_line(s, end, limit):
    """Follow a clipped phrase through touching ASR segments to a pause or the end of a reply."""
    stop = end
    line = _crosses(s, end)
    if line:
        stop = line.end
    else:
        line = next((x for x in reversed(s.lines) if abs(x.end - end) <= 0.15), None)
    if not line:
        return None
    for following in s.lines:
        if following.start < line.end - 1e-6:
            continue
        if following.start - line.end > 0.45 or following.end > limit:
            break
        if not (
            continuity._OPEN.search(line.text)
            or line.text.rstrip().endswith("?")
            or continuity._REACTION.search(following.text)
            or (not line.text.rstrip().endswith((".", "!")) and following.start - line.end < 0.11)
        ):
            break
        line = following
        stop = following.end
        if stop - end > 3 or line.text.rstrip().endswith((".", "!", "?")):
            break
    if stop <= end or stop > limit:
        return None
    tail = continuity._tail(s, stop, limit)
    return stop if tail and _crosses(s, tail) else tail


def _spans(story, reserved):
    taken = outtakes.occupied(story)
    if reserved:
        for key, spans in outtakes.occupied(reserved).items():
            taken[key].extend(spans)
    return taken


def _reframe(clips, sources, taken, report):
    """Use speech-free, legible alternatives for risky views, including the cold open."""
    seen = []
    replaced = 0
    for i, c in enumerate(clips):
        key = _key(c)
        s = sources[key]
        rows = continuity._sample(s, c.start, c.end)
        if not rows:
            continue
        sig = rows[len(rows) // 2].signature
        repeat = cutaways._near_duplicate(sig, seen[-3:])
        seen.append(sig)
        if c.focus not in screenplay._VIEWS or c.speech_warning or c.continuous or c.cutaways or c.card:
            continue
        if i + 1 < len(clips) and any(v.bridge == "J" for v in clips[i + 1].cutaways):
            continue
        dark = sum(x.light < 28 and x.clarity < 0.2 for x in rows) >= len(rows) / 2
        risky = _crosses(s, c.start) or _crosses(s, c.end)
        if not (risky or dark or repeat) or _payoff(c, s) or _reaction(s, c.start, c.end):
            continue
        length = (_us(c.end) - _us(c.start)) / 1e6
        options = cutaways._options(s, key, length, (c.start + c.end) / 2, taken[key], seen[-4:], True)
        for option in options:
            a, b = option.start, round(option.start + length, 6)
            if any(x.end > a and x.start < b for x in s.lines):
                continue
            if (
                not dark
                and continuity._quality(continuity._sample(s, a, b)) < continuity._quality(rows) - 0.16
            ):
                continue
            taken[key].remove((c.start, c.end))
            taken[key].append((a, b))
            c.start, c.end = a, b
            seen[-1] = option.signature
            replaced += 1
            break
    report["clean_views"] = replaced


def _offers(clips, sources):
    """Offer one side at a time. Never move a split edit or the lead-in to a reserved title."""
    for i, c in enumerate(clips):
        s = sources[_key(c)]
        spoken = c.focus in ("dialogue", "recording")
        if c.speech_warning or c.card or c.focus == "natural":
            continue
        if spoken and not any(v.bridge == "J" for v in c.cutaways):
            first = _crosses(s, c.start)
            if first and c.start - first.start <= 3.2:
                # A word that ends just after the cut often belongs to the previous sentence.
                # Preserve the full sentence so that a short reply still has its premise.
                previous = max((x.end for x in s.lines if x.end <= first.start), default=0)
                begin = studio._pause(s.levels, max(previous, first.start - 0.24), first.start, first.start)
                if not _crosses(s, begin):
                    yield 2, i, "heads", begin
        if any(v.bridge == "L" for v in c.cutaways):
            continue
        right = clips[i + 1] if i + 1 < len(clips) else None
        if right and _key(right) == _key(c) and spoken and right.focus in ("dialogue", "recording"):
            gap = right.start - c.end
            if (
                0.01 < gap <= 7
                and not (right.chapter or right.card or right.speech_warning)
                and (
                    gap <= 1.5
                    or _reaction(s, c.end, right.start)
                    or (_crosses(s, right.start) and any(x.start <= c.end <= x.end for x in s.lines))
                )
            ):
                yield 0, i, "gaps", right.start
        limit = min(s.duration, c.end + 6)
        if limit - c.end < 0.12:
            continue
        extra = _payoff(c, s)
        if extra:
            # Follow an exclamation through the reaction. Bound any single extension.
            lo = min(limit, c.end + extra)
            # A cheer can run for several seconds. Wait for 200 ms of lower volume.
            if _swell(s, c.end):
                peak = median(s.levels[round(c.end * 20) : round(c.end * 20) + 28])
                for n in range(round(lo * 20), min(len(s.levels) - 3, int(limit * 20))):
                    if median(s.levels[n : n + 4]) <= peak - 7:
                        lo = n / 20
                        break
            stop = studio._pause(s.levels, lo, limit, lo)
            line = _crosses(s, stop)
            if line:
                stop = line.end if line.end <= limit else c.end
            if stop > c.end:
                yield 0 if _swell(s, c.end) else 3, i, "reactions", stop
        if spoken and (stop := _finish_line(s, c.end, limit)):
            yield 1 if _crosses(s, c.end) else 4, i, "tails", stop


def _donors(clips, sources, targets):
    """First spend redundant or unusable pictures. Keep music cues, chapter starts and split edits."""
    for i in range(1, len(clips) - 1):
        c = clips[i]
        if i in targets or c.focus not in screenplay._VIEWS or _protected(c):
            continue
        if any(v.bridge == "J" for v in clips[i + 1].cutaways):
            continue
        s = sources[_key(c)]
        if s.inside(c) or _reaction(s, c.start, c.end):
            continue
        frames = continuity._sample(s, c.start, c.end)
        if not frames:
            continue
        duration = _us(c.end) - _us(c.start)
        if all(x.light < 24 and x.clarity < 0.13 for x in frames):
            yield -2.0, i, duration
            continue
        repeat = c.asset_id in (clips[i - 1].asset_id, clips[i + 1].asset_id)
        floor = 1.75 if repeat else 2.15
        room = min(_us(1.7), duration - _us(floor))
        if room > 0:
            yield continuity._quality(frames) - 0.5 * repeat, i, room


def _payment(donors, debit):
    """Cover the exact cost. A completely black shot can only be removed in full."""
    parts = []
    for score, i, room in donors:
        if not debit:
            break
        black = score == -2
        if black and room > debit:
            continue
        take = min(debit, room)
        parts.append((i, take, black))
        debit -= take
    return [] if debit else parts


def refine(story, sources, report, *, reserved=None, progress=None):
    """Run after picture decisions and before final scoring, only on new full-review drafts."""
    if progress:
        progress("Checking speech, reactions and repeated views")
    clips = story.clips
    original = sum(_us(c.end) - _us(c.start) for c in clips)
    taken = _spans(story, reserved)
    _reframe(clips, sources, taken, report)
    offers = list(_offers(clips, sources))
    donors = sorted(_donors(clips, sources, {i for _, i, _, _ in offers}))
    capacity = min(sum(room for _, _, room in donors), round(original * 0.08))
    used = set()
    counts = Counter()
    spent = 0
    for _, i, kind, target in sorted(offers):
        c = clips[i]
        head = kind == "heads"
        if (i, head) in used:
            continue
        key = _key(c)
        s = sources[key]
        a, b = (target, c.start) if head else (c.end, target)
        cost = _us(b) - _us(a)
        if cost < 50000 or spent + cost > capacity or a < 0 or b > s.duration:
            continue
        if any(a < y - 1e-6 and b > x + 1e-6 for x, y in taken[key]):
            continue
        proposed = c.model_copy(update={"start" if head else "end": target})
        text = s.text(proposed)
        if screenplay._SENSITIVE.search(text) or screenplay._SPOKEN_NUMBER.search(text):
            continue
        if not _payment(donors, spent + cost):
            continue
        taken[key].append((a, b))
        if head:
            c.start = round(a, 6)
            for view in c.cutaways:
                view.offset = round(view.offset + cost / 1e6, 6)
        else:
            c.end = round(b, 6)
        used.add((i, head))
        spent += cost
        counts[kind] += 1
    removed = set()
    for i, take, black in _payment(donors, spent):
        if black:
            removed.add(i)
        else:
            c = clips[i]
            c.end = (_us(c.end) - take) / 1e6
    clips[:] = [c for i, c in enumerate(clips) if i not in removed]
    if sum(_us(c.end) - _us(c.start) for c in clips) != original:
        raise ValueError("Final pass changed the film duration")
    report.update(final_seconds=round(spent / 1e6, 3), dark_removed=len(removed))
    report.update({f"final_{k}": n for k, n in counts.items()})
