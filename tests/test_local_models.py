import hashlib
import io
import time
import zipfile
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from scripts import install_local_ai as installer
from vmerger import local_models
from vmerger.config import Settings, settings


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "edit_mode", "local_edit")
    monkeypatch.setattr(settings(), "local_models_dir", tmp_path / "weights")
    monkeypatch.setattr(Settings, "desktop_run", property(lambda _: tmp_path))
    monkeypatch.setattr(local_models.shutil, "disk_usage", lambda _: SimpleNamespace(free=8 * 1024**3))
    monkeypatch.setattr(installer, "urlopen", lambda *a, **k: pytest.fail("No network in model tests"))
    return local_models.LocalModels()


def finished(manager):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        status = manager.request()
        if not status["running"]:
            return status
        time.sleep(0.01)
    pytest.fail("Installation did not finish")


def test_native_only(monkeypatch, tmp_path):
    monkeypatch.delenv("VMERGER_DESKTOP_MODELS", raising=False)
    monkeypatch.setenv("VMERGER_RUN_DIR", str(tmp_path))
    monkeypatch.setattr(settings(), "edit_mode", "local_edit")
    with pytest.raises(HTTPException) as error:
        local_models.LocalModels().request("install")
    assert error.value.status_code == 404 and not settings().on_device
    assert list(tmp_path.iterdir()) == []


def test_installer_verifies_files_then_reuses_them(desktop, monkeypatch, tmp_path):
    def archive(name):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as out:
            out.writestr("bin/" + name, b"fixture")
        return data.getvalue()

    files = {
        "weights.bin": b"model",
        "whisper.zip": archive("whisper-cli.exe"),
        "llama.zip": archive("llama-server.exe"),
    }
    packages = [(name, name, len(data), hashlib.sha256(data).hexdigest()) for name, data in files.items()]
    monkeypatch.setattr(installer, "PACKAGES", packages)
    monkeypatch.setattr(installer, "DLLS", [])
    monkeypatch.setattr(
        local_models.offline_runtime, "ready", lambda p: (p / "cuda/llama-server.exe").is_file()
    )
    reads = []

    def download(name, timeout):
        reads.append(name)
        if len(reads) == 2:
            return io.BytesIO(b"corrupt")
        return io.BytesIO(files[name])

    monkeypatch.setattr(installer, "urlopen", download)
    assert not desktop.request()["installed"] and not reads
    with pytest.raises(HTTPException, match="Download"):
        desktop.request("enable")
    assert desktop.request("install")["running"]
    assert "verification" in finished(desktop)["error"]
    assert not (tmp_path / "weights/whisper").exists()
    desktop.request("install")
    status = finished(desktop)
    assert status["installed"] and not status["enabled"] and not status["error"]
    assert reads.count("weights.bin") == 1
    assert (tmp_path / "weights/whisper/whisper-cli.exe").read_bytes() == b"fixture"
    assert not desktop.request("install")["running"]


def test_low_space_duplicate_click_cancel_and_shutdown(desktop, monkeypatch, tmp_path):
    with monkeypatch.context() as patch:
        patch.setattr(local_models.shutil, "disk_usage", lambda _: SimpleNamespace(free=42))
        with pytest.raises(HTTPException, match="6 GB"):
            desktop.request("install")

    started, release = Event(), Event()
    calls = []

    def install(folder, progress):
        calls.append(folder)
        progress(1, 4)
        started.set()
        release.wait(5)
        progress(2, 4)
        raise AssertionError("Cancellation was ignored")

    monkeypatch.setattr(installer, "install", install)
    desktop.request("install")
    assert started.wait(2)
    assert desktop.request("install")["percent"] == 25
    assert desktop.request("cancel")["cancelling"]
    release.set()
    assert not finished(desktop)["error"]
    assert len(calls) == 1
    (tmp_path / "drain").touch()
    desktop.request("install")
    assert not finished(desktop)["error"]
    assert not settings().on_device


@pytest.mark.integration
def test_session_switch_checks_install_and_busy_worker(client, desktop, tmp_path, monkeypatch):
    from vmerger import api

    monkeypatch.setattr(api, "local_models", desktop)
    monkeypatch.setattr(local_models.offline_runtime, "ready", lambda _: True)
    endpoint = "/api/local-models"
    assert client.get(endpoint).json()["installed"]
    assert client.post(endpoint, json={"action": "install", "url": "untrusted"}).status_code == 422
    assert client.post(endpoint, json={"action": "enable"}).json()["enabled"]
    assert client.get("/api/config").json()["edit_mode"] == "on_device"
    (tmp_path / "busy").touch()
    assert client.post(endpoint, json={"action": "disable"}).status_code == 409
    assert settings().on_device
    (tmp_path / "busy").unlink()
    assert not client.post(endpoint, json={"action": "disable"}).json()["enabled"]
    assert client.get("/api/config").json()["edit_mode"] == "local_edit"
    assert not (tmp_path / "on-device").exists()
