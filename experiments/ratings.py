"""Summarize pre-reveal votes for these exact pairs. Keep notes private."""

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path

from .review import methods

QUESTIONS = ("Сюжет", "Речь", "Ритм", "В целом")


def tally(metrics, ballots):
    arms = methods(metrics)
    answers = (*arms, "tie", "skip")
    pairs = {}
    for row in metrics:
        pairs.setdefault(row["dataset"], {})[row["arm"]] = row["output_sha256"][:16]
    votes = {(p, q): Counter() for p in pairs for q in QUESTIONS}
    seen = set()
    for ballot in ballots:
        viewer = ballot["viewer"]
        if not isinstance(viewer, str) or not viewer:
            raise ValueError("Missing viewing session")
        for result in ballot["results"]:
            name, order = result["id"], result["order"]
            if name not in pairs or sorted(order) != sorted(arms):
                raise ValueError("Unexpected pair")
            if result["exports"] != [pairs[name][arm] for arm in order]:
                raise ValueError("These votes refer to different films")
            if (viewer, name) in seen:
                raise ValueError("More than one ballot for the same viewing session and pair")
            seen.add((viewer, name))
            for question in QUESTIONS:
                vote = result["blind"][question]
                if vote is None:
                    continue
                if vote not in answers:
                    raise ValueError("Invalid answer")
                votes[name, question][vote] += 1
    return [
        {
            "dataset": name,
            "question": q,
            "votes": count.total() - count["skip"],
            **{arm: count[arm] for arm in answers},
        }
        for (name, q), count in votes.items()
    ]


def viewer_metrics(metrics, ballots):
    """Missing means unrated. Keep sessions separate and never export private notes."""
    prefs = {row["dataset"]: row for row in tally(metrics, ballots) if row["question"] == "В целом"}
    rows = []
    for row in metrics:
        name, arm = row["dataset"], row["arm"]
        votes = prefs[name]
        observations = [
            result.get("observations", {}).get(arm, {})
            for ballot in ballots
            for result in ballot["results"]
            if result["id"] == name
        ]
        result = {
            "dataset": name,
            "arm": arm,
            "votes": votes["votes"],
            "preferred_pct": 100 * votes[arm] / votes["votes"] if votes["votes"] else None,
        }
        duration = row["video_s"]
        for field, column, denominator, scale in (
            ("edits", "edits_per_min", duration, 60),
            ("speech", "confirmed_speech_pct", row["joins"], 100),
            ("dark_s", "unintended_dark_pct", duration, 100),
        ):
            values = [o[field] for o in observations if o.get(field) is not None]
            for value in values:
                if (
                    type(value) not in (int, float)
                    or not math.isfinite(value)
                    or value < 0
                    or (field != "dark_s" and type(value) is not int)
                    or (field != "edits" and value > denominator)
                ):
                    raise ValueError("Invalid viewer measurement")
            result[field + "_viewers"] = len(values)
            # Compare unrounded measurements. For a 600 s edit, 2.99 s passes but 3 s fails.
            result[column] = (
                scale * math.fsum(values) / (len(values) * denominator)
                if values and denominator > 0
                else None
            )
        rows.append(result)
    return rows


def release_results(metrics, ballots):
    """Keep automatic integrity and viewer acceptance separate. Blank votes never imply approval."""
    technical = {
        row["dataset"]: row["integrity_ok"] and row["decode_ok"] and row["target_ok"]
        for row in metrics
        if row["arm"] == "v53"
    }
    results = []
    for row in viewer_metrics(metrics, ballots):
        if row["arm"] != "v53":
            continue
        checks = {}
        for field, test in (
            ("preferred_pct", lambda value: value >= 70),
            ("edits_per_min", lambda value: value <= 1),
            ("confirmed_speech_pct", lambda value: value <= 5),
            ("unintended_dark_pct", lambda value: value < 0.5),
        ):
            checks[field] = None if row[field] is None else test(row[field])
        status = "pending" if None in checks.values() else "pass" if all(checks.values()) else "fail"
        results.append(
            {**row, "export_ok": technical[row["dataset"]], "viewer_status": status, "checks": checks}
        )
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("ballots", type=Path, nargs="+")
    args = parser.parse_args()
    metrics = json.loads((args.root / "metrics.json").read_bytes())
    ballots = [json.loads(p.read_bytes()) for p in args.ballots]
    if "v53" in methods(metrics):
        (args.root / "acceptance.json").write_text(
            json.dumps(release_results(metrics, ballots), indent=2, allow_nan=False), encoding="utf-8"
        )
    for filename, rows in (
        ("ratings.csv", tally(metrics, ballots)),
        ("viewers.csv", viewer_metrics(metrics, ballots)),
    ):
        with (args.root / filename).open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
