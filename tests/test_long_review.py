import json
from uuid import uuid4

import pytest

from experiments import long_review, long_samples, pairs, quality
from vmerger import contracts


def scene():
    a, b = str(uuid4()), str(uuid4())
    assets = {a: {"ordinal": 1}, b: {"ordinal": 2}}
    story = contracts.StoryPlan(
        title="Trial",
        summary="Trial",
        montage=contracts.Montage(
            target_seconds=65,
            tracks=[],
            model="4b",
            full_hd=False,
            title_style="off",
            mastered=True,
            full_review=True,
            story_mode="story",
            cut_style="auto",
        ),
        clips=[
            contracts.Clip(asset_id=a, start=30, end=84),
            contracts.Clip(
                asset_id=b,
                start=10,
                end=21,
                chapter="Two",
                cutaways=[
                    contracts.Cutaway(asset_id=a, start=0, offset=0, seconds=0.5, bridge="J"),
                    contracts.Cutaway(start=35, offset=5, seconds=3),
                ],
            ),
        ],
    )
    return assets, story


def test_picture_ownership_and_minute_boundaries():
    assets, story = scene()
    timeline = long_review.timeline(story, assets)
    shots = timeline["shots"]
    assert [(s["at"], s["end"]) for s in shots] == quality.visits(story)
    assert [s["kind"] for s in shots] == ["main", "J", "main", "insert", "main"]
    assert [s["start"] for s in shots] == [30, 0, 10.5, 35, 18]
    assert [s["source"] for s in shots] == [1, 1, 2, 2, 2]
    assert timeline["clips"][shots[1]["clip"] - 1]["source"] == 2
    assert timeline["chapters"][1] == {"at": 54, "title": "Two"}
    summary = long_review.pacing(timeline)
    assert summary["long_views"] == summary["short_views"] == 1
    assert summary["median_view_s"] == 3
    assert summary["by_minute"] == [
        {"at": 0, "sources": 2, "cuts": 3, "inserts": 2},
        {"at": 60, "sources": 1, "cuts": 1, "inserts": 0},
    ]


def test_two_inserts_can_completely_cover_the_original():
    assets, story = scene()
    clip = story.clips[1]
    clip.cutaways[0].seconds = 5
    clip.cutaways[1].seconds = 6
    schedule = long_review.timeline(story, assets)
    assert [s["kind"] for s in schedule["shots"]] == ["main", "J", "insert"]
    assert [(s["at"], s["end"]) for s in schedule["shots"]] == quality.visits(story)


def test_speech_may_continue_across_two_transcript_segments_without_a_pause():
    assets, story = scene()
    a, b = assets
    timings = {a: [[29.5, 30.15], [82, 84.01], [84.04, 86]], b: []}
    checks = long_review.speech_edges(story, timings, [])
    assert checks["opening_in_speech"]
    assert checks["additional_tail_s"] == [54.0]
    assert long_review.speech_edges(story, timings, [54.0])["additional_tails"] == 0
    timings[a][-1][0] = 84.14
    assert long_review.speech_edges(story, timings, [])["additional_tails"] == 0


def test_omitted_speech_in_one_recording_is_distinct_from_continuous_sound():
    assets, story = scene()
    a, b = assets
    timings = {a: [[82, 86]], b: []}
    later = story.clips[1]
    later.asset_id = story.clips[0].asset_id
    later.start, later.end = 84.833, 95
    checks = long_review.speech_edges(story, timings, [54.0])
    assert checks["speech_gaps"] == [{"at": 54.0, "duration": 0.833}]
    later.start = 84
    assert long_review.speech_edges(story, timings, [])["speech_gaps"] == []


def test_observations_are_separate_from_viewer_scores_and_deduplicate_prompts():
    row = dict(
        dataset="trip",
        output_sha256="hash",
        video_s=600,
        listen_s=[8.0],
        speech_gaps=[{"at": 8.0, "duration": 0.6}],
        opening_in_speech=True,
        additional_tail_s=[20.0],
    )
    assert long_review.observations(row, [])["changes"] is None
    edits = [{"at": t, "kind": "change"} for t in [0, 7.8, 20.25, 30]]
    result = long_review.observations(row, [*edits, {"at": 4, "kind": "option"}])
    assert result["changes_per_min"] == 0.4
    assert result["basic_prompts"] == result["changes_near_basic"] == 1
    assert result["expanded_prompts"] == result["changes_near_expanded"] == 3


@pytest.fixture()
def trial(tmp_path, monkeypatch):
    folder = tmp_path / "trip"
    folder.mkdir()
    assets, story = scene()
    info = {"assets": assets, "available": len(assets), "seconds": 65, "model": "4b"}
    pairs.save(folder / "trial.json", info)
    movie = folder / "device.mp4"
    movie.write_bytes(b"fixture")
    record = {
        "plan": story.model_dump(mode="json"),
        "trial": contracts.canonical_hash(info),
        "arm": "device",
        "sha256": quality.digest(movie),
        "speech_intervals": dict.fromkeys(assets, []),
        "review": {"repairs": []},
        "elapsed_s": 100,
        "planning_s": 45,
        "render_s": 55,
        "peak_rss_mib": 75,
    }
    pairs.save(folder / "device.json", record)

    def fake(*args):
        return {
            "dataset": "trip",
            "video_s": 65,
            "views": 5,
            "listen_s": [],
            "target_ok": True,
            "integrity_ok": True,
            "output_sha256": record["sha256"],
        }

    monkeypatch.setattr(quality, "measurements", fake)
    return folder, record


def test_checked_artifact_locked_but_new_observations_allowed(trial):
    folder, record = trial
    root = folder.parent
    assert long_review.build(root, {}, record=True)
    checkpoint = root / "long-checkpoint.json"
    initial = checkpoint.read_bytes()
    with pytest.raises(FileExistsError):
        long_review.build(root, {}, record=True)
    annotation = {"at": 5, "kind": "keep", "text": "</script>keep"}
    pairs.save(folder / "notes.json", {"output_sha256": record["sha256"], "items": [annotation]})
    assert long_review.build(root, {"trip": "Example"})
    page = (root / "index.html").read_text(encoding="utf-8")
    assert "\\u003c/script>keep" in page and "Example" in page and "</script>keep" not in page
    assert checkpoint.read_bytes() == initial
    assert json.loads(initial) == json.loads((root / "metrics.json").read_bytes())
    record["elapsed_s"] += 1
    pairs.save(folder / "device.json", record)
    with pytest.raises(ValueError, match="checkpoint"):
        long_review.build(root, {})
    assert (root / "index.html").read_text(encoding="utf-8") == page


@pytest.mark.parametrize("reason", ["short_sample", "wrong_hash", "bad_notes", "range", "paired", "partial"])
def test_inconsistent_reports_are_refused(trial, reason):
    folder, record = trial
    if reason == "wrong_hash":
        (folder / "device.mp4").write_bytes(b"changed")
    elif reason == "short_sample":
        info = json.loads((folder / "trial.json").read_bytes())
        info["available"] += 1
        pairs.save(folder / "trial.json", info)
        record["trial"] = contracts.canonical_hash(info)
        pairs.save(folder / "device.json", record)
    elif reason in ("bad_notes", "range"):
        digest = record["sha256"] if reason == "range" else "wrong"
        item = {"at": 65 if reason == "range" else 0, "kind": "change", "text": "test"}
        pairs.save(folder / "notes.json", {"output_sha256": digest, "items": [item]})
    elif reason == "paired":
        pairs.save(folder / "local.json", {})
    else:
        record["speech_intervals"].popitem()
        pairs.save(folder / "device.json", record)
    with pytest.raises(ValueError):
        long_review.build(folder.parent, {})
    assert not (folder.parent / "index.html").exists()


def test_preview_uses_the_requested_sources_and_checks_the_frame_budget():
    assets, _ = scene()
    a, b = assets
    for asset in assets.values():
        asset.update(kind="video", duration_us=90_000_000, metadata={"has_audio": True})
    sample = {"at": 25, "excerpt": [22, 30], "ranges": [[2, 19, 24.5], [1, 0, 2.5]]}
    plan = long_samples.alternative(sample, assets)
    assert [str(c.asset_id) for c in plan.clips] == [b, a]
    with pytest.raises(ValueError, match="duration"):
        long_samples.alternative(dict(sample, excerpt=[22, 29.95]), assets)
    with pytest.raises(ValueError, match="window"):
        long_samples.alternative(dict(sample, at=30), assets)
    with pytest.raises(ValueError):
        long_samples.alternative(dict(sample, ranges=[[2, 85, 93]]), assets)


def test_comparison_receipt_and_sample_files_are_verified(trial):
    folder, record = trial
    row = {"output_sha256": record["sha256"], "video_s": 65}
    annotation = {"at": 25, "kind": "change", "text": "Restore a word."}
    pairs.save(folder / "notes.json", dict(row, items=[annotation]))
    pairs.save(folder / "samples.json", dict(row, examples=[]))
    stage = folder / "previews"
    stage.mkdir()
    example = {"at": 25, "frames": 240}
    for side in ("before", "after"):
        clip = stage / f"01-{side}.mp4"
        clip.write_bytes(side.encode())
        example[side] = quality.digest(clip)
    pairs.save(
        stage / "pairs.json",
        dict(row, recipe_sha256=quality.digest(folder / "samples.json"), pairs=[example]),
    )
    assert long_review.notes(folder, row)[0]["preview"] == dict(example, number=1)
    (stage / "01-after.mp4").write_bytes(b"changed")
    with pytest.raises(ValueError, match="file has changed"):
        long_review.notes(folder, row)


def test_linked_edit_checks_its_own_hash_and_reference_without_changing_checkpoint(trial):
    folder, record = trial
    root = folder.parent
    assert long_review.build(root, {}, record=True)
    original = (root / "long-checkpoint.json").read_bytes()
    stage = root / "edited"
    stage.mkdir()
    movie = stage / "revised.mp4"
    movie.write_bytes(b"edited")
    pairs.save(
        movie.with_suffix(".json"),
        {"reference_sha256": record["sha256"], "sha256": quality.digest(movie)},
    )
    pairs.save(stage / "versions.json", {"trip": movie.name})
    assert long_review.build(root, {})
    assert "edited/revised.mp4" in (root / "index.html").read_text(encoding="utf-8")
    assert original == (root / "long-checkpoint.json").read_bytes()
    movie.write_bytes(b"other")
    with pytest.raises(ValueError, match="Manual edit"):
        long_review.build(root, {})
    pairs.save(stage / "versions.json", {"trip": "../trip/device.mp4"})
    with pytest.raises(ValueError, match="filename"):
        long_review.build(root, {})
