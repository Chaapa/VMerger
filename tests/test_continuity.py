from array import array
from uuid import uuid4

import pytest

from vmerger import continuity as cut
from vmerger import contracts, direction, edits, film, media, mix_review, studio
from vmerger.offline_ai import Line, Window

V, T = str(uuid4()), str(uuid4())


def clip(start, end, focus="scenery", **kwargs):
    return contracts.Clip(asset_id=V, start=start, end=end, focus=focus, **kwargs)


def story(*clips):
    return contracts.StoryPlan(
        title="Diary",
        summary="Demo",
        clips=clips,
        music_gain=0.19,
        montage=contracts.Montage(full_hd=False, target_seconds=900, mastered=True, tracks=[T]),
    )


def assets(duration=300):
    return {
        V: dict(kind="video", duration_us=duration * 1_000_000, metadata={"has_audio": True}),
        T: dict(kind="audio", duration_us=60_000_000, metadata={"license_confirmed": True}),
    }


def evidence(tmp_path, lines, dark=(), shaky=()):
    good = direction.Frame(0.9, 0.1, 237, 130)
    frames = [good] * 1200
    for a, b in dark:
        frames[4 * a : 4 * b] = [direction.Frame(0.01, 0, 0, 4)] * ((b - a) * 4)
    for a, b in shaky:
        frames[4 * a : 4 * b] = [direction.Frame(0.33, 1, 1, 128)] * ((b - a) * 4)
    window = Window(V, 0, 300, 300, tmp_path / "grid.jpg", lines, levels=(-44,) * 6000, dense=tuple(frames))
    return studio.sources([window])


def test_real_timing_of_delayed_joke_and_signoff(tmp_path):
    lines = [
        Line(172.02, 173.96, "А теперь расскажите парочку анекдотов."),
        Line(175.74, 176.42, "Ну..."),
        Line(176.42, 178.88, "Я обиделся."),
        Line(180.52, 181.80, "Ну когда это..."),
        Line(181.80, 184.80, "Ну, когда..."),
        Line(184.80, 185.80, "Когда..."),
        Line(185.80, 188.80, "Когда мама приготовила еду,"),
        Line(189.44, 190.92, "а ты уже поел,"),
        Line(191.76, 194.76, "и тут начинается шутка."),
        Line(196.66, 198.02, "Вот молодец!"),
        Line(199.28, 200.42, "Вот так вот получается."),
        Line(201.06, 203.18, "Это были новости нашего города."),
        Line(205.50, 208.54, "Следующая история."),
    ]
    assert cut._answer(lines, 176.42) == 203.18
    takes = [clip(i, i + 4, chapter="A" if not i else "") for i in range(0, 160, 5)]
    # Allow enough time for a complete exchange. No isolated punchline.
    extra = [c.model_copy(update={"asset_id": uuid4()}) for c in takes + takes]
    plan = story(*extra, *takes, clip(163.75, 176.42, "dialogue", chapter="B"), clip(210, 215))
    src = evidence(tmp_path, lines)
    for c in extra:
        src[str(c.asset_id)] = src[V]
    duration = sum(c.end - c.start for c in plan.clips)
    report = {}
    cut.finish(plan, src, report)
    assert 203.18 <= plan.clips[-2].end < 205.50
    assert sum(c.end - c.start for c in plan.clips) == pytest.approx(duration)
    assert report["restored"] == 1 and report["recovered_seconds"] > 26
    assert all(c.end - c.start > 1.9 for c in plan.clips)
    assert "анекдот" not in plan.model_dump_json()
    assert any(x.continuous for x in plan.clips)
    assert cut._answer(lines[:2], 176.42) is None
    assert cut._answer(lines[:10], 176.42) == 198.02
    assert cut._answer([lines[0], Line(185, 190, "Другая сцена")], 176.42) is None
    short = story(*takes[:3], clip(163.75, 176.42, "dialogue"), clip(211, 215))
    cut.finish(short, src, {})
    assert short.clips[-2].end == 176.42
    blocked = story(*takes[:8], clip(163.75, 176.42, "dialogue"), clip(182, 185))
    cut.finish(blocked, src, {})
    assert blocked.clips[-2].end == 176.42


def test_recheck_detects_late_answer_and_a_partial_question(tmp_path):
    old = [
        Line(64, 66, "Спрашивают про маршрут."),
        Line(66, 68, "Длинная дорога."),
        Line(68, 69, "Блин, заплатили за то что тебя кабан схавал"),
    ]
    ref = evidence(tmp_path, old)[V]
    assert cut._coarse(old)
    fresh = [
        Line(67, 71, "А вы тоже на платном маршруте?"),
        Line(71, 74, "Что там ждёт впереди?"),
        Line(74, 76, "Заплатить за то, что тебя кабан схавал."),
    ]
    assert cut._boundary(clip(52, 69, "dialogue"), ref, fresh) == (4, 76)
    question = [
        Line(53, 54, "Минуточку."),
        Line(54, 58, "Это что?"),
        Line(58, 62, "Это два камня."),
        Line(62, 65, "А в чем отличие?"),
        Line(65, 67, "Я знаю"),
        Line(67, 70, "Один наверху"),
        Line(70, 73, "А второй внизу"),
    ]
    cave = clip(52, 65, "dialogue")
    assert cut._boundary(cave, evidence(tmp_path, question)[V], [])[1] == 73
    assert cut._boundary(cave, ref, []) == (2, 66)
    assert cut._boundary(clip(1, 4), ref, []) is None
    assert cut._boundary(clip(61, 64, "dialogue"), evidence(tmp_path, question)[V], [])[0] == 3
    assert cut._tail(ref, 100, 99) is None
    assert cut._tail(ref, 76, 80) > 76
    interrupted = [
        Line(12, 14, "Мы отсюда либо можем"),
        Line(14, 16, "поехать на этом"),
        Line(16, 18, "на автобусе!"),
    ]
    assert cut._boundary(clip(0, 14), evidence(tmp_path, interrupted)[V], []) == (3, 18)


def test_cutaway_obeys_clip_and_recording_bounds_and_protects_edits(tmp_path):
    src = evidence(tmp_path, [], dark=[(25, 31)], shaky=[(45, 50)])
    plan = story(clip(24, 36, "dialogue"), clip(45, 50), clip(68, 73, chapter="Day 2"))
    stats = {}
    cut.finish(plan, src, stats)
    (insert,) = plan.clips[0].cutaways
    assert insert and insert.offset < 1.5 and insert.seconds >= 5
    assert insert.start + insert.seconds <= 24 or insert.start >= 36
    assert stats["inserts"] == 1 and stats["reframed"] == 1 and stats["continuous"] == 1
    assert contracts.validate_plan(plan, assets(), 25) == 22
    modified = plan.model_copy(deep=True)
    modified.clips[0].cutaways = []
    with pytest.raises(edits.Conflict):
        edits.protect(plan, modified, 3)
    for bad in [{"start": 297}, {"start": 24}, {"offset": 11}]:
        invalid = plan.model_copy(deep=True)
        invalid.clips[0].cutaways = [insert.model_copy(update=bad)]
        with pytest.raises(ValueError, match="cutaway"):
            contracts.validate_plan(invalid, assets(), 25)
    with pytest.raises(ValueError):
        contracts.Cutaway(start=1, offset=0, seconds=float("nan"))
    with pytest.raises(ValueError):
        contracts.Cutaway(start=1, offset=-1, seconds=1)
    original = story(clip(24, 36, "recording"))
    cut.finish(original, src, {})
    assert not original.clips[0].cutaways
    original.montage.review = False
    cut.finish(original, src, {})
    assert cut._alternative(src[V], [(0, 300)], 0, 70, 2, context=40) is None


def test_second_obstruction_preserves_the_clear_middle_and_cannot_reuse_frames(tmp_path):
    src = evidence(tmp_path, [], dark=[(26, 28), (32, 37)])
    plan = story(clip(24, 39, "dialogue"), clip(50, 55))
    stats = {}
    cut.finish(plan, src, stats)
    a, b = plan.clips[0].cutaways
    assert stats["inserts"] == 2 and a.offset + a.seconds < 5 < b.offset
    assert contracts.validate_plan(plan, assets(), 20) == 20
    for bad in [{"offset": 1}, {"start": a.start}, {"start": 51}]:
        invalid = plan.model_copy(deep=True)
        invalid.clips[0].cutaways[1] = b.model_copy(update=bad)
        with pytest.raises(ValueError, match="cutaway"):
            contracts.validate_plan(invalid, assets(), 20)
    with pytest.raises(ValueError):
        clip(24, 39, "dialogue", cutaways=[a, b, b])


def test_envelope_and_retry_never_raise_the_music_under_a_word(tmp_path, monkeypatch):
    s = story(clip(0, 4), clip(5, 9, "dialogue"), clip(9, 12, "dialogue"), clip(12, 16))
    path = tmp_path / "control"
    mix_review.envelope(s, 15 * film.RATE, path)
    a = array("f", path.read_bytes())
    assert a[200] == 1 and a[378] < 1 and a[415] < 0.5 and a[800] < 0.5 and a[1110] < 0.6 and a[1200] == 1
    mix_review.envelope(s, 15 * film.RATE, path, retry={1})
    retry = array("f", path.read_bytes())
    assert retry[500] < a[500] and all(x <= y for x, y in zip(retry, a))
    (tmp_path / "music.pcm").write_bytes(array("h", [4200]) * (15 * film.RATE * 2))
    (tmp_path / "location.pcm").write_bytes(array("h", [1300]) * (15 * film.RATE * 2))
    assert mix_review._auditions(s, tmp_path, 15)
    ref = "слово два три четыре пять шесть семь".split()

    def words(path, raw, *_):
        return ref if raw or path.name == "retry.mp4" else ref[:2]

    monkeypatch.setattr(mix_review, "_words", words)
    first = tmp_path / "original.mp4"
    total, missed = mix_review.listen(s, first, 15, tmp_path, None)
    assert total == 1 and missed and not mix_review.improved(first, missed, tmp_path)
    assert mix_review.improved(tmp_path / "retry.mp4", missed, tmp_path)
    assert mix_review._recall(ref, ref) == 1
    assert not mix_review._auditions(story(clip(0, 2, "recording")), tmp_path, 2)


def test_long_reply_model_sees_only_bounded_spoken_lines(tmp_path):
    scenes = [
        Line(1, 3, "Расскажи смешную историю."),
        Line(3.1, 5.1, "Первая часть"),
        Line(6.4, 8.5, "Вторая часть"),
        Line(9, 10, "Здорово!"),
        Line(25, 27, "Другая запись"),
    ]
    src = evidence(tmp_path, scenes)
    plan = story(clip(0, 3, "dialogue"))

    def ask(prompt, sheet, schema):
        assert "Вторая часть" in prompt and "Другая запись" not in prompt
        assert schema["properties"]["last"]["enum"] == [0, 1, 2, 3]
        assert sheet is None
        return '{"last":3}'

    assert cut.review_replies(ask, plan, src) == 1
    assert cut._boundary(plan.clips[0], src[V], []) == (5, 10)
    assert src[V].replies and "часть" not in plan.model_dump_json()

    def bad(*_):
        return '{"last":5}'

    from vmerger.jobs import EditError

    with pytest.raises(EditError):
        cut.review_replies(bad, plan, src)
    assert cut.review_replies(ask, story(clip(0, 4)), src) == 0


def test_quarter_turn_needs_stable_axes_and_consistent_motion(tmp_path):
    plan = story(clip(0, 4, "recording"), clip(5, 8, "dialogue"))
    assert cut.picture_warnings(plan, bytes(64 * 36 * 28)) == ["00:04"]
    assert cut.picture_warnings(plan, bytes([0, 240]) * 32 * 36 * 28) == []
    frames = [direction.Frame(0.7, 0.8, 1, 120, (a, 36)) for a in (3, 1, 28, -32, -23, -16, -9)]
    assert cut._roll(frames) == 0
    assert cut._roll(frames[:6]) is None
    assert cut._roll(frames[:3] + frames[::-1][:4]) is None
    assert direction._axis(bytes(64 * 36)) == (0, 0)
    pixels = bytes([0, 0, 240, 240] * 16) * 36
    assert direction.measure(pixels, axes=True)[0].axis == (0, 100)
    src = evidence(tmp_path, [])
    from dataclasses import replace

    window = src[V].windows[0]
    src[V].windows[0] = replace(window, dense=tuple(frames) + window.dense[7:])
    assert cut._obstructions(clip(0, 8, "dialogue"), src[V]) == [(0, 4.5)]


@pytest.mark.integration
def test_overlay_preserves_every_speech_sample_and_review_uses_the_export(tmp_path, monkeypatch):
    import wave

    from vmerger import offline_runtime
    from vmerger.config import settings

    src = tmp_path / "take.mp4"
    track = tmp_path / "song.wav"
    media.run(
        media.command()
        + [
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=320x180:r=30:d=6",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=320x180:r=30:d=6",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=600:duration=12",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map",
            "[v]",
            "-map",
            "2:a",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-g",
            "30",
            str(src),
        ]
    )
    media.run(media.command() + ["-f", "lavfi", "-i", "sine=frequency=250:duration=8", str(track)])
    inserts = [
        contracts.Cutaway(offset=0, start=7, seconds=1),
        contracts.Cutaway(offset=2, start=10, seconds=1),
    ]
    plan = story(clip(0, 4, "dialogue", cutaways=inserts), clip(4, 6))
    library = assets(12)
    assert contracts.validate_plan(plan, library, 6) == 6
    monkeypatch.setattr(settings(), "edit_mode", "on_device")
    monkeypatch.setattr(offline_runtime, "ready", lambda _: True)
    texts = iter(["Один два три четыре пять шесть", "Два", "Один два три четыре пять шесть"])

    def listen(_, wav):
        with wave.open(str(wav)) as f:
            assert f.getframerate() == 16000 and f.getnframes() > 62500
        wav.unlink()
        return [{"text": next(texts)}]

    monkeypatch.setattr(offline_runtime, "transcribe", listen)
    o, d = media.render(plan, {V: src, T: track}, library, tmp_path, lambda *_: None)
    assert d == 6
    assert "Lowered music in 1" in (tmp_path / "mix-review.txt").read_text()
    raw = media.run(
        media.command() + ["-i", str(o), "-vf", "scale=1:1,format=rgb24", "-an", "-f", "rawvideo", "-"]
    )
    red = [r > b for r, b in zip(raw[0::3], raw[2::3])]
    assert len(red) == 180
    # The first and last frames fade to black. Check both cutaway boundaries at 30 fps.
    assert red[1:-1] == [i < 30 or 60 <= i < 90 for i in range(1, 179)]
    clear = clip(0, 4, "dialogue")
    pcm = tmp_path / "plain.pcm"
    film._part(src, tmp_path / "plain.mp4", pcm, clear, True, 30, 120, True, False, True, film._encoder(30))
    assert pcm.read_bytes() == (tmp_path / "location.pcm").read_bytes()[: 4 * 48000 * 4]
