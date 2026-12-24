"""Freeze a paired run and compare a new picture edit against the same sound and timeline."""

import argparse
import hashlib
import json
import shutil
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from vmerger import contracts, film, media, montage, offline_ai, offline_runtime, studio
from vmerger.config import settings

from . import paired_metrics, pairs, review

VERSIONS = ("v51", "v52")
FILES = ("trial.json", "device.json", "device.mp4", "local.json", "local.mp4")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def freeze(baseline, root):
    """Write once. Never change the reference while iterating on a candidate."""
    if root.resolve().is_relative_to(baseline.resolve()) or baseline.resolve().is_relative_to(root.resolve()):
        raise ValueError("Choose a separate quality directory")
    rows = json.loads((baseline / "metrics.json").read_bytes())
    folders = sorted(p.parent for p in baseline.glob("*/trial.json"))
    if not folders or len(rows) != len(folders) * 2:
        raise ValueError("Expected complete paired trials and previous measurements")
    manifest = {}
    for folder in folders:
        sums = {filename: digest(folder / filename) for filename in FILES}
        original = json.loads((folder / "trial.json").read_bytes())
        for arm in pairs.ARMS:
            data = json.loads((folder / f"{arm}.json").read_bytes())
            (row,) = [r for r in rows if r["dataset"] == folder.name and r["arm"] == arm]
            if (
                data["trial"] != contracts.canonical_hash(original)
                or data["arm"] != arm
                or data["sha256"] != sums[f"{arm}.mp4"]
                or data["sha256"] != row["output_sha256"]
            ):
                raise ValueError("Invalid reference export")
        manifest[folder.name] = sums
    root.mkdir(exist_ok=True, parents=True)
    spec = {
        "version": 1,
        "reference": "5.1",
        "metrics_sha256": digest(baseline / "metrics.json"),
        "collections": manifest,
        "checks": [
            "technical",
            "camera_schedule",
            "decoded_audio",
            "no_reuse",
            "no_new_alerts",
            "darkness",
            "dominance",
            "speech",
            "no_lost_sources",
        ],
        "targets": {
            "unintended_dark_pct": 1,
            "human_speech_error_pct": 5,
            "manual_changes_per_min": 1,
            "preference_pct": 70,
            "reuse_speedup": 3,
        },
    }
    with (root / "reference.json").open("x", encoding="utf-8") as f:
        json.dump(spec, f, indent=2)
    return spec


def locked(baseline, root, name):
    ref = json.loads((root / "reference.json").read_bytes())
    folder = baseline / name
    if (
        ref["version"] != 1
        or ref["metrics_sha256"] != digest(baseline / "metrics.json")
        or ref["collections"][name] != {f: digest(folder / f) for f in FILES}
    ):
        raise ValueError("The reference has changed")
    return json.loads((folder / "trial.json").read_bytes()), json.loads((folder / "device.json").read_bytes())


def prepare(baseline, root, name, source, scratch):
    """Regenerate the same image grids. Reuse word-free speech intervals, never a new transcript."""
    trial, record = locked(baseline, root, name)
    available, assets, paths = pairs.inventory(source.resolve(strict=True), len(trial["assets"]))
    if available != trial["available"] or list(assets.items()) != list(trial["assets"].items()):
        raise ValueError("The input sample differs from the frozen trial")
    grids = []
    for i, (key, asset) in enumerate(assets.items()):
        print(name, "Picture analysis", i + 1, "of", len(assets), flush=True)
        grids.extend(
            offline_ai._prepare(
                settings().local_models_dir.resolve(),
                scratch,
                i,
                key,
                dict(asset, metadata={"has_audio": False}),
                lambda k, dest: shutil.copyfile(paths[k], dest),
                finishing=True,
            )
        )
    sources = studio.sources(grids)
    for key, src in sources.items():
        src.lines = [offline_ai.Line(a, b, "") for a, b in record["speech_intervals"][key]]
    return trial, record, paths, sources


def schedule(plan):
    """No changes except adding picture-only overlays and refreshing the summary."""
    return plan.model_dump(mode="json", exclude={"summary": True, "clips": {"__all__": {"cutaways"}}})


def retained(old, new):
    return schedule(old) == schedule(new) and all(
        all(view in current.cutaways for view in previous.cutaways)
        for previous, current in zip(old.clips, new.clips, strict=True)
    )


def generate(baseline, root, name, trial, record, paths, sources, scratch):
    """Render a fresh candidate without re-selecting any spoken scene."""
    from vmerger import cutaways, outtakes

    dest = root / name
    if dest.exists():
        raise FileExistsError("Use a fresh comparison directory")
    if (trial, record) != locked(baseline, root, name):
        raise ValueError("The reference changed while preparing inputs")
    previous = contracts.StoryPlan.model_validate(record["plan"])
    story = previous.model_copy(deep=True)
    opts = story.montage
    if not opts or not opts.mastered or not opts.full_review or opts.cut_style == "off":
        raise ValueError("Requires a reviewed, directed montage")
    folder = settings().local_models_dir.resolve()
    start = time.monotonic()
    report = {}

    def progress(label, *_):
        print(name, round(time.monotonic() - start, 1), label, flush=True)

    cfg = settings()
    original = cfg.edit_mode
    try:
        cfg.edit_mode = "on_device"
        with offline_runtime.local_server(
            folder, scratch, large=opts.model == "4b", xl=opts.model == "8b"
        ) as ask:
            cutaways.improve(ask, story, sources, report, outtakes.occupied(story), scratch, progress)
        if not retained(previous, story):
            raise ValueError("Changed the original timeline")
        contracts.validate_plan(story, trial["assets"], cfg.max_output_seconds)
        story.summary = montage.timeline_summary(story.clips, opts.style)
        progress(str(report))
        with TemporaryDirectory(dir=scratch) as work:
            output, _ = film.render_film(story, paths, trial["assets"], Path(work), progress)
            receipt = Path(work) / "picture-review.json"
            if not receipt.exists():
                raise ValueError("No final review was produced")
            row = {
                "trial": record["trial"],
                "reference": digest(root / "reference.json"),
                "arm": "v52",
                "sha256": digest(output),
                "plan": story.model_dump(mode="json"),
                "review": json.loads(receipt.read_bytes()),
                "picture_pass": report,
            }
            stage = Path(work) / "versions"
            stage.mkdir()
            shutil.copyfile(baseline / name / "device.mp4", stage / "v51.mp4")
            pairs.save(stage / "v51.json", {"arm": "v51", "sha256": record["sha256"]})
            shutil.copyfile(output, stage / "v52.mp4")
            pairs.save(stage / "v52.json", row)
            if dest.resolve().parent != root.resolve() or dest.exists():
                raise ValueError("Unexpected destination")
            stage.rename(dest)
            progress("Saved both versions")
    finally:
        cfg.edit_mode = original


def audio_digest(path):
    value = (
        media.run(
            media.command()
            + [
                "-xerror",
                "-protocol_whitelist",
                "file,pipe",
                "-i",
                str(path),
                "-map",
                "0:a:0",
                "-c:a",
                "pcm_s16le",
                "-f",
                "hash",
                "-hash",
                "sha256",
                "pipe:1",
            ],
            timeout=1800,
        )
        .decode("ascii")
        .strip()
    )
    if not value.startswith("SHA256=") or len(value) != 71:
        raise ValueError("Audio fingerprint unavailable")
    return value[7:]


def visits(story):
    """Actual visible shots, including a return to the speaker after each insert."""
    result = []
    offset = 0.0
    for c in story.clips:
        cursor = 0
        length = c.end - c.start
        for v in c.cutaways:
            if v.offset > cursor + 1e-6:
                result.append((offset + cursor, offset + v.offset))
            cursor = v.offset + v.seconds
            result.append((offset + v.offset, offset + cursor))
        if length > cursor + 1e-6:
            result.append((offset + cursor, offset + length))
        offset += length
    return result


def compare_views(gray, shots):
    """Three samples per visible shot. Similar compositions are prompts for review."""
    from vmerger import direction

    frames = direction.measure(gray)
    if not frames or not shots or len(gray) % 2304 or abs(len(frames) - shots[-1][1] * 5) > 1:
        raise ValueError("Incomplete picture samples")
    previous = None
    marks = []
    for a, b in shots:
        current = [frames[min(len(frames) - 1, int(5 * (a + f * (b - a))))] for f in (0.25, 0.5, 0.75)]
        if previous:
            similar = sum(
                (x.signature ^ y.signature).bit_count() <= 7 and abs(x.light - y.light) <= 16
                for x, y in zip(current, previous, strict=True)
            )
            if similar >= 2:
                marks.append(round(a, 2))
        previous = current
    return {
        "views": len(shots),
        "longest_view_s": round(max(b - a for a, b in shots), 2),
        "similar_joins": len(marks),
        "similar_at": marks,
    }


def measurements(path, trial, record, timings, name, version):
    story = contracts.StoryPlan.model_validate(record["plan"])
    assets = trial["assets"]
    planned = contracts.validate_plan(story, assets, 3600)
    shots = visits(story)
    video = paired_metrics.inspect_movie(
        path, planned, trial["seconds"], pictures=lambda gray: compare_views(gray, shots)
    )
    video["dark_recording_s"] = paired_metrics.recording_overlap(story, assets, video["dark"])
    cuts = paired_metrics.cut_metrics(story, timings, len(assets))
    receipt = record["review"]
    return {
        "dataset": name,
        "arm": version,
        "output_sha256": record["sha256"],
        "audio_sha256": audio_digest(path),
        "model": story.montage.model,
        "assets": len(assets),
        "available": trial["available"],
        "input_s": round(sum(a["duration_us"] for a in assets.values()) / 1e6, 3),
        "target_s": trial["seconds"],
        "integrity_ok": video["profile_ok"] and video["duration_ok"] and cuts["reuse_s"] <= 0.001,
        "target_ok": video["target_error_s"] <= 1,
        **video,
        **cuts,
        "privacy_flags": receipt["warnings"],
        "reviewed_frames": receipt["frames"],
        "audio_checks": receipt.get("listen", []),
        "picture_checks": receipt.get("check", []),
    }


def checks(before, after, *, timeline_ok):
    """Report each constraint separately. An empty alert list is not a privacy guarantee."""

    def subset(key):
        return all(item in before[key] for item in after[key])

    return {
        "technical": all(r["integrity_ok"] and r["target_ok"] for r in (before, after))
        and before["video_s"] == after["video_s"],
        "camera_schedule": timeline_ok,
        "decoded_audio": before["audio_sha256"] == after["audio_sha256"],
        "no_reuse": after["reuse_s"] <= 0.001,
        "no_new_alerts": all(subset(k) for k in ("privacy_flags", "audio_checks", "picture_checks"))
        and after["reviewed_frames"] >= before["reviewed_frames"] > 0,
        "darkness": after["dark_s"] <= before["dark_s"]
        and after["dark_s"] - after["dark_recording_s"]
        <= before["dark_s"] - before["dark_recording_s"] + 1e-6,
        "dominance": after["largest_source_pct"] <= before["largest_source_pct"],
        "speech": all(before[k] == after[k] for k in ("speech_s", "joins", "listen_s", "speech_risk")),
        "no_lost_sources": after["sources"] >= before["sources"],
    }


def snapshot(root, rows):
    """Keep release thresholds independent of HTML labels and viewing sessions."""
    return {
        "reference_sha256": digest(root / "reference.json"),
        "version": 1,
        "exports": {
            r["dataset"]: {
                k: r[k]
                for k in (
                    "output_sha256",
                    "audio_sha256",
                    "video_s",
                    "dark_s",
                    "sources",
                    "longest_view_s",
                    "largest_source_pct",
                    "similar_joins",
                    "speech_risk",
                )
            }
            for r in rows
            if r["arm"] == "v52"
        },
    }


def regressions(previous, current):
    if (
        previous["version"] != current["version"]
        or previous["reference_sha256"] != current["reference_sha256"]
        or previous["exports"].keys() != current["exports"].keys()
    ):
        raise ValueError("Checkpoints must use the same verified reference")
    changes = {}
    for name, old in previous["exports"].items():
        new = current["exports"][name]
        issues = [k for k in ("video_s", "audio_sha256", "speech_risk") if new[k] != old[k]]
        issues.extend(
            k for k in ("dark_s", "largest_source_pct", "longest_view_s", "similar_joins") if new[k] > old[k]
        )
        if new["sources"] < old["sources"]:
            issues.append("sources")
        if issues:
            changes[name] = issues
    return changes


def audit(baseline, root, *, against=None, record=False):
    contract = json.loads((root / "reference.json").read_bytes())
    rows, results = [], {}
    for name in contract["collections"]:
        trial, reference = locked(baseline, root, name)
        folder = root / name
        candidate = json.loads((folder / "v52.json").read_bytes())
        if (
            candidate["reference"] != digest(root / "reference.json")
            or candidate["trial"] != reference["trial"]
            or candidate["arm"] != "v52"
        ):
            raise ValueError("Wrong candidate or reference")
        print(name, "Auditing both exports", flush=True)
        for version, export in zip(VERSIONS, (reference, candidate), strict=True):
            path = folder / (version + ".mp4")
            if digest(path) != export["sha256"]:
                raise ValueError("An export changed")
            rows.append(measurements(path, trial, export, reference["speech_intervals"], name, version))
        a, b = rows[-2:]
        same = retained(
            contracts.StoryPlan.model_validate(reference["plan"]),
            contracts.StoryPlan.model_validate(candidate["plan"]),
        )
        flags = checks(a, b, timeline_ok=same)
        if set(flags) != set(contract["checks"]):
            raise ValueError("The quality rules differ from the frozen specification")
        results[name] = flags
        for row in (a, b):
            row["audio_identical"] = flags["decoded_audio"]
            row["passed"] = all(flags.values())
        print(name, flags, flush=True)
    paired_metrics.write_metrics(root, rows)
    pairs.save(root / "checks.json", results)
    current = snapshot(root, rows)
    if against:
        changes = regressions(json.loads(against.read_bytes()), current)
        if changes:
            raise ValueError(f"Measurements worsened since the checkpoint: {changes}")
    if record:
        if not all(all(v.values()) for v in results.values()):
            raise ValueError("Only technically passing comparisons can be recorded")
        with (root / "checkpoint.json").open("x", encoding="utf-8") as file:
            json.dump(current, file, indent=2)
    return results


def main():
    pairs.local_tools()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "render", "check"))
    parser.add_argument("baseline", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--name")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--record", action="store_true", help="Write a new, non-overwriting checkpoint")
    parser.add_argument("--against", type=Path, help="Compare metrics with an existing checkpoint")
    parser.add_argument("--label", action="append", default=[], help="folder=display name")
    args = parser.parse_args()
    base, root = args.baseline.resolve(), args.root.resolve()
    if args.action == "freeze":
        freeze(base, root)
        print(digest(root / "reference.json"))
    elif args.action == "render":
        if not args.name or not args.source:
            parser.error("Pass --name and --source")
        if args.name not in json.loads((root / "reference.json").read_bytes())["collections"]:
            parser.error("Unknown collection")
        if root.is_relative_to(args.source.resolve()) or args.source.resolve().is_relative_to(root):
            parser.error("Use a separate source folder")
        with TemporaryDirectory(dir=root) as temp:
            values = prepare(base, root, args.name, args.source, Path(temp))
            generate(base, root, args.name, *values, Path(temp))
    else:
        results = audit(base, root, against=args.against, record=args.record)
        print(review.build(root, dict(item.split("=", 1) for item in args.label)))
        if not all(all(v.values()) for v in results.values()):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
