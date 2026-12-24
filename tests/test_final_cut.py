from types import SimpleNamespace
from uuid import uuid4

import pytest

from experiments.paired_metrics import cut_metrics
from vmerger import contracts, dialogue, direction, final_cut, offline_ai, screenplay, studio

Line = offline_ai.Line


def fixture():
    keys = [str(uuid4()) for _ in range(4)]
    clips = [
        contracts.Clip(asset_id=k, start=0, end=6, focus=focus)
        for k, focus in zip(keys, ("dialogue", "scenery", "scenery", "dialogue"), strict=True)
    ]
    assets = {k: {"kind": "video", "duration_us": 30000000, "metadata": {"has_audio": True}} for k in keys}
    sources = {}
    for i, k in enumerate(keys):
        frames = [direction.Frame(0.65, 0.18, 65535 << (i * 12), 109)] * 120
        sources[k] = studio.Source([SimpleNamespace(dense=frames)], [], (), 30)
    story = contracts.StoryPlan(
        title="Test",
        summary="Draft",
        clips=clips,
        montage=contracts.Montage(
            tracks=[], review=True, full_review=True, story_mode="story", cut_style="auto"
        ),
    )
    return story, assets, sources


def run(story, assets, sources, reserved=None):
    before = contracts.validate_plan(story, assets, 60)
    report = {}
    final_cut.refine(story, sources, report, reserved=reserved)
    assert contracts.validate_plan(story, assets, 60) == pytest.approx(before, abs=1e-7)
    assert cut_metrics(story, {}, 4)["reuse_s"] == 0
    return report


def test_silent_film_does_not_claim_speech_was_transcribed():
    story, _, _ = fixture()
    for clip in story.clips:
        clip.focus = "scenery"
    events = []
    assert dialogue.prepare(story, None, None, events.append) == ({}, 0)
    assert dialogue.review(story, {}, 0, None, None, None, None, None, events.append) == []
    assert not events


def test_rejoin_sentence_and_keep_insert_synced():
    story, assets, sources = fixture()
    c = story.clips[0]
    c.start = 2
    c.cutaways = [contracts.Cutaway(start=17, offset=1, seconds=1)]
    other = c.model_copy(update={"start": 6.85, "end": 10, "cutaways": []})
    story.clips.insert(1, other)
    sources[str(c.asset_id)].lines = [Line(1.5, 3, "Начало"), Line(5, 7.3, "Конец.")]
    report = run(story, assets, sources)
    assert report["final_gaps"] == report["final_heads"] == 1
    assert c.start == 1.5 and c.start + c.cutaways[0].offset == 3
    assert c.end == other.start == 6.85


def test_complete_an_answer_and_do_not_spend_bridge_or_title():
    story, assets, sources = fixture()
    first, title, view, last = story.clips
    title.chapter = "City"
    sources[str(first.asset_id)].lines = [Line(4, 6, "А дальше?"), Line(6, 7.1, "Приехали!")]
    last.start = 1
    last.cutaways = [contracts.Cutaway(start=20, offset=0, seconds=0.6, bridge="J")]
    sources[str(last.asset_id)].lines = [Line(0, 2, "Wait")]
    # The picture before a J cut is part of the bridge.
    run(story, assets, sources)
    assert first.end == title.end == view.end == 6
    last.cutaways = []
    sources[str(last.asset_id)].lines = []
    report = run(story, assets, sources)
    assert first.end == 7.55 and report["final_tails"] == 1 and title.end == 6


@pytest.mark.parametrize("reason", ["bonus", "insert", "private", "split", "no_room"])
def test_reservations_are_hard_constraints(reason):
    story, assets, sources = fixture()
    c = story.clips[0]
    s = sources[str(c.asset_id)]
    s.lines = [Line(5, 7, "Finish" if reason != "private" else "Не снимай меня")]
    bonus = None
    if reason == "bonus":
        bonus = story.model_copy(update={"clips": [c.model_copy(update={"start": 6, "end": 10})]})
    elif reason == "insert":
        c.cutaways = [contracts.Cutaway(start=6.01, offset=3, seconds=1)]
    elif reason == "split":
        c.cutaways = [contracts.Cutaway(bridge="L", start=15, offset=5, seconds=1)]
    elif reason == "no_room":
        for v in story.clips[1:3]:
            v.role = "place"
    previous = story.model_copy(deep=True)
    assert not run(story, assets, sources, bonus)["final_seconds"]
    assert story == previous


def test_camera_cheer_can_replace_a_black_view_without_trimming_voices():
    story, assets, sources = fixture()
    first, black, _, _ = story.clips
    black.end = 1.5
    story.clips[-1].end = 25
    s = sources[str(first.asset_id)]
    s.levels = (-32,) * 120 + (-11,) * 60 + (-35,) * 420
    sources[str(black.asset_id)].windows[0].dense[:] = [direction.Frame(0.02, 0, 0, 1)] * 120
    report = run(story, assets, sources)
    assert report["dark_removed"] == report["final_reactions"] == 1
    assert first.end == 9 and black not in story.clips
    assert not final_cut._swell(s, 0)
    assert not final_cut._swell(s, 12)


def test_opening_view_moves_off_speech_without_losing_its_role():
    story, assets, sources = fixture()
    first = story.clips[0]
    first.focus = "scenery"
    first.role = "teaser"
    first.start = 1.5
    s = sources[str(first.asset_id)]
    s.lines = [Line(0, 3, "Speech")]
    s.windows[0].dense[24:] = [direction.Frame(0.74, 0.12, 0x55555555, 125)] * 96
    assert run(story, assets, sources)["clean_views"] == 1
    assert first.start >= 6 and first.role == "teaser" and first.end - first.start == 4.5


@pytest.mark.parametrize(
    "text,flag",
    [
        ("Пожалуйста, не снимай меня", True),
        ("Do not record this", True),
        ("восемь семь ноль два три пять четыре", True),
        ("One two three", False),
        ("Сними красивый вид", False),
        ("мой номер", True),
    ],
)
def test_review_only_stores_a_warning(text, flag):
    story, _, sources = fixture()
    s = next(iter(sources.values()))
    first, rest = text.split(" ", 1)
    s.lines = [Line(1, 2, first), Line(2, 5, rest), Line(10, 11, "password")]
    screenplay.flag_speech(story, sources)
    assert story.clips[0].speech_warning is flag
    assert text not in story.model_dump_json()
