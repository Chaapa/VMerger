import io
import re
import socket
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from scripts import bootstrap_windows, configure, native


@pytest.mark.parametrize(
    "encoding,folder",
    [("cp1251", "Юра Видео проекты"), ("cp1252", "Zoë Video projects"), ("ascii", "My Video projects")],
)
def test_native_fixture_paths_round_trip_through_windows_code_page(encoding, folder):
    from scripts.test_windows import fixture_folders

    names = fixture_folders(encoding)
    assert names[0] == folder
    for name in names:
        assert name.encode(encoding).decode(encoding) == name and " " in name


def test_windows_wheel_pins_cover_the_exact_dependency_set():
    root = Path(__file__).resolve().parents[1]
    pins = (root / "requirements.lock").read_text().splitlines()
    locked = (root / "requirements-windows.lock").read_text().splitlines()
    assert [line.split()[0] for line in locked] == pins
    for line in locked:
        assert re.fullmatch(r"[a-zA-Z0-9._-]+==[a-zA-Z0-9.]+ --hash=sha256:[0-9a-f]{64}", line)


def test_source_update_invalidates_old_editor(tmp_path):
    import os

    from scripts.launcher import editor_is_current

    index = tmp_path / "web/dist/index.html"
    source = tmp_path / "web/src/LocalModels.tsx"
    index.parent.mkdir(parents=True)
    source.parent.mkdir()
    source.touch()
    assert not editor_is_current(tmp_path)
    index.touch()
    assert editor_is_current(tmp_path)
    os.utime(index, (1, 1))
    assert not editor_is_current(tmp_path)


def test_source_toolchain_is_local_and_reusable(tmp_path, monkeypatch):
    node_zip = tmp_path / "node.zip"
    with zipfile.ZipFile(node_zip, "w") as archive:
        for item in ("node.exe", "LICENSE", "unused"):
            archive.writestr("node-v24.24.0-win-x64/" + item, b"example")
    pnpm_archive = tmp_path / "pnpm.tgz"
    with tarfile.open(pnpm_archive, "w:gz") as archive:
        member = tarfile.TarInfo("package/bin/pnpm.mjs")
        member.size = 3
        archive.addfile(member, io.BytesIO(b"app"))
    calls = []

    def verified(package, target):
        assert target.parent == tmp_path
        calls.append(package[0])
        return node_zip if package == bootstrap_windows.NODE else pnpm_archive

    monkeypatch.setattr(bootstrap_windows, "verified", verified)
    node, pnpm = bootstrap_windows.web_toolchain(tmp_path)
    assert node.read_bytes() == b"example" and pnpm.read_bytes() == b"app"
    assert not (node.parent / "unused").exists()
    assert bootstrap_windows.web_toolchain(tmp_path) == (node, pnpm)
    assert calls == ["node", "pnpm"]


def test_new_source_install_bootstraps_venv_before_build(tmp_path, monkeypatch):
    from scripts import launcher

    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher, "PORTABLE", False)
    monkeypatch.setattr(launcher, "os", SimpleNamespace(name="nt", pathsep=";", environ={"PATH": "test"}))
    monkeypatch.setattr(launcher, "sys", SimpleNamespace(executable="python.exe", version_info=(3, 12)))
    monkeypatch.setattr(bootstrap_windows, "compiler", lambda: "compiler")
    monkeypatch.setattr(launcher.shutil, "disk_usage", lambda _: SimpleNamespace(free=8 * 1024**3))
    calls = []
    monkeypatch.setattr(bootstrap_windows, "bootstrap", lambda: calls.append("native"))
    node = tmp_path / "tools/node.exe"
    pnpm = tmp_path / "tools/pnpm/bin/pnpm.mjs"
    monkeypatch.setattr(bootstrap_windows, "web_toolchain", lambda _: (node, pnpm))

    def run(args, **kw):
        if args[0] == node:
            assert args[1] == pnpm and kw["env"]["PATH"] == str(node.parent) + ";test"
        calls.append(args)

    monkeypatch.setattr(launcher.subprocess, "run", run)
    assert launcher.prepare(True, True) == "restart"
    assert calls[0][-2:] == ["venv", ".venv"]
    assert calls[1][-3:] == ["--require-hashes", "-r", "requirements-windows.lock"]
    assert "--only-binary=:all:" in calls[1] and "--isolated" in calls[1]
    assert "--ignore-scripts" in calls[3]
    assert calls[2] == "native" and calls[3][-1] == "--frozen-lockfile" and calls[4][-1] == "build"
    python = tmp_path / ".venv/Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    assert launcher.prepare(True, False) == "restart"
    assert len(calls) == 5


def test_setup_preserves_settings(tmp_path):
    data = tmp_path / "workspace"
    path = tmp_path / ".env"
    first = configure.configure(path, data)
    assert ":55432/" in first["DATABASE_URL"]
    assert first["APP_ORIGIN"] == "http://127.0.0.1:8000"
    assert first["EDIT_MODE"] == "local_edit"
    assert len(first["APP_TOKEN"]) >= 32
    original = path.read_bytes() + b"\nCUSTOM_MODEL=unchanged\n"
    path.write_bytes(original)
    secret_file = data / "s3.json"
    before = secret_file.read_bytes()
    assert configure.configure(path, data)["APP_TOKEN"] == first["APP_TOKEN"]
    assert original == path.read_bytes()
    assert secret_file.read_bytes() == before


def test_setup_retries_only_temporary_file_locks(monkeypatch):
    from scripts import launcher

    delays = []
    monkeypatch.setattr(launcher.time, "sleep", delays.append)
    sharing = OSError("file in use")
    sharing.winerror = 32
    results = iter([PermissionError(), sharing, "ready", ValueError("unverified"), sharing, sharing, sharing])

    def install():
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    assert launcher._setup_tools("native tools", install) == "ready"
    assert delays == [1, 2]
    with pytest.raises(RuntimeError, match=r"native tools \(ValueError\)"):
        launcher._setup_tools("native tools", install)
    assert delays == [1, 2]
    with pytest.raises(RuntimeError, match="WinError 32"):
        launcher._setup_tools("native tools", install)
    assert delays == [1, 2, 1, 2]


def test_port_conflict_leaves_socket_open():
    with socket.socket() as service:
        service.bind(("127.0.0.1", 0))
        service.listen()
        port = service.getsockname()[1]
        with pytest.raises(native.Attention, match=str(port)):
            native.free_port(port)
        assert service.getsockname()[1] == port


def test_postgres_ownership_matches_file_identity_and_the_cluster(tmp_path, monkeypatch):
    manager = native.Supervisor(tmp_path, False)
    manager.pg = tmp_path / "PostgreSQL binaries"
    manager.pg.mkdir()
    exe = manager.pg / "postgres.exe"
    exe.write_bytes(b"test fixture")
    alias = tmp_path / "postgres.exe"
    alias.hardlink_to(exe)
    manager.cluster.mkdir()
    (manager.cluster / "postmaster.pid").write_text("123\ncluster\n1000\n")
    args = [str(alias), "-D", str(manager.cluster)]
    proc = SimpleNamespace(pid=123, exe=lambda: str(alias), create_time=lambda: 1000.5)
    manager.owned["PostgreSQL"] = {"args": args}
    monkeypatch.setattr(native, "same_process", lambda record: proc)
    assert manager.get("PostgreSQL") is proc
    args[-1] = str(tmp_path / "other")
    assert manager.get("PostgreSQL") is None
    args[-1] = str(manager.cluster)
    alias.unlink()
    assert manager.get("PostgreSQL") is None
    alias.write_bytes(exe.read_bytes())
    assert manager.get("PostgreSQL") is None


def test_wrong_program_path_or_creation_time_is_never_owned(tmp_path):
    process = psutil.Process()
    record = native.identity(process)
    assert native.same_process(record).pid == process.pid
    for change in ({"exe": "foreign.exe"}, {"created": record["created"] - 1}, {"args": ["different"]}):
        assert native.same_process({**record, **change}) is None
    manager = native.Supervisor(tmp_path, False)
    manager.owned = {"Storage": record, "API": record}
    assert manager.get("Storage") is None
    assert manager.get("API") is None
    manager.stop()
    assert process.is_running()


def test_low_space_and_version_check(tmp_path, monkeypatch):
    manager = native.Supervisor(tmp_path, False)
    with monkeypatch.context() as patch:
        patch.setattr(native.shutil, "disk_usage", lambda path: SimpleNamespace(free=100))
        with pytest.raises(native.Attention, match="Free"):
            manager.setup()
    manager.cluster.mkdir()
    (manager.cluster / "PG_VERSION").write_text("17")
    with pytest.raises(native.Attention, match="PostgreSQL"):
        manager.setup()


def test_short_download_is_retried_and_verified(tmp_path, monkeypatch):
    archive = tmp_path / "tool.zip"
    payload = b"complete"
    short = io.BytesIO(payload[:3])
    short.headers = {"Content-Length": str(len(payload))}
    responses = iter([short, io.BytesIO(payload)])
    monkeypatch.delenv("SystemRoot", raising=False)
    monkeypatch.setattr(bootstrap_windows.urllib.request, "urlopen", lambda *a, **kw: next(responses))
    package = ("example", "https://invalid.example", bootstrap_windows.hashlib.sha256(payload).hexdigest())
    assert bootstrap_windows.verified(package, archive).read_bytes() == payload
    assert bootstrap_windows.verified(package, archive) == archive
    assert list(tmp_path.iterdir()) == [archive]


def test_windows_retry_still_requires_checksum(tmp_path, monkeypatch):
    archive = tmp_path / "tool.zip"
    archive.write_bytes(b"old")
    curl = tmp_path / "System32/curl.exe"
    curl.parent.mkdir()
    curl.touch()
    env = SimpleNamespace(name="nt", environ={"SystemRoot": str(tmp_path)})
    monkeypatch.setattr(bootstrap_windows, "os", env)
    monkeypatch.setattr(bootstrap_windows.subprocess, "CREATE_NO_WINDOW", 0, raising=False)

    def offline(*args, **kwargs):
        raise TimeoutError()

    def fallback(cmd, **kwargs):
        assert cmd[:2] == [curl, "--disable"]
        assert "--insecure" not in cmd and cmd[cmd.index("--proto-redir") + 1] == "=https"
        cmd[cmd.index("--output") + 1].write_bytes(b"wrong")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(bootstrap_windows.urllib.request, "urlopen", offline)
    monkeypatch.setattr(bootstrap_windows.subprocess, "run", fallback)
    with pytest.raises(ValueError, match="Checksum"):
        bootstrap_windows.verified(("example", "https://invalid.example", "broken"), archive)
    assert archive.read_bytes() == b"old"


def test_bad_download_preserves_last_file(tmp_path, monkeypatch):
    archive = tmp_path / "tool.zip"
    archive.write_bytes(b"old")
    new = tmp_path / "new"
    new.write_bytes(b"incomplete")
    monkeypatch.setattr(bootstrap_windows.urllib.request, "urlopen", lambda *a, **kw: new.open("rb"))
    with pytest.raises(ValueError, match="Checksum"):
        bootstrap_windows.verified(("example", "https://invalid.example", "broken"), archive)
    assert archive.read_bytes() == b"old"
    assert sorted(p.name for p in Path(tmp_path).iterdir()) == ["new", "tool.zip"]


def test_heartbeat_loss_after_renewal(monkeypatch):
    from vmerger import jobs

    monkeypatch.setattr(jobs, "settings", lambda: SimpleNamespace(lease_seconds=3))
    calls = []

    def renew(job):
        calls.append(job["id"])
        if len(calls) > 1:
            raise ConnectionError()
        return True

    monkeypatch.setattr(jobs, "heartbeat", renew)
    with jobs.keep_alive({"id": 1}) as lost:
        assert lost.wait(5)
    assert calls == [1, 1]


@pytest.mark.integration
def test_stop_cancel_fences_running_job(project, monkeypatch, tmp_path):
    from vmerger import jobs
    from vmerger.config import settings
    from vmerger.db import connect, enqueue

    monkeypatch.setattr(settings(), "edit_mode", "cloud_ai")
    with connect() as db:
        enqueue(db, project["id"], "build_project", {}, "control-cancel")
    job = jobs.claim()
    monkeypatch.setenv("VMERGER_RUN_DIR", str(tmp_path))
    (tmp_path / "cancel").touch()
    with connect() as db, pytest.raises(jobs.LeaseLost):
        jobs.fence(db, job)
    jobs.fail(job, jobs.LeaseLost())
    with connect() as db:
        row = db.execute("SELECT status FROM jobs WHERE id=%s", (job["id"],)).fetchone()
        assert row["status"] == "cancelled"
