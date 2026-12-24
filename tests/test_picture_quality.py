import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from experiments import quality, ratings, review
from vmerger import contracts, cutaways, direction, offline_ai, outtakes, studio


def sample(focus="dialogue"):
    a, b = str(uuid4()), str(uuid4())
    plan = contracts.StoryPlan(
        title="Demo",
        summary="Demo",
        montage=contracts.Montage(
            full_hd=False, tracks=[], full_review=True, mastered=True, story_mode="story", cut_style="auto"
        ),
        clips=[contracts.Clip(asset_id=a, start=0, end=16, focus=focus)],
    )
    assets = {
        k: {"kind": "video", "duration_us": 40_000_000, "metadata": {"has_audio": True}} for k in (a, b)
    }
    frames = [direction.Frame(0.82, 0.16, 0xFFFF, 105)] * 160
    other = [direction.Frame(0.81, 0.18, 0xF0F0F0F0, 94)] * 160
    if focus == "recording":
        frames[:48] = [direction.Frame(0.01, 0.01, 0, 4)] * 48
        frames[64:112] = other[:48]
        frames[112:] = [direction.Frame(0.7, 0.23, 0xAAAAAAAA, 100)] * 48
    windows = {key: SimpleNamespace(dense=values) for key, values in ((a, frames), (b, other))}
    sources = {key: studio.Source([w], [], (), 40) for key, w in windows.items()}
    sources[a].lines = [offline_ai.Line(0, 7, ""), offline_ai.Line(7.4, 16, "")]
    return plan, assets, sources


def test_recording_is_covered_only_by_two_safe_unused_views_with_identical_audio_plan():
    plan, assets, src = sample("recording")
    old = plan.model_copy(deep=True)
    stats = {}
    cutaways.improve(None, plan, src, stats, outtakes.occupied(plan), Path())
    assert stats["repaired_recordings"] == 1
    assert stats["inserts"] == 2
    assert quality.retained(old, plan)
    assert contracts.validate_plan(plan, assets, 16) == 16
    one, two = plan.clips[0].cutaways
    assert not one.asset_id and not two.asset_id
    assert one.offset == 0 and one.offset + one.seconds == two.offset
    assert one.start >= 16 and two.start >= 16
    assert len(quality.visits(plan)) == 3
    assert sum(b - a for a, b in quality.visits(plan)) == pytest.approx(16)
    assert cutaways.exposure(plan.clips) == cutaways.exposure(old.clips)
    assert not quality.retained(plan, old)
    plan.clips[0].end -= 0.2
    assert not quality.retained(old, plan)


def test_dark_scene_keeps_original_if_only_partial_repair_is_available():
    plan, _, src = sample("recording")
    taken = outtakes.occupied(plan)
    key = next(iter(src))
    taken[key].append((27, 40))
    booked = list(taken[key])
    stats = {}
    cutaways.improve(None, plan, src, stats, taken, Path())
    assert not stats["repaired_recordings"]
    assert taken[key] == booked and not plan.clips[0].cutaways
    plan.clips[0].end = 30
    src[key].windows[0].dense[:] = [direction.Frame(0.01, 0, 1, 1)] * 160
    assert not cutaways.dark_ranges(plan.clips[0], src[key])


@pytest.mark.parametrize(
    "reason",
    [
        "location",
        "reaction",
        "warning",
        "title",
        "prior",
        "declined",
        "classic",
        "off",
        "quick",
        "duplicate",
        "bonus",
        "speaking",
        "not_reviewed",
    ],
)
def test_protected_or_unrelated_material_is_skipped(monkeypatch, reason):
    plan, _, src = sample()
    a, b = src
    c = plan.clips[0]
    stats = {}
    if reason == "location":
        stats["script"] = SimpleNamespace(places={b: "next"})
    if reason == "reaction":
        src[a].reactions = ((8, 1, 1),)
    if reason == "warning":
        c.speech_warning = True
    if reason == "title":
        c.role = "place"
    if reason == "prior":
        c.cutaways = [contracts.Cutaway(offset=0, seconds=1, start=20)]
    if reason == "classic":
        plan.montage.story_mode = "classic"
    if reason == "off":
        plan.montage.cut_style = "off"
    if reason == "quick":
        plan.montage.full_review = False
    if reason == "not_reviewed":
        plan.montage.review = False
    if reason == "duplicate":
        src[b].windows = src[a].windows
    if reason == "speaking":
        src[b].lines = [offline_ai.Line(0, 40, "")]
    taken = outtakes.occupied(plan)
    if reason == "bonus":
        taken[b].append((0, 40))
    old = plan.model_copy(deep=True)

    def decide(ask, clip, choices, *args):
        assert reason == "declined"
        return None

    monkeypatch.setattr(cutaways, "_approve", decide)
    cutaways.improve(lambda *_: None, plan, src, stats, taken, Path())
    assert plan == old


def test_director_can_approve_a_distinct_nearby_cutaway(monkeypatch, tmp_path):
    plan, assets, src = sample()
    a, b = src
    stats = {}
    prompts = []

    def board(root, shots, sources):
        assert [x.key for x in shots] == [a, b]
        return root / "preview"

    monkeypatch.setattr(studio, "_board", board)
    monkeypatch.setattr(cutaways.screenplay, "_label_board", lambda x, n: x)

    def ask(prompt, sheet, schema):
        assert sheet.name == "preview"
        return '{"best":"B"}'

    cutaways.improve(ask, plan, src, stats, outtakes.occupied(plan), tmp_path, prompts.append)
    assert prompts and stats["context_views"] == stats["context_checks"] == 1
    assert contracts.validate_plan(plan, assets, 30) == 16
    assert cutaways.exposure(plan.clips) == {a: 12, b: 4}
    view = plan.clips[0].cutaways[0]
    assert view.offset == 7 and view.seconds == 4
    assert quality.visits(plan) == [(0, 7), (7, 11), (11, 16)]


def test_control_timeline_failed_checks_are_independent():
    row = dict(
        video_s=60,
        target_ok=True,
        integrity_ok=True,
        audio_sha256="hash",
        reuse_s=0,
        privacy_flags=[],
        audio_checks=[],
        picture_checks=[],
        reviewed_frames=60,
        dark_s=5,
        dark_recording_s=5,
        largest_source_pct=57,
        speech_s=12,
        joins=6,
        listen_s=[1],
        speech_risk=1,
        sources=5,
    )
    assert all(quality.checks(row, dict(row, dark_s=0, dark_recording_s=0), timeline_ok=True).values())
    for name, change in [
        ("decoded_audio", dict(audio_sha256="other")),
        ("darkness", dict(dark_recording_s=4)),
        ("no_reuse", dict(reuse_s=0.1)),
        ("no_lost_sources", dict(sources=4)),
        ("technical", dict(video_s=59.9)),
        ("speech", dict(listen_s=[3])),
        ("no_new_alerts", dict(privacy_flags=[{"at": 7}])),
        ("no_new_alerts", dict(reviewed_frames=0)),
        ("dominance", dict(largest_source_pct=60)),
    ]:
        flags = quality.checks(row, dict(row, **change), timeline_ok=True)
        assert [k for k, v in flags.items() if not v] == [name]


def test_visual_similarity_checks_three_frames_per_shot():
    image = bytes([40, 90]) * 1152
    results = quality.compare_views(image * 10 + bytes([227]) * 2304 * 5, [(0, 1), (1, 2), (2, 3)])
    assert results["views"] == 3 and results["similar_at"] == [1]
    with pytest.raises(ValueError):
        quality.compare_views(b"", [(0, 1)])
    with pytest.raises(ValueError):
        quality.compare_views(image * 4, [(0, 1), (1, 2)])


def test_version_blind_results_keep_unanswered_fields_separate_from_zero():
    metrics = [
        dict(dataset="trip", arm=arm, output_sha256=digest * 64, video_s=30, joins=4)
        for arm, digest in zip(quality.VERSIONS, ("a", "b"), strict=True)
    ]
    assert review.methods(metrics) == quality.VERSIONS
    result = dict(
        id="trip",
        order=["v52", "v51"],
        exports=["b" * 16, "a" * 16],
        blind=dict.fromkeys(ratings.QUESTIONS, "v52"),
        observations={"v52": {"edits": 1, "speech": 0, "dark_s": 0.3}},
    )
    ballot = {"viewer": "anon", "results": [result]}
    first, second = ratings.viewer_metrics(metrics, [ballot])
    assert first["edits_per_min"] is None and first["confirmed_speech_pct"] is None
    assert second["preferred_pct"] == 100 and second["edits_per_min"] == 2
    assert second["confirmed_speech_pct"] == 0 and second["unintended_dark_pct"] == 1
    result["observations"]["v52"]["speech"] = 7
    with pytest.raises(ValueError):
        ratings.viewer_metrics(metrics, [ballot])


def test_frozen_trials_reject_silent_overwrites_and_modified_inputs(tmp_path):
    base, root = tmp_path / "runs", tmp_path / "experiment"
    folder = base / "trip"
    folder.mkdir(parents=True)
    trial = {"assets": {}}
    (folder / "trial.json").write_text(json.dumps(trial))
    rows = []
    for arm in ("local", "device"):
        vid = folder / (arm + ".mp4")
        vid.write_bytes(arm.encode())
        sha = quality.digest(vid)
        rows.append(dict(dataset="trip", arm=arm, output_sha256=sha))
        (folder / (arm + ".json")).write_text(
            json.dumps(dict(sha256=sha, arm=arm, trial=contracts.canonical_hash(trial)))
        )
    (base / "metrics.json").write_text(json.dumps(rows))
    quality.freeze(base, root)
    assert quality.locked(base, root, "trip")[0] == trial
    with pytest.raises(FileExistsError):
        quality.freeze(base, root)
    (folder / "trial.json").write_text("{}")
    with pytest.raises(ValueError, match="reference has changed"):
        quality.locked(base, root, "trip")


def test_checkpoint_only_compares_the_same_sources_and_same_dialogue(tmp_path):
    (tmp_path / "reference.json").write_text("frozen")
    entry = dict(
        arm="v52",
        dataset="trip",
        output_sha256="video",
        audio_sha256="audio",
        video_s=60,
        dark_s=1,
        sources=5,
        longest_view_s=14,
        largest_source_pct=51,
        similar_joins=0,
        speech_risk=1,
    )
    before = quality.snapshot(tmp_path, [entry])
    better = quality.snapshot(tmp_path, [dict(entry, output_sha256="new video", dark_s=0, sources=6)])
    assert quality.regressions(before, better) == {}
    worse = quality.snapshot(tmp_path, [dict(entry, dark_s=4, sources=4, audio_sha256="changed")])
    assert quality.regressions(before, worse) == {"trip": ["audio_sha256", "dark_s", "sources"]}
    (tmp_path / "reference.json").write_text("different")
    with pytest.raises(ValueError, match="verified reference"):
        quality.regressions(before, quality.snapshot(tmp_path, [entry]))


def test_check_reads_existing_checkpoint_without_rewriting_it(monkeypatch, tmp_path):
    plan, _, _ = sample()
    (tmp_path / "reference.json").write_text(
        json.dumps({"collections": {"trip": {}}, "checks": ["decoded_audio"]})
    )
    folder = tmp_path / "trip"
    folder.mkdir()
    ref = dict(plan=plan.model_dump(mode="json"), speech_intervals={}, trial="frozen")
    for v in quality.VERSIONS:
        (folder / f"{v}.mp4").write_bytes(b"synthetic")
    ref["sha256"] = quality.digest(folder / "v51.mp4")
    candidate = dict(ref, arm="v52", reference=quality.digest(tmp_path / "reference.json"))
    (folder / "v52.json").write_text(json.dumps(candidate))
    monkeypatch.setattr(quality, "locked", lambda *args: ({}, ref))
    monkeypatch.setattr(quality, "checks", lambda *args, **kwargs: {"decoded_audio": True})

    def measured(path, trial, export, intervals, name, version):
        return dict(
            arm=version,
            dataset=name,
            output_sha256=export["sha256"],
            audio_sha256="same",
            video_s=16,
            dark_s=0,
            sources=1,
            longest_view_s=16,
            largest_source_pct=100,
            similar_joins=0,
            speech_risk=None,
        )

    monkeypatch.setattr(quality, "measurements", measured)
    checkpoint = tmp_path / "checkpoint.json"
    quality.audit(tmp_path, tmp_path)
    assert not checkpoint.exists()
    quality.audit(tmp_path, tmp_path, record=True)
    state = (checkpoint.read_bytes(), checkpoint.stat().st_mtime_ns)
    quality.audit(tmp_path, tmp_path, against=checkpoint)
    assert state == (checkpoint.read_bytes(), checkpoint.stat().st_mtime_ns)
    with pytest.raises(FileExistsError):
        quality.audit(tmp_path, tmp_path, record=True)
