import json

import pytest

from experiments import ratings, release, review


def metrics():
    return [
        dict(
            dataset="trip",
            arm=arm,
            joins=40,
            video_s=600,
            output_sha256=arm * 20,
            integrity_ok=True,
            decode_ok=True,
            target_ok=True,
        )
        for arm in ("v52", "v53")
    ]


def ballot(edits=10, speech=2, dark_s=2.9):
    return {
        "viewer": "one",
        "results": [
            {
                "id": "trip",
                "order": ["v53", "v52"],
                "exports": [row["output_sha256"][:16] for row in reversed(metrics())],
                "blind": {key: "v53" for key in ratings.QUESTIONS},
                "observations": {"v53": dict(edits=edits, speech=speech, dark_s=dark_s)},
            }
        ],
    }


def test_feedback_is_pending_until_observed():
    rows = metrics()
    assert review.methods(rows) == ("v52", "v53")
    with pytest.raises(ValueError):
        review.methods([rows[1], dict(rows[0], arm="v51")])
    empty = ratings.release_results(rows, [])[0]
    assert empty["viewer_status"] == "pending" and empty["export_ok"] and empty["votes"] == 0
    assert ratings.release_results(rows, [ballot(speech=None)])[0]["viewer_status"] == "pending"
    assert ratings.release_results(rows, [ballot()])[0]["viewer_status"] == "pass"
    for votes in (ballot(edits=11), ballot(speech=3), ballot(dark_s=3)):
        assert ratings.release_results(rows, [votes])[0]["viewer_status"] == "fail"


def test_acceptance_precedes_display_rounding():
    almost = ratings.release_results(metrics(), [ballot(dark_s=2.99)])[0]
    assert almost["checks"]["unintended_dark_pct"]
    assert almost["unintended_dark_pct"] < 0.5
    boundary = ratings.release_results(metrics(), [ballot(dark_s=3)])[0]
    assert not boundary["checks"]["unintended_dark_pct"]
    rows = [dict(row, video_s=599.99) for row in metrics()]
    assert not ratings.release_results(rows, [ballot()])[0]["checks"]["edits_per_min"]


def test_identical_inputs_and_order_required(tmp_path):
    a = tmp_path / "a" / "trip"
    b = tmp_path / "b" / "trip"
    for folder in (a, b):
        folder.mkdir(parents=True)
        (folder / "trial.json").write_text(json.dumps({"assets": {"A": 1, "B": 2}}))
        (folder / "device.json").write_text(
            json.dumps({"plan": {"montage": {"style": "friends"}}, "speech_intervals": {}})
        )
    assert release.matched(a, b)
    (b / "device.json").write_text(
        json.dumps({"plan": {"montage": {"style": "vlog"}}, "speech_intervals": {}})
    )
    with pytest.raises(ValueError, match="settings"):
        release.matched(a, b)
    (b / "trial.json").write_text(json.dumps({"assets": {"B": 2, "A": 1}}))
    with pytest.raises(ValueError, match="order"):
        release.matched(a, b)
