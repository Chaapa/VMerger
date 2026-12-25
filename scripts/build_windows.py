"""Build the private Windows x64 ZIP from pinned tools and a relocatable CPython."""

import argparse
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from bootstrap_windows import PYTHON, ROOT, TOOLS, build_vector, digest, packages, verified

WEED_LICENSE = (
    "SeaweedFS license",
    "https://raw.githubusercontent.com/seaweedfs/seaweedfs/4.49/LICENSE",
    "d789d433cc11da163273d1e39be2e8fa67642f9a58ef220d3f258fa9c14ef613",
)
DEV = {
    "coverage",
    "hypothesis",
    "iniconfig",
    "numpy",
    "pluggy",
    "pytest",
    "pytest-cov",
    "ruff",
    "sortedcontainers",
    "pygments",
}
FILES = [
    "Start VMerger.cmd",
    "Install local AI.cmd",
    "Install local AI 4B.cmd",
    "Install local AI 8B.cmd",
    "Install audio AI.cmd",
    "Install visual AI.cmd",
    "Install music.cmd",
    "scripts/install_music.py",
    "vmerger/collection.json",
    "scripts/install_local_ai.py",
    "README-Windows.md",
    "docs/first-run.md",
    "docs/first-run-ru.md",
    "docs/desktop.md",
    "docs/downloads.md",
    "docs/local-setup.md",
    "docs/providers.md",
    "docs/images/on-device-setup.png",
    "docs/montage.md",
    "experiments/__init__.py",
    "experiments/pairs.py",
    "experiments/paired_metrics.py",
    "experiments/quality.py",
    "experiments/long_review.py",
    "experiments/long_review.html",
    "experiments/long_samples.py",
    "experiments/release.py",
    "experiments/release-ru.md",
    "experiments/long-ru.md",
    "experiments/review.py",
    "experiments/review.html",
    "experiments/ratings.py",
    "experiments/paired-ru.md",
    "experiments/quality-ru.md",
    "LICENSE",
    ".env.example",
    "config/ai.toml",
    "alembic.ini",
    "scripts/__init__.py",
    "scripts/configure.py",
    "scripts/native.py",
    "scripts/editor_window.py",
    "scripts/launcher.py",
    "scripts/launcher_ui.py",
    "scripts/assets/controls.png",
    "scripts/assets/icon.png",
    "scripts/assets/landscape.png",
    "scripts/assets/mark.png",
    "scripts/serve.py",
    "migrations/env.py",
    "migrations/sql/001_initial.sql",
]


def copy(path, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, dest)


def runtime(app, cache, wheels):
    archive = verified(PYTHON, cache / "python.tar.gz")
    with tarfile.open(archive) as tar:
        for item in tar:
            path = Path(item.name)
            if path.parts[0] != "python" or len(path.parts) < 2 or not item.isfile():
                continue
            if (
                path.parts[1] in {"include", "libs", "Scripts"}
                or path.suffix in {".pdb", ".pyc"}
                or "__pycache__" in path.parts
                or "site-packages" in path.parts
                or "test" in path.parts
            ):
                continue
            if ".." in path.parts:
                raise RuntimeError("Unsafe runtime path")
            target = app / "runtime" / path.relative_to("python")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(item) as source, target.open("wb") as file:
                shutil.copyfileobj(source, file)
    pins = [
        line
        for line in (ROOT / "requirements-windows.lock").read_text(encoding="ascii").splitlines()
        if line and line.split("==")[0].lower() not in DEV
    ]
    (app / "runtime.lock").write_text("\n".join(pins) + "\n")
    python = app / "runtime/python.exe"
    args = [
        sys.executable,
        "-I",
        "-m",
        "pip",
        "--isolated",
        "install",
        "--disable-pip-version-check",
        "--only-binary=:all:",
        "--require-hashes",
        "--no-compile",
        "--no-deps",
        "--target",
        app / "runtime/Lib/site-packages",
        "-r",
        app / "runtime.lock",
    ]
    if wheels:
        args += ["--no-index", "--find-links", wheels]
    subprocess.run(args, check=True)
    scripts = app / "runtime/Lib/site-packages/bin"
    if scripts.is_dir() and scripts.resolve().is_relative_to(app.resolve()):
        shutil.rmtree(scripts)
    (app / "runtime/python312._pth").write_text(".\nDLLs\nLib\nLib/site-packages\n..\n")
    subprocess.run(
        [
            python,
            "-B",
            "-c",
            "import tkinter,psycopg,psycopg_binary,psutil,uvicorn,alembic;"
            "import scripts.launcher,scripts.launcher_ui,vmerger.api,vmerger.worker; "
            "assert tkinter.Tcl().eval('info patchlevel')",
        ],
        cwd=app,
        check=True,
    )
    return pins


def extract_tools(app, cache, stage):
    for package in packages:
        name = package[0]
        archive = verified(package, cache / (name + ".zip"))
        with zipfile.ZipFile(archive) as zipped:
            for entry in zipped.infolist():
                path = Path(entry.filename)
                if entry.is_dir():
                    continue
                if path.is_absolute() or ".." in path.parts:
                    raise RuntimeError("Unsafe dependency path")
                if name == "postgres":
                    if len(path.parts) < 2 or path.parts[1] not in {
                        "bin",
                        "lib",
                        "share",
                        "include",
                        "server_license.txt",
                        "commandlinetools_3rd_party_licenses.txt",
                    }:
                        continue
                if name == "ffmpeg" and path.name not in {
                    "ffmpeg.exe",
                    "ffprobe.exe",
                    "README.txt",
                    "LICENSE",
                }:
                    continue
                zipped.extract(entry, stage / name)
    build_vector(stage)
    pg = stage / "postgres/pgsql"
    pgout = app / "tools/postgres/pgsql"
    for path in pg.rglob("*"):
        rel = path.relative_to(pg)
        if not path.is_file():
            continue
        if rel.parts[0] == "include" or "locale" in rel.parts or "doc" in rel.parts:
            continue
        if (
            rel.parts[0] == "bin"
            and path.suffix == ".exe"
            and path.name
            not in {
                "postgres.exe",
                "pg_ctl.exe",
                "pg_dump.exe",
                "pg_restore.exe",
                "psql.exe",
                "initdb.exe",
                "pg_isready.exe",
            }
        ):
            continue
        if path.name.startswith("wx") or path.suffix in {".lib", ".pdb", ".a"}:
            continue
        copy(path, pgout / rel)
    copy(next((stage / "pgvector").glob("*/LICENSE")), pgout / "pgvector-LICENSE")
    copy(verified(WEED_LICENSE, cache / "weed-LICENSE"), stage / "weed/LICENSE")
    for folder in ("weed", "ffmpeg"):
        shutil.copytree(stage / folder, app / "tools" / folder)
    for dll in (app / "runtime").glob("vcruntime*.dll"):
        copy(dll, pgout / "bin" / dll.name)
    for exe in ("postgres", "pg_ctl", "initdb"):
        subprocess.run([pgout / "bin" / (exe + ".exe"), "--version"], check=True)


def build(out, cache, wheels, web):
    out.mkdir(exist_ok=True, parents=True)
    cache.mkdir(exist_ok=True, parents=True)
    if web:
        pnpm = shutil.which("pnpm")
        subprocess.run(
            [pnpm, "--dir", "web", "install", "--ignore-scripts", "--frozen-lockfile"], cwd=ROOT, check=True
        )
        subprocess.run([pnpm, "--dir", "web", "run", "build"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory(dir=out) as folder:
        stage = Path(folder)
        app = stage / "VMerger"
        for name in FILES:
            copy(ROOT / name, app / name)
        for pattern in (
            "vmerger/*.py",
            "migrations/versions/*.py",
            "web/dist/index.html",
            "web/dist/assets/*.css",
            "web/dist/assets/*.js",
        ):
            files = list(ROOT.glob(pattern))
            if not files:
                raise RuntimeError("Missing build inputs for " + pattern)
            for path in files:
                copy(path, app / path.relative_to(ROOT))
        pins = runtime(app, cache, wheels)
        extract_tools(app, cache, stage)
        manifest = {
            "windows": "x64",
            "archives": [{"url": item[1], "sha256": item[2]} for item in [PYTHON, *packages]],
            "python": [line.split()[0] for line in pins],
            "web": json.loads((ROOT / "web/package.json").read_text())["dependencies"],
            "pgvector": "Built for x64 with the PostgreSQL headers and import library from this build.",
        }
        (app / "dependencies.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        copy(ROOT / "web/pnpm-lock.yaml", app / "web/pnpm-lock.yaml")
        archive = stage / "VMerger-Windows-x64.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as zip:
            for path in sorted(app.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(stage)
                if any(
                    x in rel.parts for x in (".env", ".local", ".venv", "__pycache__", "pgdata", "seaweed")
                ) or path.suffix in {".mp4", ".pyc", ".log", ".wav", ".webm"}:
                    raise RuntimeError(f"Unexpected private or generated file: {rel}")
                zip.write(path, rel)
        with zipfile.ZipFile(archive) as zip:
            if zip.testzip() is not None:
                raise RuntimeError("Archive verification failed")
        sha = digest(archive)
        print(f"{archive.name}  {archive.stat().st_size} bytes  {sha}")
        archive.replace(out / archive.name)
        (out / (archive.name + ".sha256")).write_text(f"{sha}  {archive.name}\n")
        copy(app / "dependencies.json", out / "dependencies.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=TOOLS)
    parser.add_argument("--wheels", type=Path)
    parser.add_argument("--reuse-web", action="store_true")
    args = parser.parse_args()
    build(args.out.resolve(), args.cache.resolve(), args.wheels, not args.reuse_web)
