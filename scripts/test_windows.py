"""Verify the ZIP against disposable data. Requires a separate test runner with psutil."""

import argparse
import hashlib
import json
import locale
import os
import platform
import socket
import subprocess
import time
import zipfile
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

import psutil

ORIGIN = "http://127.0.0.1:8000"


def fixture_folders(encoding):
    """Keep the native tool paths representable in Windows' ANSI code page."""
    for pair in (
        ("Юра Видео проекты", "Личные данные"),
        ("Zoë Video projects", "Données privées"),
        ("My Video projects", "Private data"),
    ):
        try:
            for name in pair:
                if name.encode(encoding).decode(encoding) != name:
                    raise ValueError("Lossy native path")
        except ValueError:
            continue
        return pair
    raise ValueError(f"No supported directory name for {encoding}")


def check(archive, work):
    encoding = locale.getencoding()
    folder_name, data_name = fixture_folders(encoding)
    report = {
        "system": platform.platform(),
        "native_encoding": encoding,
        "test_folders": [folder_name, data_name],
        "clean_machine": False,
        "archive_bytes": archive.stat().st_size,
        "network": "Loopback services, invalid external HTTP proxies. No OS-level isolation.",
    }
    with archive.open("rb") as f:
        report["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
    assert report["sha256"] == archive.with_suffix(".zip.sha256").read_text().split()[0]
    run = work / (folder_name + " " + uuid4().hex[:8])
    data = run / data_name
    app = run / "VMerger"
    print("Working folder", run, flush=True)
    with zipfile.ZipFile(archive) as z:
        assert all(Path(name).parts[0] == "VMerger" and ".." not in Path(name).parts for name in z.namelist())
        assert not any(
            set(Path(name).parts) & {".env", ".venv", ".local", "pgdata", "seaweed"} for name in z.namelist()
        )
        z.extractall(run)
    bin = app / "runtime/python.exe"
    env = dict(
        os.environ,
        VMERGER_DATA_DIR=str(data),
        PATH=os.environ["SystemRoot"] + "\\System32",
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
        NO_PROXY="127.0.0.1",
        PYTHONUTF8="1",
    )
    command = [bin, "-B", "-u", "-m", "scripts.launcher", "--headless", "--no-browser"]
    opener = build_opener(ProxyHandler({}))

    def api(path, body=None, raw=False):
        request = Request(
            ORIGIN + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Origin": ORIGIN,
                "X-VMerger-Request": "1",
                "Content-Type": "application/json",
                "Authorization": "Bearer " + token,
            },
        )
        with opener.open(request, timeout=60) as response:
            return response.read() if raw else json.load(response)

    def launch(label):
        start = time.monotonic()
        handle = subprocess.Popen(
            command,
            cwd=app,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        logfile = data / "launcher.log"
        while time.monotonic() - start < 180:
            if handle.poll() is not None:
                raise RuntimeError(
                    logfile.read_text(encoding="utf-8")[-900:]
                    if logfile.exists()
                    else "Launcher exited unexpectedly"
                )
            if logfile.exists() and logfile.read_text(encoding="utf-8").strip().endswith("VMerger Ready"):
                break
            time.sleep(0.25)
        else:
            (data / "cancel").touch()
            raise TimeoutError("Startup exceeded 180 seconds")
        report[label + "_seconds"] = round(time.monotonic() - start, 2)
        print(label, report[label + "_seconds"], flush=True)
        return handle

    def owned():
        result = []
        for p in psutil.process_iter(["exe"]):
            if p.info["exe"] and Path(p.info["exe"]).resolve().is_relative_to(app):
                result.append(p)
        return result

    def stop(handle, kind="stop"):
        (data / kind).touch()
        handle.wait(timeout=120)
        assert not owned(), "Orphaned processes"
        print("Stopped", flush=True)

    first = launch("first_start")
    try:
        token = next(
            line[10:] for line in (data / ".env").read_text().splitlines() if line.startswith("APP_TOKEN=")
        )
        assert not api("/readyz")["ai_available"]
        assert api("/api/config")["edit_mode"] == "local_edit"
        report["idle_sum_working_set_mib"] = round(sum(p.memory_info().rss for p in owned()) / 1024**2, 1)
        duplicate = subprocess.run(command, cwd=app, env=env, timeout=12, capture_output=True)
        assert duplicate.returncode == 0 and b"Already running" in duplicate.stdout
        project = api("/api/sample", {})
        url = "/api/projects/" + project["id"]
        a, b, c, d = project["settings"]["sample"]
        plan = {
            "title": "Offline test",
            "summary": "",
            "clips": [{"asset_id": k, "start": 0, "end": t} for k, t in [(a, 2), (b, 3), (c, 3)]],
        }
        body = {"plan": plan}
        exports = []
        for index, last in enumerate((c, d), 1):
            plan["clips"][-1]["asset_id"] = last
            body["request_id"] = str(uuid4())
            start = time.monotonic()
            result = api(url + "/cuts", body)
            assert result == api(url + "/cuts", body)
            for _ in range(150):
                view = api(url)
                job = next(j for j in view["jobs"] if j["id"] == result["job_id"])
                assert job["status"] != "failed", job["error"]
                if len(view["renders"]) == index:
                    break
                time.sleep(0.6)
            assert len(view["renders"]) == index
            report[f"v{index}_seconds"] = round(time.monotonic() - start, 2)
            print("Export", index, report[f"v{index}_seconds"], flush=True)
            out = url + "/objects/" + view["renders"][-1]["storage_object_id"]
            content = api(out, raw=True)
            assert b"ftyp" in content[:32]
            exports.append((out, hashlib.sha256(content).digest()))
            body.update(
                story_id=result["story_id"], parent_version_id=result["version_id"], protect_seconds=5
            )
        assert exports[0][1] != exports[1][1]
    finally:
        stop(first)
    second = launch("restart")
    try:
        view = api(url)
        assert len(view["assets"]) == 4 and len(view["renders"]) == 2 and len(view["edit_versions"]) == 2
        for path, sha in exports:
            assert hashlib.sha256(api(path, raw=True)).digest() == sha
        sources = run / "Камера"
        sources.mkdir()
        for i, asset in enumerate(view["assets"]):
            original = api(url + "/objects/" + asset["storage_object_id"], raw=True)
            assert original
            (sources / f"{i}.mp4").write_bytes(original)
        assert view["stories"][0]["current_version_id"] == result["version_id"]
        body["request_id"] = str(uuid4())
        body["plan"]["clips"] += [{"asset_id": d, "start": 0, "end": 4}] * 10
        api(url + "/cuts", body)
        for _ in range(60):
            if list(data.glob("runs/*/busy")):
                break
            time.sleep(0.25)
        assert list(data.glob("runs/*/busy"))
    finally:
        stop(second, "cancel")
    third = launch("after_cancel")
    try:
        view = api(url)
        assert view["jobs"][-1]["status"] == "cancelled" and len(view["renders"]) == 2
        assert view["stories"][0]["current_version_id"] == result["version_id"]
        worker = next(p for p in owned() if "vmerger.worker" in p.cmdline())
        assert bin.samefile(worker.exe()) and str(data / "runs") in str(worker.cmdline()[-1])
        worker.terminate()
        assert third.wait(90) != 0 and not owned()
    finally:
        if third.poll() is None:
            stop(third)
    with socket.socket() as other:
        other.bind(("127.0.0.1", 8000))
        other.listen()
        conflict = subprocess.run(command, cwd=app, env=env, capture_output=True, timeout=30)
        assert conflict.returncode != 0 and b"8000" in conflict.stdout
        assert other.getsockname()[1] == 8000 and not owned()
    log = (data / "launcher.log").read_text(encoding="utf-8")
    assert token not in log and "Offline test" not in log
    # Run the bundled experiment tools with no workspace configuration or running services.
    cli_env = env.copy()
    for key in (
        "VMERGER_ENV_FILE",
        "DATABASE_URL",
        "S3_ENDPOINT",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
        "APP_TOKEN",
        "LOCAL_MODELS_DIR",
        "FFMPEG_BIN",
        "FFPROBE_BIN",
    ):
        cli_env.pop(key, None)

    def experiment(*args):
        return subprocess.run(
            [bin, "-B", "-m", *args], cwd=app, env=cli_env, capture_output=True, timeout=240, check=True
        ).stdout

    for tool in (
        "pairs",
        "paired_metrics",
        "quality",
        "long_review",
        "long_samples",
        "release",
        "review",
        "ratings",
    ):
        assert b"usage" in experiment("experiments." + tool, "--help")
    output = run / "trial" / "sample"
    args = ["experiments.pairs", sources, output, "--arm", "local", "--count", "3", "--seconds", "6"]
    experiment(*args)
    assert (output / "local.mp4").stat().st_size > 0
    assert b"Already completed local" in experiment(*args)
    report["checks"] = [
        "isolated data",
        "native folders with spaces and Cyrillic media folder",
        "developer tools removed from PATH",
        "duplicate launch",
        "V1 and V2",
        "restart and original bytes",
        "cancel during render",
        "worker failure",
        "occupied port",
        "no orphaned processes",
        "evaluation CLI without workspace services",
        "offline synthetic montage and resume",
    ]
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--work", type=Path, default=Path(".local/packaging-test"))
    args = parser.parse_args()
    archive = args.archive.resolve()
    result = check(archive, args.work.resolve())
    path = archive.with_suffix(".report.json")
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(path)
