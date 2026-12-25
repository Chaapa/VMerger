"""Pinned Windows tools for developers and the portable build."""

import hashlib
import http.client
import os
import shutil
import ssl
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".local/tools"
packages = [
    (
        "postgres",
        "https://get.enterprisedb.com/postgresql/postgresql-18.6-1-windows-x64-binaries.zip",
        "fbe23da234ee31547bf8a36d29dfd81e82b849df2d2b78d2eecb43d360252f8c",
    ),
    (
        "weed",
        "https://github.com/seaweedfs/seaweedfs/releases/download/4.49/windows_amd64.zip",
        "34f722f32399293721ba5d87f59a2ee9d108f09267f8a6a6bc8b8c84d72ab171",
    ),
    (
        "ffmpeg",
        "https://github.com/GyanD/codexffmpeg/releases/download/8.1.2/ffmpeg-8.1.2-essentials_build.zip",
        "db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec",
    ),
    (
        "pgvector",
        "https://github.com/pgvector/pgvector/archive/refs/tags/v0.8.7.zip",
        "7b3b8188a5cc0aa96db3c8f3fca1e78a8a612c46545065490c76448705c6b29e",
    ),
]

PYTHON = (
    "python",
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261211/"
    "cpython-3.12.16%2B20261211-x86_64-pc-windows-msvc-install_only.tar.gz",
    "f9dad5bbd14035202bf9598e2032ac15d3036b6ab3e1acaaa13d3f9986168b82",
)
NODE = (
    "node",
    "https://nodejs.org/dist/v24.24.0/node-v24.24.0-win-x64.zip",
    "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc",
)
PNPM = (
    "pnpm",
    "https://registry.npmjs.org/pnpm/-/pnpm-11.25.0.tgz",
    "33dd0748f27e7916c4f1c8b6943461983e3453b06bbda6312a6280130b4881e5",
)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _receive(url, target):
    with urllib.request.urlopen(url, timeout=300) as source, target.open("wb") as stream:
        shutil.copyfileobj(source, stream)
        length = getattr(source, "headers", {}).get("Content-Length")
        if length and stream.tell() != int(length):
            raise ConnectionError("Incomplete setup download")


def _download(name, url, target):
    try:
        _receive(url, target)
    except (urllib.error.URLError, http.client.HTTPException, ssl.SSLError, ConnectionError, TimeoutError) as exc:
        print(f"Retrying {name} after {type(exc).__name__}", flush=True)
        # Windows curl uses the system trust store. Keep TLS and the pinned hash mandatory.
        root = os.environ.get("SystemRoot")
        curl = Path(root) / "System32/curl.exe" if os.name == "nt" and root else None
        if curl is None or not curl.is_file():
            _receive(url, target)
            return
        result = subprocess.run(
            [
                curl, "--disable", "--fail", "--location", "--silent", "--show-error",
                "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "30",
                "--max-time", "600", "--retry", "2", "--output", target, url,
            ],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode:
            raise RuntimeError(
                f"Download of {name} failed (curl error {result.returncode}). "
                "Check your network and retry with Start VMerger.cmd."
            ) from exc


def verified(package, archive):
    name, url, expected = package
    if archive.is_file() and digest(archive) == expected:
        return archive
    print(f"Downloading {name}", flush=True)
    with tempfile.TemporaryDirectory(dir=archive.parent) as stage:
        part = Path(stage) / "download"
        _download(name, url, part)
        if digest(part) != expected:
            raise ValueError(f"Checksum mismatch for {name}. Retry the download.")
        part.replace(archive)
    return archive


def web_toolchain(tools=TOOLS):
    """Keep the Windows source build independent of globally installed JS tools."""
    tools.mkdir(parents=True, exist_ok=True)
    node = tools / "node-v24.24.0-win-x64/node.exe"
    pnpm = tools / "pnpm-11.25.0/bin/pnpm.mjs"
    if not node.is_file():
        archive = verified(NODE, tools / "node-v24.24.0.zip")
        with tempfile.TemporaryDirectory(dir=tools) as stage, zipfile.ZipFile(archive) as zipped:
            for name in ("node.exe", "LICENSE"):
                zipped.extract(f"{node.parent.name}/{name}", stage)
            (Path(stage) / node.parent.name).rename(node.parent)
    if not pnpm.is_file():
        archive = verified(PNPM, tools / "pnpm-11.25.0.tgz")
        with tempfile.TemporaryDirectory(dir=tools) as stage, tarfile.open(archive, "r:gz") as tgz:
            tgz.extractall(stage, filter="data")
            (Path(stage) / "package").rename(pnpm.parents[1])
    return node, pnpm


def compiler():
    vswhere = Path("C:/Program Files (x86)/Microsoft Visual Studio/Installer/vswhere.exe")
    vs = (
        subprocess.check_output(
            [
                str(vswhere),
                "-latest",
                "-products",
                "*",
                "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "-property",
                "installationPath",
            ],
            text=True,
        ).strip()
        if vswhere.exists()
        else ""
    )
    if not vs:
        raise RuntimeError("Install Visual Studio Build Tools with Desktop development with C++.")
    return vs + r"\VC\Auxiliary\Build\vcvars64.bat"


def build_vector(tools):
    env = dict(os.environ, PGROOT=str(tools / "postgres/pgsql"), VCVARS=compiler())
    source = next((tools / "pgvector").glob("*/Makefile.win")).parent
    script = source / "build-vector.cmd"
    script.write_text(
        '@echo off\ncall "%VCVARS%" || exit /b 1\nnmake /F Makefile.win install\n', encoding="ascii"
    )
    subprocess.run(
        ["cmd.exe", "/d", "/c", script.name],
        cwd=source,
        env=env,
        check=True,
        timeout=300,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def bootstrap(tools=TOOLS, rebuild=False):
    tools.mkdir(parents=True, exist_ok=True)
    for package in packages:
        name = package[0]
        archive = verified(package, tools / (name + ".zip"))
        destination = tools / name
        if not destination.exists():
            with tempfile.TemporaryDirectory(dir=tools) as stage, zipfile.ZipFile(archive) as zipped:
                target = Path(stage) / name
                for item in zipped.infolist():
                    if not (target / item.filename).resolve().is_relative_to(target.resolve()):
                        raise ValueError("Unsafe archive path")
                zipped.extractall(target)
                target.rename(destination)
    if rebuild or not (tools / "postgres/pgsql/lib/vector.dll").exists():
        build_vector(tools)


if __name__ == "__main__":
    bootstrap()
    print("Portable dependencies are ready. Run scripts/start_native.py next.")
