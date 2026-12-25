import os
import sys
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from scripts import editor_window
from vmerger import desktop


@pytest.mark.parametrize("cloud", [False, True])
def test_compose_launcher(monkeypatch, cloud):
    from scripts import desktop as launcher

    origin = "http://127.0.0.1:8000"
    monkeypatch.setattr(launcher, "configure", lambda: {"APP_ORIGIN": origin})
    client = Mock()
    from contextlib import nullcontext

    client.open.return_value = nullcontext(Mock(status=200))
    monkeypatch.setattr(launcher, "build_opener", lambda *a: client)
    ticket = "w" * 43
    compose = Mock(side_effect=[None, ticket + "\n"])
    monkeypatch.setattr(launcher, "compose", compose)
    opened = Mock(return_value=True)
    monkeypatch.setattr(launcher, "open_editor", opened)
    monkeypatch.setattr(sys, "argv", ["desktop.py", "--browser"] + (["--cloud-drafts"] if cloud else []))
    launcher.main()
    assert ("deploy/compose.drafts.yaml" in compose.call_args_list[0].args) == cloud
    assert compose.call_args_list[1].args == ("exec", "-T", "api", "python", "-m", "vmerger.desktop")
    opened.assert_called_once_with(origin, ticket, browser=True)


@pytest.mark.integration
def test_camera_poster(client, project, tmp_path):
    from vmerger import media

    data = tmp_path / "clip.mts"
    media.run(
        media.command()
        + ["-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=1", "-c:v", "libx264", "-f", "mpegts", str(data)]
    )
    path = f"/api/projects/{project['id']}"
    assert client.post(path + "/assets?name=camera.MTS", content=data.read_bytes()).status_code == 201
    card = next(p for p in client.get("/api/projects").json() if p["id"] == project["id"])
    assert card["camera_id"]
    result = client.get(path + "/poster/" + card["camera_id"])
    assert result.status_code == 200 and result.content.startswith(b"\xff\xd8")
    client.delete("/api/session")
    assert client.get(path + "/poster/" + card["camera_id"]).status_code == 401


@pytest.mark.integration
def test_project_card_source_count(client, project, videos):
    path = f"/api/projects/{project['id']}"
    assert client.post(path + "/assets?name=video.mp4", content=videos[0][0].read_bytes()).status_code == 201
    card = next(p for p in client.get("/api/projects").json() if p["id"] == project["id"])
    assert card["video_count"] == 1 and card["footage_us"] == 2_000_000 and card["cover_id"]
    assert not card["last_job_status"] and card["export_us"] is None


def test_single_use_and_expiry(monkeypatch, tmp_path):
    monkeypatch.setenv("VMERGER_RUN_DIR", str(tmp_path))
    folder = tmp_path / "handoff"
    ticket = desktop.issue(folder)
    assert not desktop.consume("x" * 43)
    assert not desktop.consume("../" + ticket)
    with ThreadPoolExecutor(5) as pool:
        assert sum(pool.map(desktop.consume, [ticket] * 5)) == 1
    old = desktop.issue(folder)
    os.utime(next(folder.iterdir()), (1, 1))
    assert not desktop.consume(old)
    stale = desktop.issue(folder)
    os.utime(next(folder.iterdir()), (1, 1))
    fresh = desktop.issue(folder)
    assert desktop.consume(fresh) and not desktop.consume(stale)
    assert not list(folder.iterdir())


def test_no_automatic_access_for_server(monkeypatch):
    monkeypatch.delenv("VMERGER_RUN_DIR", raising=False)
    monkeypatch.delenv("VMERGER_DESKTOP_DIR", raising=False)
    assert not desktop.consume("x" * 43)


@pytest.mark.parametrize(
    "handler, first",
    [("chromehtml", "chrome.exe"), ("msedgehtm", "msedge.exe"), ("", "msedge.exe")],
)
def test_windows_app_browser_preference(monkeypatch, tmp_path, handler, first):
    # Edge is often in Program Files (x86), while Chrome lives in Program Files.
    monkeypatch.setattr(editor_window, "_windows_http_handler", lambda: handler)
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "x86"))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "x64"))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with monkeypatch.context() as platform:
        platform.setattr(sys, "platform", "win32")
        candidates = list(editor_window.browsers())
    installed = {
        tmp_path / "x86/Microsoft/Edge/Application/msedge.exe",
        tmp_path / "x64/Google/Chrome/Application/chrome.exe",
    }
    matches = [path for path in candidates if path in installed]
    assert matches[0].name == first
    assert set(matches) == installed


def test_open_window_or_browser(tmp_path, monkeypatch):
    exe = tmp_path / "browser"
    exe.touch()
    spawn = Mock()
    web = Mock(return_value=True)
    monkeypatch.setattr(editor_window, "browsers", lambda: [exe])
    monkeypatch.setattr(editor_window.subprocess, "Popen", spawn)
    monkeypatch.setattr(editor_window.webbrowser, "open", web)
    origin = "http://127.0.0.1:8000"
    assert editor_window.open_editor(origin, "once")
    assert spawn.call_args.args[0] == [str(exe), "--app=" + origin + "/#launch=once"]
    web.assert_not_called()
    spawn.side_effect = OSError()
    assert editor_window.open_editor(origin, "next")
    web.assert_called_once_with(origin + "/#launch=next")
    assert editor_window.open_editor(origin, "other", browser=True)
    assert spawn.call_count == 2
    assert editor_window.open_editor(origin, "models-ticket", browser=True, models=True)
    web.assert_called_with(origin + "/#launch=models-ticket&models=1")


@pytest.mark.integration
def test_desktop_session(client, monkeypatch, tmp_path):
    monkeypatch.setenv("VMERGER_RUN_DIR", str(tmp_path))
    client.delete("/api/session")
    assert client.get("/api/projects").status_code == 401
    ticket = desktop.issue(tmp_path / "handoff")
    path = "/api/session/desktop"
    body = {"token": ticket}
    assert client.post(path, json=body, headers={"origin": "http://not-local.invalid"}).status_code == 403
    response = client.post(path, json=body)
    assert response.status_code == 200 and "httponly" in response.headers["set-cookie"].lower()
    assert ticket not in response.text
    assert client.get("/api/projects").status_code == 200
    assert client.post(path, json=body).status_code == 401
    client.delete("/api/session")
    assert client.get("/api/projects").status_code == 401
    result = client.post(path, json={"token": "sensitive", "unused": 123})
    assert result.status_code == 422 and "sensitive" not in result.text
