import os
from uuid import uuid4

import pytest

from experiments.paired_metrics import cut_metrics, long_runs, overlaps, recording_overlap
from experiments.pairs import local_tools, sample_indices
from experiments.ratings import QUESTIONS, tally
from vmerger import contracts, montage
from vmerger.config import settings


def test_standalone_cli_finds_defaults_from_an_empty_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(os, "environ", os.environ.copy())
    for key in (
        "VMERGER_ENV_FILE",
        "DATABASE_URL",
        "S3_ENDPOINT",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
        "APP_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)
    # Read a fresh config without replacing the integration runner's cached settings.
    local_tools()
    isolated = settings.__wrapped__()
    assert isolated.app_token == ""
    assert isolated.s3_endpoint.startswith("http://127.0.0.1:")


def test_uniform_whole_file_sampling():
    assert sample_indices(32, 10) == [0, 3, 7, 10, 14, 17, 21, 24, 28, 31]
    assert sample_indices(46, 10) == list(range(0, 46, 5))
    for n in range(1, 150):
        indexes = sample_indices(n, 10)
        assert indexes == sorted(set(indexes)) and len(indexes) == min(n, 10)
        assert indexes[0] == 0 and indexes[-1] == n - 1
    assert sample_indices(128, 0) == list(range(128))
    assert sample_indices(11, 1) == [5]
    with pytest.raises(ValueError):
        sample_indices(0, 10)


def test_union_counts_only_duplicate_intervals_of_the_same_source():
    assert overlaps({"a": [(1, 5), (0, 3), (2, 4), (5, 6)], "b": [(0, 6)]}) == 4
    assert overlaps({"a": [(1, 2), (2, 3)], "b": [(1, 3)]}) == 0


def test_sustained_signal_detection_respects_boundaries_and_tail():
    assert long_runs([True] * 4 + [False] + [True] * 5, 5) == [{"at": 1, "duration": 1}]
    assert long_runs([True] * 10 + [False], 10) == [{"at": 0, "duration": 1}]
    assert long_runs([], 5) == []


def test_darkness_classified_only_while_recording_graphic_is_enabled():
    a, b = uuid4(), uuid4()
    assets = {str(a): {"has_audio": True}, str(b): {"has_audio": False}}
    story = contracts.StoryPlan(
        title="REC",
        summary="",
        clips=[
            contracts.Clip(asset_id=a, start=0, end=2.067),
            contracts.Clip(asset_id=a, start=3, end=5, focus="recording"),
            contracts.Clip(asset_id=b, start=0, end=3, focus="recording"),
        ],
    )
    dark = [{"at": 1.0, "duration": 1.4}, {"at": 3.2, "duration": 3.0}]
    assert recording_overlap(story, assets, dark) == 1.2
    assert [s["recording_s"] for s in dark] == [0.4, 0.8]
    story.clips[1].cutaways.append(contracts.Cutaway(asset_id=b, start=0, offset=0, seconds=1))
    assert recording_overlap(story, assets, dark) == 0


def test_shared_speech_intervals_flag_once_and_ignore_continuity():
    a, b = uuid4(), uuid4()
    story = contracts.StoryPlan(
        title="Test",
        summary="",
        clips=[
            contracts.Clip(asset_id=a, start=0, end=3),
            contracts.Clip(asset_id=a, start=3, end=6),
            contracts.Clip(asset_id=b, start=1, end=3),
        ],
    )
    metrics = cut_metrics(story, {str(a): [(2, 4), (5, 7)], str(b): [(0, 1.5)]}, 4)
    assert metrics["speech_risk"] == 1 and metrics["listen_s"] == [6]
    assert metrics["speech_risk_pct"] == metrics["coverage_pct"] == 50
    assert metrics["largest_source_pct"] == 75
    assert metrics["speech_s"] == 3.5
    assert cut_metrics(story, {str(a): [], str(b): []}, 4)["speech_risk"] is None


def test_final_source_count_covers_inserts_and_replaced_footage():
    a, b, donor = uuid4(), uuid4(), uuid4()
    clip = contracts.Clip(asset_id=a, start=1, end=6, focus="dialogue")
    story = contracts.StoryPlan(
        title="Test",
        summary="",
        clips=[clip, contracts.Clip(asset_id=b, start=0, end=1)],
    )
    story.clips[1].asset_id = a
    assert "1 source · 2 cuts" in montage.timeline_summary(story.clips, "friends")
    clip.cutaways.append(contracts.Cutaway(asset_id=donor, start=0, offset=0, seconds=2))
    assert "2 sources · 2 cuts" in montage.timeline_summary(story.clips, "friends")
    row = cut_metrics(story, {}, 3)
    assert row["sources"] == 2 and row["inserts"] == 1 and row["largest_source_pct"] == 66.7
    assert row["reuse_s"] == 0


def test_pre_reveal_ratings_cannot_count_a_second_copy_or_a_different_movie():
    metrics = [
        {"dataset": "sample", "arm": arm, "output_sha256": digest * 64}
        for arm, digest in (("local", "a"), ("device", "b"))
    ]
    result = {
        "id": "sample",
        "order": ["device", "local"],
        "exports": ["b" * 16, "a" * 16],
        "blind": dict(zip(QUESTIONS, ("tie", None, "skip", "device"), strict=True)),
        "final": dict.fromkeys(QUESTIONS, "local"),
        "notes": "private",
    }
    ballot = {"viewer": "session", "results": [result]}
    rows = tally(metrics, [ballot])
    assert rows[-1]["device"] == 1 and rows[-1]["local"] == 0
    assert rows[0]["tie"] == 1 and rows[1]["votes"] == rows[2]["votes"] == 0
    assert "private" not in repr(rows)
    with pytest.raises(ValueError, match="More than one"):
        tally(metrics, [ballot, ballot])
    result["exports"].reverse()
    with pytest.raises(ValueError, match="different films"):
        tally(metrics, [ballot])
