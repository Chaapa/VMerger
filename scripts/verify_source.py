"""Verify a GitHub source ZIP against a trusted local commit without extracting it."""

import argparse
import hashlib
import subprocess
import zipfile
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", *args], cwd=Path(__file__).resolve().parents[1])


def verify(archive, revision):
    commit = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").strip()
    files = {}
    for row in git("ls-tree", "-r", "-z", commit.decode()).split(b"\0"):
        if not row:
            continue
        meta, name = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if kind != b"blob" or mode not in {b"100644", b"100755"}:
            raise ValueError(f"Unexpected Git entry: {name!r}")
        files[name.decode()] = oid
    with zipfile.ZipFile(archive) as source:
        if source.comment != commit:
            raise ValueError("The ZIP does not identify the expected commit")
        verify_entries(source, files)
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return commit.decode(), len(files), digest


def verify_entries(source, files):
    seen = set()
    root = None
    for item in source.infolist():
        top, sep, name = item.filename.partition("/")
        if root is None:
            root = top
        parts = item.filename.rstrip("/").split("/")
        if (
            not sep
            or top != root
            or not root.startswith("VMerger-")
            or any(p in {"", ".", ".."} or "\\" in p or ":" in p for p in parts)
            or (item.external_attr >> 16) & 0o170000 == 0o120000
        ):
            raise ValueError(f"Invalid source path: {item.filename}")
        if item.is_dir():
            continue
        if name not in files or name.casefold() in seen:
            raise ValueError(f"Extra or duplicate file: {name}")
        seen.add(name.casefold())
        data = source.read(item)
        if name.endswith(".cmd"):
            data = data.replace(b"\r\n", b"\n")
        if (
            hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest().encode()
            != files[name]
        ):
            raise ValueError(f"File differs from Git: {name}")
    if len(seen) != len(files):
        raise ValueError("Incomplete source archive")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("revision", help="Trusted local tag or commit ID")
    args = parser.parse_args()
    commit, count, sha256 = verify(args.archive, args.revision)
    print(f"{count} files match {commit}")
    print(f"{sha256}  {args.archive.name}")
