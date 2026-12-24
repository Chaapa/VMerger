"""Measure complete, single-version on-device films and build a private offline review page."""

import argparse
import json
import math
import re
import statistics
from pathlib import Path

from vmerger import contracts

from . import paired_metrics, pairs, quality


def timeline(story, assets):
    """Use film time for navigation and record the actual picture source under each audio clip."""
    clips, shots, chapters = [], [], []
    offset = 0.0
    for i, clip in enumerate(story.clips, 1):
        source = assets[str(clip.asset_id)]["ordinal"]
        length = clip.end - clip.start
        clips.append(
            dict(
                at=round(offset, 3),
                end=round(offset + length, 3),
                source=source,
                start=clip.start,
                focus=clip.focus,
                role=clip.role,
            )
        )
        if clip.chapter or i == 1:
            chapters.append(dict(at=round(offset, 3), title=clip.chapter or "Начало"))

        def shot(a, b, owner, start, kind):
            if b - a > 1e-6:
                shots.append(
                    dict(
                        at=round(offset + a, 3),
                        end=round(offset + b, 3),
                        clip=i,
                        source=owner,
                        start=round(start, 3),
                        kind=kind,
                    )
                )

        cursor = 0.0
        for insert in clip.cutaways:
            shot(cursor, insert.offset, source, clip.start + cursor, "main")
            cursor = insert.offset + insert.seconds
            owner = assets[str(insert.asset_id or clip.asset_id)]["ordinal"]
            kind = insert.bridge or ("memory" if insert.memory else "insert")
            shot(insert.offset, cursor, owner, insert.start, kind)
        shot(cursor, length, source, clip.start + cursor, "main")
        offset += length
    return {"clips": clips, "shots": shots, "chapters": chapters}


def pacing(schedule):
    shots = schedule["shots"]
    lengths = [round(s["end"] - s["at"], 3) for s in shots]
    minutes = []
    for t in range(0, math.ceil(shots[-1]["end"]), 60):
        visible = [s for s in shots if s["at"] < t + 60 and s["end"] > t]
        minutes.append(
            dict(
                at=t,
                sources=len({s["source"] for s in visible}),
                cuts=sum(s["at"] > 0 and s["at"] >= t for s in visible),
                inserts=sum(s["kind"] != "main" and s["at"] >= t for s in visible),
            )
        )
    return {
        "chapters": len(schedule["chapters"]),
        "picture_sources": len({s["source"] for s in shots}),
        "median_view_s": round(statistics.median(lengths), 2),
        "long_views": sum(x > 12 for x in lengths),
        "short_views": sum(x < 0.75 for x in lengths),
        "by_minute": minutes,
    }


def speech_edges(story, timings, already):
    """Extra listening prompts. A boundary between transcript segments need not be a pause."""
    opening = story.clips[0]
    head = any(a + 0.1 < opening.start < b - 0.1 for a, b in timings[str(opening.asset_id)])
    tails, gaps = [], []
    elapsed = 0.0
    for left, right in zip(story.clips, story.clips[1:]):
        elapsed += left.end - left.start
        at = round(round(elapsed * 30) / 30, 3)
        delta = right.start - left.end
        same = left.asset_id == right.asset_id
        if same and abs(delta) <= 0.001:
            continue
        spans = sorted(timings[str(left.asset_id)])
        if same and 0.1 <= delta <= 1.5 and any(a < left.end and right.start < b for a, b in spans):
            gaps.append({"at": at, "duration": round(delta, 3)})
        if at not in already and any(
            abs(b - left.end) <= 0.200001 and abs(c - left.end) <= 0.200001 and -0.000001 <= c - b <= 0.100001
            for (_, b), (c, _) in zip(spans, spans[1:])
        ):
            tails.append(at)
    return {
        "opening_in_speech": head,
        "additional_tails": len(tails),
        "additional_tail_s": tails,
        "speech_gaps": gaps,
    }


def audit(folder, *, allow_sample=False):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", folder.name):
        raise ValueError("Use simple directory names and set display labels via --label")
    trial = json.loads((folder / "trial.json").read_bytes())
    record = json.loads((folder / "device.json").read_bytes())
    movie = folder / "device.mp4"
    assets = trial["assets"]
    if (
        (trial["available"] < len(assets) if allow_sample else trial["available"] != len(assets))
        or set(record["speech_intervals"]) != set(assets)
        or record["arm"] != "device"
        or record["trial"] != contracts.canonical_hash(trial)
        or record["sha256"] != quality.digest(movie)
    ):
        raise ValueError("Expected a complete collection and a matching device export")
    story = contracts.StoryPlan.model_validate(record["plan"])
    opts = story.montage
    if (
        not opts
        or not (opts.mastered and opts.full_review and opts.review and record["review"])
        or (opts.style, opts.story_mode, opts.cut_style, opts.title_style)
        != ("friends", "story", "auto", "off")
        or opts.full_hd
        or opts.tracks != []
        or (opts.target_seconds, opts.model) != (trial["seconds"], trial["model"])
    ):
        raise ValueError("Unexpected montage settings or missing review")
    row = quality.measurements(movie, trial, record, record["speech_intervals"], folder.name, "device")
    schedule = timeline(story, assets)
    if row["views"] != len(schedule["shots"]):
        raise ValueError("Inconsistent shot map")
    row.update(pacing(schedule))
    row.update(speech_edges(story, record["speech_intervals"], row["listen_s"]))
    row.update({k: record[k] for k in ("planning_s", "render_s", "elapsed_s", "peak_rss_mib")})
    row["wall_per_output_s"] = round(row["elapsed_s"] / row["video_s"], 2)
    row["trial_sha256"] = record["trial"]
    row["record_sha256"] = quality.digest(folder / "device.json")
    row["repairs"] = record["review"]["repairs"]
    return row, schedule


def notes(folder, row):
    """Editorial observations stay separate from machine findings and the viewer's decisions."""
    path = folder / "notes.json"
    if not path.exists():
        return []
    data = json.loads(path.read_bytes())
    if data["output_sha256"] != row["output_sha256"]:
        raise ValueError("Notes belong to another film")
    for item in data["items"]:
        item.pop("preview", None)
        if (
            item["kind"] not in ("change", "option", "keep")
            or not isinstance(item["text"], str)
            or not item["text"].strip()
            or not 0 <= item["at"] < row["video_s"]
        ):
            raise ValueError("Invalid annotation")
    result = sorted(data["items"], key=lambda item: item["at"])
    previews = folder / "previews"
    if previews.exists():
        manifest = json.loads((previews / "pairs.json").read_bytes())
        if manifest["output_sha256"] != row["output_sha256"] or manifest["recipe_sha256"] != quality.digest(
            folder / "samples.json"
        ):
            raise ValueError("Previews do not match the movie or edit recipe")
        for i, example in enumerate(manifest["pairs"], 1):
            targets = [n for n in result if n["at"] == example["at"]]
            if len(targets) != 1:
                raise ValueError("Every preview needs one matching observation")
            for side in ("before", "after"):
                if quality.digest(previews / f"{i:02}-{side}.mp4") != example[side]:
                    raise ValueError("The preview file has changed")
            targets[0]["preview"] = {"number": i, **example}
    return result


def observations(row, items):
    """Approximate overlap between review suggestions and timecodes, not viewer scores."""
    basic = set(row["listen_s"])
    expanded = basic.union(row["additional_tail_s"], (g["at"] for g in row["speech_gaps"]))
    if row["opening_in_speech"]:
        expanded.add(0)
    edits = [item["at"] for item in items if item["kind"] == "change"]

    def matches(times):
        return sum(any(abs(at - t) <= 0.25 for t in times) for at in edits) if items else None

    return {
        "dataset": row["dataset"],
        "output_sha256": row["output_sha256"],
        "changes": len(edits) if items else None,
        "changes_per_min": round(60 * len(edits) / row["video_s"], 3) if items else None,
        "options": sum(n["kind"] == "option" for n in items) if items else None,
        "keep": sum(n["kind"] == "keep" for n in items) if items else None,
        "comparisons": sum("preview" in n for n in items),
        "basic_prompts": len(basic),
        "expanded_prompts": len(expanded),
        "changes_near_basic": matches(basic),
        "changes_near_expanded": matches(expanded),
    }


def write_page(root, films):
    collection = root / "edited" / "versions.json"
    if collection.exists():
        versions = json.loads(collection.read_bytes())
        for film in films:
            row = film["stats"]
            selected = versions.get(row["dataset"])
            if selected is None:
                continue
            if not re.fullmatch(r"[a-zA-Z0-9_-]+\.mp4", selected):
                raise ValueError("Invalid manual edit filename")
            path = collection.parent / selected
            receipt = json.loads(path.with_suffix(".json").read_bytes())
            if receipt["reference_sha256"] != row["output_sha256"] or receipt["sha256"] != quality.digest(
                path
            ):
                raise ValueError("Manual edit does not match the reviewed movie")
            film["edit"] = "edited/" + selected
    data = json.dumps(films, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    page = template.replace("__LONG_FILMS__", data)
    (root / "index.html").write_text(page, encoding="utf-8")


def build(root, labels, *, record=False):
    folders = sorted(p.parent for p in root.glob("*/trial.json"))
    if not folders or any((p / "local.json").exists() for p in folders) or (root / "reference.json").exists():
        raise ValueError("Use a dedicated directory of single-version full films")
    if set(labels) - {p.name for p in folders}:
        raise ValueError("Unknown film label")
    checkpoint = root / "long-checkpoint.json"
    if record and checkpoint.exists():
        raise FileExistsError("The original measurements are already saved")
    films, rows = [], []
    for folder in folders:
        print("Checking", folder.name, flush=True)
        row, schedule = audit(folder)
        rows.append(row)
        films.append(
            dict(
                title=labels.get(folder.name, folder.name),
                file=f"{folder.name}/device.mp4",
                stats=row,
                notes=notes(folder, row),
                **schedule,
            )
        )
    if checkpoint.exists():
        frozen = json.loads(checkpoint.read_bytes())
        if rows != frozen:
            raise ValueError("Files or measurements changed since the checkpoint. Use a new directory")
    passed = all(row["integrity_ok"] and row["target_ok"] for row in rows)
    paired_metrics.write_metrics(root, rows)
    pairs.save(root / "observations.json", [observations(f["stats"], f["notes"]) for f in films])
    write_page(root, films)
    if record and passed:
        with checkpoint.open("x", encoding="utf-8") as stream:
            json.dump(rows, stream, ensure_ascii=False, allow_nan=False, indent=2)
    return passed


def main():
    pairs.local_tools()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--label", action="append", default=[], help="folder=display name")
    parser.add_argument(
        "--record", action="store_true", help="Save a one-time checkpoint after technical checks"
    )
    args = parser.parse_args()
    passed = build(args.root.resolve(), dict(item.split("=", 1) for item in args.label), record=args.record)
    print(args.root / "index.html")
    if not passed:
        raise SystemExit("Check integrity_ok and target_ok in metrics.csv")


if __name__ == "__main__":
    main()
