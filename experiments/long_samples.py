"""Render paired local excerpts for hand-selected edit decisions without changing the original film."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from vmerger import contracts, film, media

from . import pairs, quality


def alternative(example, assets):
    """Use a sequence of uninterrupted source ranges of the same total length as the reference excerpt."""
    keys = {asset["ordinal"]: key for key, asset in assets.items()}
    clips = [
        contracts.Clip(asset_id=keys[ordinal], start=a, end=b, focus="dialogue")
        for ordinal, a, b in example["ranges"]
    ]
    plan = contracts.StoryPlan(
        title="Preview",
        summary="Alternative",
        clips=clips,
        montage=contracts.Montage(style="friends", full_hd=False, title_style="off", tracks=[]),
    )
    duration = contracts.validate_plan(plan, assets, 3600)
    a, b = example["excerpt"]
    if not (0 <= a <= example["at"] < b and round(30 * duration) == round(30 * (b - a))):
        raise ValueError("Check the preview window and duration")
    return plan


def render(folder, source):
    pairs.local_tools()
    recipe = json.loads((folder / "samples.json").read_bytes())
    movie = folder / "device.mp4"
    record = json.loads((folder / "device.json").read_bytes())
    trial = json.loads((folder / "trial.json").read_bytes())
    assets = trial["assets"]
    if (
        quality.digest(movie) != record["sha256"]
        or recipe["output_sha256"] != record["sha256"]
        or record["trial"] != contracts.canonical_hash(trial)
    ):
        raise ValueError("Examples must match the measured export")
    inputs = sorted(
        (p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in pairs.EXTENSIONS),
        key=lambda p: p.relative_to(source).as_posix().casefold(),
    )
    plans = []
    paths = {}
    seen = set()
    for example in recipe["examples"]:
        if example["at"] in seen or example["excerpt"][1] > record["actual_s"] + 0.001:
            raise ValueError("Duplicate or invalid time")
        seen.add(example["at"])
        plan = alternative(example, assets)
        plans.append((example, plan))
        for clip in plan.clips:
            key = str(clip.asset_id)
            if key not in paths:
                path = inputs[assets[key]["ordinal"] - 1].resolve()
                if not path.is_relative_to(source) or quality.digest(path) != assets[key]["sha256"]:
                    raise ValueError("The original source file has changed")
                paths[key] = path

    output = folder / "previews"
    if output.exists():
        raise FileExistsError("Keep the previous previews separately")
    with TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp) / "previews"
        stage.mkdir()
        entries = []
        for i, (example, plan) in enumerate(plans, 1):
            print("Excerpt", i, example["at"], flush=True)
            a, b = example["excerpt"]
            frames = round(30 * (b - a))
            before = stage / f"{i:02}-before.mp4"
            after = stage / f"{i:02}-after.mp4"
            media.run(
                media.command()
                + [
                    "-ss",
                    str(a),
                    "-protocol_whitelist",
                    "file,pipe",
                    "-i",
                    str(movie),
                    "-t",
                    str(frames / 30),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                    "-map_metadata",
                    "-1",
                    "-map_chapters",
                    "-1",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "3",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "18",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "224k",
                    "-movflags",
                    "+faststart",
                    str(before),
                ],
                1800,
            )
            film._check(before, frames / 30, plan)
            with TemporaryDirectory(dir=temp) as work:
                alternate, _ = film.render_film(plan, paths, assets, Path(work))
                alternate.rename(after)
            entries.append(
                {
                    "at": example["at"],
                    "frames": frames,
                    "before": quality.digest(before),
                    "after": quality.digest(after),
                }
            )
        pairs.save(
            stage / "pairs.json",
            {
                "output_sha256": record["sha256"],
                "recipe_sha256": quality.digest(folder / "samples.json"),
                "pairs": entries,
            },
        )
        stage.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    render(args.folder.resolve(strict=True), args.source.resolve(strict=True))


if __name__ == "__main__":
    main()
