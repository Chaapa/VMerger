"""Build a standalone Russian listening test alongside verified local exports."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from .pairs import ARMS


def methods(rows):
    seen = {r["arm"] for r in rows}
    for pair in (ARMS, ("v51", "v52"), ("v52", "v53")):
        if seen == set(pair):
            return pair
    raise ValueError("Expected one matched pair of methods or releases")


def build(root, labels):
    rows = json.loads((root / "metrics.json").read_bytes())
    arms = methods(rows)
    names = list(dict.fromkeys(r["dataset"] for r in rows))
    pairs = []
    for name in sorted(names, key=lambda x: list(labels).index(x) if x in labels else len(labels)):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            raise ValueError("Use simple output folder names, set public-facing names via --label")
        versions = [r for r in rows if r["dataset"] == name]
        if len(versions) != 2 or {r["arm"] for r in versions} != set(arms):
            raise ValueError("Incomplete pair")
        for r in versions:
            path = root / name / (r["arm"] + ".mp4")
            record = json.loads(path.with_suffix(".json").read_bytes())
            with path.open("rb") as f:
                if (
                    hashlib.file_digest(f, "sha256").hexdigest() != record["sha256"]
                    or r["output_sha256"] != record["sha256"]
                ):
                    raise ValueError("Export changed. Repeat the measurement")
            r["file"] = path.relative_to(root).as_posix()
            r["ref"] = record["sha256"][:16]
        pairs.append({"id": name, "name": labels.get(name, name), "films": versions})
    if not pairs:
        raise ValueError("No complete pairs")
    data = json.dumps(pairs, ensure_ascii=False).replace("<", "\\u003c")
    document = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
    path = root / "index.html"
    path.write_text(document.replace("__TRIAL_DATA__", data), encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--label", action="append", default=[], help="folder=display name")
    args = parser.parse_args()
    print(build(args.root, dict(item.split("=", 1) for item in args.label)))


if __name__ == "__main__":
    main()
