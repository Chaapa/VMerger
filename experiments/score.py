"""Score complete held-out model runs without invoking a provider."""

import argparse
import json
import math
from pathlib import Path
from statistics import median


def summarize(rows, cases):
    results = {}
    for arm in ("direct", "roles", "correction"):
        trials = [r for r in rows if r["arm"] == arm and r["task"] in cases]
        if sorted(r["task"] for r in trials) != sorted(cases):
            raise ValueError(f"{arm} requires one trial per held-out task, including failures")
        for r in trials:
            if (
                not r["model"]
                or r["prompt"] != cases[r["task"]]["prompt"]
                or r["attempts"] < 1
                or not isinstance(r["success"], bool)
                or not r["success"]
                and not r["reason"]
            ):
                raise ValueError(f"Missing evidence for task {r['task']}")
        successes = sum(r["success"] for r in trials)
        revisions = [r for r in trials if cases[r["task"]]["kind"] == "revision"]
        costs = [r["cost_usd"] for r in trials]
        results[arm] = {
            "task_count": len(trials),
            "success_rate": successes / len(trials),
            "revision_count": len(revisions),
            "revision_success_rate": sum(r["success"] and r["preserved"] is True for r in revisions)
            / len(revisions),
            "cost_per_success_usd": sum(costs) / successes if successes and None not in costs else None,
            "models": sorted({r["model"] for r in trials}),
        }
        for field in ("analysis_s", "planning_s", "render_s"):
            values = sorted(r[field] for r in trials if r[field] is not None)
            results[arm][field] = {
                "values": values,
                "median": median(values) if values else None,
                "p95": values[math.ceil(0.95 * len(values)) - 1] if values else None,
            }
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("observations", type=Path)
    path = parser.parse_args().observations
    cases = {
        r["id"]: r
        for r in json.loads(Path(__file__).with_name("briefs.json").read_text(encoding="utf-8"))
        if r["split"] == "held_out"
    }
    trials = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(json.dumps(summarize(trials, cases), indent=2))
