"""Audit fresh 5.2 / 5.3 device runs, then build a private offline A/B review."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from . import long_review, pairs, ratings, review


def matched(before, after):
    """Match both the source bytes and their order. A canonical JSON hash ignores object order."""
    a, b = [json.loads((p / "trial.json").read_bytes()) for p in (before, after)]
    if a != b or list(a["assets"]) != list(b["assets"]) or before.name != after.name:
        raise ValueError("Different collections, source order or settings")
    left, right = [json.loads((p / "device.json").read_bytes()) for p in (before, after)]
    if left["plan"]["montage"] != right["plan"]["montage"]:
        raise ValueError("Montage settings do not match")
    return left["speech_intervals"] == right["speech_intervals"]


def build(root, comparisons, labels):
    root = root.resolve()
    if root.exists():
        raise FileExistsError("Use a new folder for the private comparison")
    root.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / "comparison"
        stage.mkdir()
        for before, after in comparisons:
            same = matched(before, after)
            dest = stage / before.name
            dest.mkdir()
            pair = []
            for folder, arm in ((before, "v52"), (after, "v53")):
                print(folder.name, arm, "Checking the complete export", flush=True)
                row, _ = long_review.audit(folder, allow_sample=True)
                row.update(arm=arm, same_speech_intervals=same)
                pair.append(row)
                shutil.copyfile(folder / "device.mp4", dest / f"{arm}.mp4")
                pairs.save(dest / f"{arm}.json", {"arm": arm, "sha256": row["output_sha256"]})
            for row in pair:
                row["audio_identical"] = pair[0]["audio_sha256"] == pair[1]["audio_sha256"]
            rows.extend(pair)
        pairs.save(stage / "metrics.json", rows)
        pairs.save(stage / "acceptance.json", ratings.release_results(rows, []))
        review.build(stage, labels)
        stage.rename(root)
    return rows


def main():
    pairs.local_tools()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--pair", nargs=2, type=Path, action="append", required=True, metavar=("OLD", "NEW"))
    parser.add_argument("--label", action="append", default=[], help="folder=display name")
    args = parser.parse_args()
    build(args.out, args.pair, dict(item.split("=", 1) for item in args.label))
    print(args.out / "index.html")


if __name__ == "__main__":
    main()
