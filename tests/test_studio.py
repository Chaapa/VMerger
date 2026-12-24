import json
from array import array
from dataclasses import replace
from uuid import uuid4

import pytest

from vmerger import contracts, edits, film, jobs, media, montage, offline_runtime, soundtrack, studio
from vmerger.montage import Moment
from vmerger.offline_ai import Line, Window


def draft(tmp_path):
    key = str(uuid4())
    sheet = tmp_path / "camera.jpg"
    lines = [
        Line(1, 2.7, "Кто повернул налево?"),
        Line(3.2, 5.4, "Это был дядя Ваня."),
        Line(6, 7.3, "Да ладно!"),
    ]
    window = Window(key, 0, 24, 24, sheet, lines, levels=(-42,) * 480)
    shots = [
        Moment(key, 3.2, 5.4, 3.2, 1, "joke", chapter="Day"),
        Moment(key, 8, 14, 1.1, 0, chapter="Day"),
        Moment(key, 15, 21, 1, 0, chapter="Day"),
    ]
    return shots, window


def run_review(tmp_path, monkeypatch, issue, brief="", target=40):
    shots, window = draft(tmp_path)
    monkeypatch.setattr(studio, "_board", lambda root, shots, src: window.sheet)
    questions = []

    def ask(prompt, sheet, schema):
        questions.append(prompt)
        if sheet is None:
            return json.dumps({"main": 0, "companion": 0, "mood": "drive"})
        assert schema["title"] == "Feedback" and sheet == window.sheet
        menu = prompt.split("EDIT MENU\n")[1].splitlines()
        if issue == "keep":
            return '{"edit":0}'
        match = {"setup": "with BEFORE", "reaction": "with AFTER", "jump": "into cut 3"}[issue]
        selected = next(line for line in menu if match in line)
        return json.dumps({"edit": int(selected.split(".")[0])})

    report = {}
    options = contracts.Montage(style="highlights", target_seconds=target, tracks=[])
    moments = studio.refine(ask, shots, [window], options, brief, tmp_path, lambda *_: None, report)
    plan = montage.compose("Trip", options, moments)
    assert "Ваня" not in plan.model_dump_json()
    assert "BEFORE" in questions[-1] and "AFTER" in questions[-1]
    return moments, report, plan


@pytest.mark.parametrize("issue", ["setup", "reaction", "jump", "keep"])
def test_director_and_critic_preserve_context(tmp_path, monkeypatch, issue):
    moments, report, plan = run_review(tmp_path, monkeypatch, issue)
    assert report["reviewed"] == 3 and report["boards"] == 1 and report["chapters"] == 1
    assert report["extensions"] == int(issue in ("setup", "reaction"))
    assert moments[0].energy > 0.5
    assert (plan.clips[0].start <= 1) == (issue == "setup")
    assert (plan.clips[0].end >= 7.3) == (issue == "reaction")
    assert plan.clips[2].dip == (issue == "jump")
    assert report["softened"] == int(issue == "jump")


def test_bound_responses_reject_references_outside_prompt(tmp_path):
    shots, window = draft(tmp_path)
    count = []

    def ask(prompt, sheet, schema):
        count.append(prompt)
        assert schema["properties"]["main"]["enum"] == [0, 1, 2, 3]
        return '{"main":4,"companion":0,"mood":"warm"}'

    opts = contracts.Montage(style="highlights", tracks=[])
    with pytest.raises(jobs.EditError, match="out-of-range"):
        studio.refine(ask, shots, [window], opts, "", tmp_path, lambda *_: None)
    assert len(count) == 2
    opts.review = False
    assert studio.refine(None, shots, [], opts, "", tmp_path, None) is shots
    with pytest.raises(jobs.EditError, match="missing"):
        studio._board(tmp_path, shots, studio.sources([window]))


def test_recover_dialogue_without_inventing_moments_or_using_disabled_model(tmp_path):
    shots, window = draft(tmp_path)
    src = studio.sources([window, window])
    assert len(src[window.key].lines) == 3
    more = studio._salvage(shots[1:], src, "")
    assert len(more) == 3 and more[0].end == 7.3
    assert len(studio._salvage(more, src, "")) == 3
    assert studio._quotes('оставь «Ваня» и "да ладно"') == ["ваня", "да ладно"]

    def ask(*args):
        return '{"main":2,"companion":3,"mood":"calm"}'

    updated, protected = studio._cast(
        ask, more, src, contracts.Montage(), "оставь «Ваня»", lambda *_: None, {"chapters": 0}
    )
    assert protected == {0} and updated[0].anchor and updated[0].highlight
    assert updated[1].quality > more[1].quality and updated[2].quality > more[2].quality
    assert studio._expand(updated[0], src[window.key], True) == updated[0]
    with pytest.raises(jobs.EditError, match="4B"):
        with offline_runtime.local_server(tmp_path, tmp_path, large=True):
            pytest.fail("Missing model")


@pytest.mark.integration
def test_storyboard_real_grid_in_draft_order(tmp_path):
    shots, window = draft(tmp_path)
    media.run(
        media.command() + ["-f", "lavfi", "-i", "testsrc2=s=768x288:r=1", "-frames:v", "1", str(window.sheet)]
    )
    output = studio._board(tmp_path, shots * 2, studio.sources([window]))
    assert output.read_bytes().startswith(b"\xff\xd8")
    pixels = media.run(media.command() + ["-i", str(output), "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"])
    assert len(pixels) == 768 * 288
    assert pixels[: 768 * 144] == pixels[768 * 144 :]


def test_music_entry_tracks_repeated_sections_and_avoids_speech():
    low = [-12] * 3200
    mid = ([-26] * 100 + [-14] * 100) * 16
    sections = soundtrack._sections(low, mid, [0] * 3200, -14)
    assert any(hook for _, _, hook in sections)
    key = uuid4()
    clips = [
        contracts.Clip(asset_id=key, start=0, end=3, focus="dialogue"),
        contracts.Clip(asset_id=key, start=3, end=6, focus="music"),
    ]
    song = soundtrack.Track(15, 0.6, 0.5, 0.5, 0, ((0.1, 0, 0),) * 7 + ((1, 1, 1),) * 3 + ((0.2, 0, 0),) * 5)
    assert soundtrack._entry(song, clips, 0) == 4
    assert soundtrack._entry(song, clips[::-1], 0) > 4
    assert soundtrack._entry(replace(song, seconds=6), clips, 1) == 0
    assert soundtrack._entry(replace(song, sections=()), clips, 0) == 0


def test_offsets_checked_before_render_and_locked_against_edit():
    video, audio = uuid4(), uuid4()
    assets = {
        str(video): {"kind": "video", "duration_us": 12_000_000},
        str(audio): {"kind": "audio", "duration_us": 9_000_000, "metadata": {"license_confirmed": True}},
    }
    opts = contracts.Montage(tracks=[audio])
    clip = contracts.Clip(asset_id=video, start=0, end=3, chapter="Day", cue=1, music_start=4)
    plan = contracts.StoryPlan(title="Trip", summary="", montage=opts, clips=[clip])
    assert contracts.validate_plan(plan, assets, 4) == 3
    for setting in ["clean_voice", "stabilize"]:
        changed = plan.model_copy(deep=True)
        setattr(changed.montage, setting, True)
        with pytest.raises(edits.Conflict):
            edits.protect(plan, changed, 1)
    changed = plan.model_copy(deep=True)
    changed.clips[0].music_start = 9
    with pytest.raises(edits.Conflict):
        edits.protect(plan, changed, 1)
    with pytest.raises(ValueError, match="offset"):
        contracts.validate_plan(changed, assets, 4)
    changed.clips[0].cue = None
    with pytest.raises(ValueError, match="offset"):
        contracts.validate_plan(changed, assets, 4)
    assert not ({"model", "review", "clean_voice", "stabilize"} & opts.model_dump().keys())


@pytest.mark.integration
def test_score_decodes_selected_passage_and_optional_processing(tmp_path):
    source = tmp_path / "demo.mp4"
    track = tmp_path / "score.wav"
    media.run(
        media.command()
        + [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=360x200:r=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=480",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(source),
        ]
    )
    media.run(
        media.command()
        + ["-f", "lavfi", "-i", "sine=frequency=880:duration=1.2", "-af", "adelay=1200:all=1", str(track)]
    )
    path = film._score(
        [(0, "a"), (film.RATE, None)],
        {"a": track},
        {"a": {"duration_us": 2_400_000}},
        tmp_path,
        {0: round(1.2 * film.RATE)},
    )
    assert path.stat().st_size == film.RATE * 4 and max(array("h", path.read_bytes())) > 1000
    clip = contracts.Clip(asset_id=uuid4(), start=0, end=1, focus="dialogue")
    pcm = tmp_path / "location.pcm"
    film._part(
        source,
        tmp_path / "take.mp4",
        pcm,
        clip,
        True,
        30,
        30,
        True,
        True,
        True,
        film._encoder(30),
        clean_voice=True,
        stabilize=True,
    )
    assert pcm.stat().st_size == film.RATE * 4 and max(array("h", pcm.read_bytes())) > 300


def test_context_crosses_grid_boundaries_without_repeating_the_exchange(tmp_path):
    shots, window = draft(tmp_path)
    src = studio.sources([window])
    updated = studio._story_arcs(shots, src)
    assert updated[0].start <= 1 and updated[0].end >= 7.3
    assert updated[0].quality > shots[0].quality
    assert updated[1:] == shots[1:]
    assert studio._event("Мы на вокзале") and studio._event("Расскажи, как это было?")
    assert studio._event("Включи камеру") and studio._event("Пора домой")
    assert not studio._event("Продолжение следует")
    opts = contracts.Montage(target_seconds=10, tracks=[])
    moments = [replace(updated[0], anchor=True), updated[0], *updated[1:]]
    plan = montage.compose("One chapter", opts, moments)
    assert sum(c.focus == "dialogue" for c in plan.clips) == 1
    assert sum(c.end - c.start for c in plan.clips) <= 10.00001
    assert any(c.focus == "scenery" for c in plan.clips)


@pytest.mark.parametrize("duration,protected,expected", [(2, False, 1), (2, True, 0), (0.5, False, 0)])
def test_critic_only_replaces_confirmed_repetition_and_preserves_duration(
    tmp_path, monkeypatch, duration, protected, expected
):
    from vmerger.direction import Frame

    _, window = draft(tmp_path)
    signatures = [0] * 6 + [2**32 - 1] * 3 + [2**48 - 1] * 3
    window = replace(window, frames=tuple(Frame(0.9, 0.3, s, 128) for s in signatures))
    src = studio.sources([window])
    shots = [
        Moment(window.key, i * 3, i * 3 + (duration if i == 3 else 2), 1.0 - i * 0.1, 0, chapter="Day")
        for i in range(4)
    ]
    monkeypatch.setattr(studio, "_board", lambda *a: window.sheet)

    def ask(prompt, sheet, schema):
        menu = prompt.split("EDIT MENU\n")[1].splitlines()
        repeats = [line for line in menu if "Replace repeated cut 2" in line]
        assert bool(repeats) != protected
        return json.dumps({"edit": 0 if protected else int(repeats[0].split(".")[0])})

    report = dict(reviewed=0, boards=0, swaps=0, reverted=False)
    opts = contracts.Montage(style="highlights", target_seconds=6, tracks=[])
    final = studio._review(
        ask, shots, src, opts, "", tmp_path, {1} if protected else set(), lambda *_: None, report
    )
    assert report["swaps"] == expected
    assert report["reverted"] == (duration < 1)
    assert (shots[1] not in final) == bool(expected)
    assert not studio._duplicate(shots[1], shots[2], src)
    assert not studio._duplicate(replace(shots[1], voice=1), shots[2], src)
    assert studio._duplicate(replace(shots[0], voice=1), replace(shots[0], voice=1), src)


def test_music_reserves_the_repeated_phrase_for_peak_action():
    song = soundtrack.Track(
        12, 0.6, 0.25, None, 0, ((0.3, 0.1, 0),) * 4 + ((0.8, 0.1, 1),) * 3 + ((0.3, 0.1, 0),) * 5
    )
    keys = [str(uuid4()), str(uuid4())]
    clips = [contracts.Clip(asset_id=k, start=0, end=3, focus="scenery") for k in keys]
    moments = [Moment(k, 0, 3, 1, 0, energy=level) for k, level in zip(keys, [0.1, 1.0])]
    assert soundtrack._entry(song, clips, 0, moments) == 1
    assert soundtrack._entry(song, clips[::-1], 0, moments) == 4


def test_friends_preserves_arrival_signoff_and_explicit_requests(tmp_path):
    key = str(uuid4())
    lines = [
        Line(0, 3, "Мы в Берлине."),
        Line(25, 28, "Всем спасибо, до встречи!"),
        Line(28.1, 30, "Отличная поездка."),
        Line(35, 38, "В какой автобус садиться?"),
    ]
    window = Window(key, 0, 45, 45, tmp_path / "sheet", lines)
    src = studio.sources([window])
    shots = [
        Moment(key, 0, 3, 1, 1, "dialogue", chapter="First"),
        Moment(key, 4, 22, 1, 0, chapter="Middle"),
        Moment(key, 25, 28, 1, 1, "dialogue", chapter="Last"),
        Moment(key, 30, 34, 1, 0, chapter="Last"),
        Moment(key, 35, 38, 1, 1, "dialogue", chapter="Last"),
    ]
    options = contracts.Montage(style="friends", target_seconds=18)
    final, protected = studio._bookends(shots, src, set(), options)
    assert final[0].anchor and final[2].anchor and protected == {0, 2}
    assert final[2].end == 30 and final[-1] == shots[3] and len(final) == 4
    explicit, protected = studio._bookends(shots, src, {4}, options)
    assert explicit[-1] == shots[4] and 4 in protected
    options.style = "cinematic"
    assert studio._bookends(shots, src, set(), options) == (shots, set())


def test_empty_selection_first_rechecks_only_visible_footage_with_same_model(tmp_path):
    from vmerger import direction, offline_ai

    _, window = draft(tmp_path)
    dark = replace(window, lines=[], frames=direction.measure(bytes(2304 * 24)))
    visible = replace(window, lines=[], frames=direction.measure(bytes([30, 220]) * 1152 * 24))
    replies = []

    def select(prompt, sheet, schema):
        choices = schema["properties"]["kind"]["enum"]
        replies.append(choices)
        return json.dumps(
            dict(
                peak=0,
                kind="skip" if "skip" in choices else "visual",
                first=0,
                last=0,
                frame=3,
                score=3,
                topic="city",
            )
        )

    opts = contracts.Montage(style="friends")
    result = offline_ai.select_windows([dark, visible], opts, "", select, lambda *_: None)
    assert len(result) == 1 and not result[0].voice
    assert replies == [["visual", "skip"], ["visual", "skip"], ["visual"]]
    replies.clear()
    result = offline_ai.select_windows([dark], opts, "", select, lambda *_: None)
    assert not result and replies == [["visual", "skip"]]


def test_night_treatment_requires_dark_measurements_at_both_ends():
    shots = [
        Moment(
            str(uuid4()),
            0,
            6,
            2,
            1,
            "dialogue",
            chapter="Day",
            entry_light=left,
            exit_light=right,
            recording=recording,
        )
        for left, right, recording in [
            (4, 13, False),
            (8, 73, False),
            (0, 0, False),
            (7, 12, True),
            (None, None, False),
        ]
    ]
    opts = contracts.Montage(style="friends", tracks=[])
    story = montage.compose("Night", opts, shots)
    assert [c.effect for c in story.clips] == ["night", "none", "none", "none", "none"]
    assert story.clips[3].focus == "recording"
    opts.review = False
    assert all(c.effect == "none" for c in montage.compose("Fast", opts, shots).clips)


@pytest.mark.integration
def test_night_effect_lifts_shadows_while_preserving_the_frame():
    def luma(effect):
        pixels = media.run(
            media.command()
            + [
                "-f",
                "lavfi",
                "-i",
                "color=c=0x141414:s=160x90:r=1",
                "-vf",
                media.EFFECTS[effect] + ",format=gray",
                "-frames:v",
                "1",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
        )
        assert len(pixels) == 160 * 90
        return sum(pixels) / len(pixels)

    assert luma("none") + 10 < luma("night") < 90
