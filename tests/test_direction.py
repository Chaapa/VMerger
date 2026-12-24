import json
from array import array
from dataclasses import replace
from uuid import uuid4

import pytest

from vmerger import contracts, direction, edits, jobs, montage, soundtrack
from vmerger import offline_ai as ai
from vmerger.direction import Note
from vmerger.montage import Moment
from vmerger.soundtrack import Chapter, Track


def test_move_view_and_keep_audio_across_dark_frame(tmp_path):
    gray = bytes(2304) * 5 + bytes([40, 220]) * 1152 * 12
    frames = direction.measure(gray)
    assert len(frames) == 17 and frames[0].clarity == 0 and frames[8].clarity > 0.8
    line = ai.Line(0, 4, "камера закрыта, зато слышно прекрасно")
    win = ai.Window("camera", 0, 17, 17, tmp_path / "sheet", [line], frames=frames)
    pick = ai.Pick(peak=1, first=1, last=1, kind="visual", frame=1, score=4, topic="city")
    clip = Moment("camera", 0, 4, 0.8, 0)
    view = direction.observe(win, pick, clip)
    assert 5 <= view.moment.start < view.moment.end <= 17 and not view.excerpt
    spoken = replace(clip, voice=1, text="joke", recording=True)
    note = direction.observe(win, pick, spoken)
    assert note.moment.start == 0 and note.moment.recording and note.excerpt == line.text
    spare = direction.cutaway(win, pick, spoken, "friends")
    assert spare.moment.start > spoken.end and not spare.moment.talking
    assert direction.cutaway(win, pick, replace(spoken, end=15), "friends") is None
    wall = replace(win, lines=[replace(line, end=17)])
    assert direction.cutaway(wall, pick, spoken, "friends") is None


def test_similar_retakes_lower_priority_and_specific_request_counts():
    clip = Moment("video", 0, 7, 0.8, 1, "dialogue")
    first = Note(clip, "people", "сейчас пойдем кататься на велосипедах")
    view = Note(replace(clip, voice=0, text=""), "nature", "", 15)
    notes = direction._rate(
        [first, first, view, replace(view, signature=14), replace(view, signature=0xFF00)],
        "Сохрани велосипеды",
    )
    assert notes[0].moment.highlight and notes[0].moment.quality > clip.quality
    assert not notes[1].moment.highlight and notes[1].moment.quality < 0.18
    assert notes[3].moment.quality < notes[2].moment.quality == notes[4].moment.quality


def test_joint_direction_all_chapters_and_bounded_answers():
    notes = [Note(Moment(str(uuid4()), 0, 6, 0.8, 0), "city", f"clip{i}") for i in range(150)]
    options = contracts.Montage(target_seconds=228, tracks=[])
    groups = direction._groups(notes, options)
    assert len(groups) == 6

    def choose(prompt, sheet, schema):
        assert sheet is None and "clip0" in prompt and f"clip{groups[-1][0]}" in prompt
        assert schema["properties"]["peak"]["enum"] == [2, 3, 4, 5]
        return json.dumps({"opening": 1, "peak": 4, "ending": 6})

    moments = direction.direct(choose, notes, options, "поездка")
    assert len([m for m in moments if m.anchor]) == 6
    assert moments[groups[3][0]].energy >= 0.9 and moments[-1].energy <= 0.35
    plan = montage.compose("Trip", options, moments)
    titles = [c.chapter for c in plan.clips if c.chapter]
    assert len(titles) == 6 and "Начало" in titles[0] and "Финал" in titles[-1]
    assert [c.asset_id for c in plan.clips] == sorted(
        [c.asset_id for c in plan.clips], key=lambda k: [m.key for m in moments].index(str(k))
    )
    assert direction.direct(None, [], options, "") == []
    with pytest.raises(jobs.EditError, match="chapter"):
        direction.direct(lambda *a: '{"opening":2,"peak":3,"ending":20}', notes, options, "")


@pytest.mark.parametrize("style", ["friends", "cinematic", "highlights"])
def test_chapter_partitions_preserve_short_and_long_trips(style):
    for count in (1, 2, 3, 4, 6, 14, 53, 137, 360, 1440):
        notes = [Note(Moment(str(i // 5), i * 20, i * 20 + 19, 1, 1), "people", "") for i in range(count)]
        groups = direction._groups(notes, contracts.Montage(style=style, target_seconds=3600))
        assert 1 <= len(groups) <= 24 and all(groups)
        assert [i for group in groups for i in group] == list(range(count))


def test_analyse_bass_phase_and_silence(tmp_path, monkeypatch):
    file = tmp_path / "track"
    file.touch()
    pcm = array("h")
    for step in range(1000):
        pcm.extend([20000 if 12 <= step % 50 < 15 else 0, 1100] * 40)
    monkeypatch.setattr(soundtrack.media, "run", lambda args: pcm.tobytes())
    result = soundtrack.listen(file, 10)
    assert result.beat == 0.5 and 0.11 <= result.phase <= 0.14 and result.energy > 0
    monkeypatch.setattr(soundtrack.media, "run", lambda args: bytes(10000))
    assert soundtrack.listen(file, 10) == Track(10, 0, 0, None, 0)


def test_scoring_matches_energy_avoids_looping_and_leaves_space_for_speech():
    parts = [Chapter(0, 110, 0.15, 0.95), Chapter(6, 125, 0.85, 0), Chapter(12, 120, 0.2, 0.6)]
    library = {
        "busy": Track(200, 0.2, 1, None, 0),
        "fast": Track(180, 0.9, 0.9, None, 0),
        "soft": Track(200, 0.2, 0.2, None, 0),
        "short": Track(4, 0.2, 0.1, None, 0),
        "silence": Track(500, 0, 0, None, 0),
    }
    assert soundtrack.sequence(parts, library, set()) == [(0, "soft"), (6, "fast"), (12, "busy")]
    assert soundtrack.sequence(parts[:1], library, {"busy"}) == [(0, "busy")]
    assert soundtrack.sequence(parts, {}, set()) == []
    assert soundtrack.sequence(parts, {"fast": library["fast"]}, set()) == [(0, "fast")]


def test_music_cues_validated_locked_and_no_retiming_speech():
    a, b, song = [str(uuid4()) for _ in range(3)]
    audio = {"kind": "audio", "original_name": "korean hip hop.wav", "metadata": {"license_confirmed": True}}
    video = {"kind": "video", "duration_us": 20_000_000}
    assets = {a: video, b: video, song: audio}
    library = {song: Track(14, 0.4, 0.3, 0.5, 0.1)}
    plan = contracts.StoryPlan(
        title="trip",
        summary="",
        montage=contracts.Montage(tracks=[song]),
        clips=[
            contracts.Clip(asset_id=a, start=1, end=4, chapter="Arrival", focus="scenery"),
            contracts.Clip(asset_id=b, start=1, end=4, focus="scenery"),
            contracts.Clip(asset_id=a, start=7, end=10, chapter="Goodbye", focus="dialogue"),
        ],
    )
    old = plan.model_dump(mode="json")
    assert "cue" not in old["clips"][0] and "music_style" not in old["montage"]
    moments = [Moment(a, 0, 5, 0.5, 0), Moment(b, 0, 5, 0.5, 0), Moment(a, 7, 10, 1, 1)]
    assert soundtrack.preferred("friends", "корейский рэп", assets) == {song}
    soundtrack.arrange(plan, moments, assets, library, "korean")
    assert plan.clips[0].cue == 1 and plan.clips[0].end == 4.1 and plan.clips[1].start == 1.1
    assert plan.clips[1].end == 4 and plan.clips[2].start == 7
    assert contracts.validate_plan(plan, assets, 9) == pytest.approx(9)
    bad = plan.model_copy(deep=True)
    bad.clips[0].cue = 2
    with pytest.raises(ValueError, match="cue"):
        contracts.validate_plan(bad, assets, 9)
    bad.clips[0].cue = None
    with pytest.raises(edits.Conflict):
        edits.protect(plan, bad, 1)
    bad.clips[1].cue = 1
    with pytest.raises(ValueError, match="cue"):
        contracts.validate_plan(bad, assets, 9)
    audio["metadata"]["license_confirmed"] = False
    with pytest.raises(ValueError, match="licensed"):
        soundtrack.arrange(plan, moments, assets, library, "korean")


def test_relative_comparison_has_two_independent_orders_and_keeps_context():
    moments = [Moment(str(uuid4()), 0, 10, 1, 1, "dialogue") for _ in range(12)]
    exchanges = [(i, f"scene-{i:02}") for i in range(len(moments))]
    requests = []

    def choose(prompt, sheet, schema):
        ids = [int(line.split("scene-")[1]) for line in prompt.splitlines() if "scene-" in line]
        requests.append(ids)
        return json.dumps({"best": ids.index(8) + 1 if 8 in ids else 0, "second": 0})

    ai._compare_dialogue(choose, moments, exchanges, "", lambda *_: None)
    assert len(requests) == 4
    assert requests[0] == [0, 2, 4, 6, 8, 10] and requests[3] == [11, 10, 9, 8, 7, 6]
    assert moments[8].quality == 3 and sum(m.highlight for m in moments) == 1
    question = ai.Line(0, 1, "Все в сборе?")
    reply = ai.Line(1, 2, "Кроме оператора!")
    assert (
        direction._exchange([question, reply])
        > direction._exchange([question])
        > direction._exchange([reply, reply])
    )


def test_chapter_metadata_never_copies_transcript_or_personal_names():
    note = Note(Moment("clip", 0, 6, 1, 1, "dialogue"), "people", "В аэропорту. PRIVATE_TEST_SPEECH")
    assert direction._title(note, "people") == "Перелёт"
    assert direction._title(replace(note, excerpt="PRIVATE_TEST_SPEECH"), "city") == "Город"
    footage = replace(note, moment=replace(note.moment, voice=0))
    assert direction._title(footage, "quiet") == "Передышка"


def test_use_spoken_arrival_and_farewell_while_avoiding_overlapping_dialogue(tmp_path):
    key = str(uuid4())
    lines = [
        ai.Line(0, 2, "Мы уже в Лиссабоне."),
        ai.Line(2, 5, "Мы добрались!"),
        ai.Line(15, 18, "До встречи, друзья!"),
    ]
    win = ai.Window(key, 0, 20, 20, tmp_path / "window.jpg", lines)
    pick = ai.Pick(peak=3, first=3, last=3, kind="visual", frame=5, score=4, topic="city")
    assert direction.story_value("Мы уже в Лиссабоне.", "") > 0
    assert direction.story_value("Мы в хорошем настроении.", "") == 0
    assert direction.story_value("Корейские блюда", "Корейский рэп") == 0
    assert direction.story_value("Корейские блюда", "Оставь корейские блюда") > 0
    assert direction.story_value("Поехали за мороженым", "Сохрани мороженое") > 0
    event = ai._story_beat(win, pick, Moment(key, 0, 5, 1, 1, "dialogue"), "")
    assert 14 < event.moment.start < 15 and event.moment.end >= 18 and event.moment.voice
    assert event.moment.text == "dialogue"
    assert ai._story_beat(win, pick, Moment(key, 0, 18, 1, 1, "dialogue"), "") is None
    ordinary = Note(Moment(key, 0, 15, 1, 1, "dialogue"), "people", "обычный день")
    assert direction._rate([ordinary, event], "")[1].moment.quality > ordinary.moment.quality


def test_dark_to_bright_dip_avoids_flashing_and_preserves_a_locked_fade():
    key = str(uuid4())
    moments = [
        Moment(key, 0, 6, 1, 1, "dialogue", chapter="First", entry_light=40, exit_light=30),
        Moment(key, 6, 9, 1, 0, chapter="First", entry_light=123, exit_light=135),
        Moment(key, 9, 13, 1, 0, chapter="First", entry_light=15, exit_light=41),
        Moment(key, 13, 19, 1, 0, chapter="First", entry_light=94, exit_light=102),
    ]
    story = montage.compose("night", contracts.Montage(target_seconds=19, tracks=[]), moments)
    assert [c.dip for c in story.clips] == [False, True, False, True]
    assert sum(c.end - c.start for c in story.clips) == 19
    assert "dip" not in story.clips[0].model_dump()
    changed = story.model_copy(deep=True)
    changed.clips[1].dip = False
    edits.protect(story, changed, 5)
    with pytest.raises(edits.Conflict):
        edits.protect(story, changed, 6)
    assert not montage._light_change(72, 88)
    assert not montage._light_change(None, 90)
