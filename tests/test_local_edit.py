import json
import math
import socket
from array import array
from uuid import uuid4

import pytest

from vmerger import edits, jobs, media, pipeline, worker
from vmerger.ai_config import public_status
from vmerger.config import settings
from vmerger.contracts import StoryPlan
from vmerger.db import connect, enqueue
from vmerger.providers import ProviderRouter


def example():
    return StoryPlan(
        title="Opening",
        summary="",
        clips=[
            {"asset_id": uuid4(), "start": 1, "end": 4},
            {"asset_id": uuid4(), "start": 2, "end": 6},
            {"asset_id": uuid4(), "start": 0, "end": 3},
        ],
    )


def test_partial_clip_and_sound_lock():
    a = example()
    b = a.model_copy(deep=True)
    b.clips[1].end = 4
    edits.protect(a, b, 5)
    b.clips[1].effect = "fade"
    with pytest.raises(edits.Conflict):
        edits.protect(a, b, 5)
    b.clips[1].effect = "none"
    b.clips[1].start = 1
    with pytest.raises(edits.Conflict):
        edits.protect(a, b, 5)
    b = a.model_copy(deep=True)
    b.music_asset_id = uuid4()
    with pytest.raises(edits.Conflict):
        edits.protect(a, b, 5)
    a.music_asset_id = b.music_asset_id
    b.music_gain = 0.19
    with pytest.raises(edits.Conflict):
        edits.protect(a, b, 5)
    with pytest.raises(edits.Conflict):
        edits.protect(a, b, 11)


def test_targeted_change():
    text = "Оставь первые пять секунд как есть, замени финальный кадр на вид с крыши и убери эффект в конце"
    assert edits.requested_lock(text) == 5
    with pytest.raises(jobs.EditError, match="No rooftop"):
        edits.roof_scenes(text, [])
    a = example()
    b = a.model_copy(deep=True)
    b.clips[-1].asset_id = uuid4()
    scenes = edits.roof_scenes(
        text,
        [{"description": "Rooftop view", "start_us": 0, "end_us": 4000000, "asset_id": b.clips[-1].asset_id}],
    )
    edits.validate_revision(a, b, 5, scenes, text)
    with pytest.raises(jobs.EditError):
        edits.validate_revision(a, a, 5, scenes, text)
    b.clips[-1].effect = "warm"
    with pytest.raises(jobs.EditError):
        edits.validate_revision(a, b, 5, scenes, text)


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("keep the first 12 seconds", 12),
        ("Оставь первые 7,5 секунд", 7.5),
        ("сохрани первые 2 сек.", 2),
        ("first five seconds", 5),
        ("first 5 shots", 0),
        ("первые 5 сцен", 0),
        ("first 15s", 15),
    ],
)
def test_requested_opening(text, amount):
    assert edits.requested_lock(text) == amount


def test_local_ai_rejects_external_backup(monkeypatch, tmp_path):
    p = tmp_path / "ai.toml"
    local = """[providers.inside]
adapter="openai_compatible"
base_url="http://127.0.0.1:8081/v1"
allow_no_key=true
api_key_env="VMERGER_FAKE_KEY"
[default]
provider="inside"
model="local"
[routes.embedding]
provider="inside"
model="embed"
"""
    p.write_text(local)
    monkeypatch.setattr(settings(), "ai_config_file", p)
    monkeypatch.setattr(settings(), "edit_mode", "local_ai")
    assert public_status()["ai_available"]
    p.write_text(
        local
        + """[providers.outside]
adapter="gemini"
api_key_env="GEMINI_API_KEY"
[[fallbacks.editor]]
provider="outside"
model="external"
"""
    )
    assert not public_status()["ai_available"]
    with pytest.raises(ValueError, match="loopback"):
        ProviderRouter({})


def decoded(path):
    probe = json.loads(
        media.run(
            [settings().ffprobe_bin, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]
        )
    )
    video, audio = probe["streams"][:2]
    assert (video["codec_name"], video["width"], video["height"], video["r_frame_rate"]) == (
        "h264",
        1280,
        720,
        "30/1",
    )
    assert audio["codec_name"] == "aac" and abs(float(probe["format"]["duration"]) - 8) < 0.25
    base = media.command() + ["-xerror", "-i", str(path)]
    rgb = media.run(base + ["-vf", "fps=30,scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
    sound = array("h", media.run(base + ["-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"]))
    return rgb, sound


def check_signals(rgb, sound, ending, tone):
    for middle, color, hz in [(1, (255, 0, 0), 220), (3.5, (0, 255, 0), 0), (6.5, ending, tone)]:
        pos = int(middle * 90)
        assert max(abs(x - y) for x, y in zip(rgb[pos : pos + 3], color, strict=True)) < 10
        window = sound[int(middle * 8000) - 2000 : int(middle * 8000) + 2000]
        if hz:
            assert max(window) > 1200
            crossings = sum(a <= 0 < b for a, b in zip(window, window[1:]))
            assert abs(crossings * 2 - hz) < 6
        else:
            assert max(map(abs, window)) < 10


@pytest.mark.integration
def test_offline_sample_versions(client, monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-external-no-network")
    monkeypatch.setattr(settings(), "edit_mode", "local_edit")
    from urllib.parse import urlparse

    # In Compose, allow only the addresses resolved for the configured DB and store.
    allowed = {"127.0.0.1", "::1"}
    for url in (settings().s3_endpoint, settings().database_url):
        host = urlparse(url).hostname
        allowed.add(host)
        allowed.update(item[4][0] for item in socket.getaddrinfo(host, None))
    connect_socket = socket.socket.connect

    def guard(sock, address):
        if isinstance(address, tuple):
            assert address[0] in allowed
        return connect_socket(sock, address)

    monkeypatch.setattr(socket.socket, "connect", guard)
    assert not public_status()["ai_available"]
    with pytest.raises(ValueError, match="disabled"):
        ProviderRouter({})
    project = client.post("/api/sample").json()
    api = f"/api/projects/{project['id']}"
    a, b, c, d = project["settings"]["sample"]
    excerpt = {"clips": [{"asset_id": k, "start": 0, "end": 3} for k in (a, b)]}
    preview = client.post(api + "/cut-preview", json=excerpt)
    assert preview.status_code == 200 and preview.headers["content-type"] == "video/mp4"
    output = tmp_path / "join.mp4"
    output.write_bytes(preview.content)
    assert abs(media.probe(output, export=True)["duration_us"] - 6000000) < 100000
    excerpt["clips"][0]["end"] = 4
    assert client.post(api + "/cut-preview", json=excerpt).status_code == 422
    excerpt["clips"][0].update(asset_id=str(uuid4()), end=3)
    assert client.post(api + "/cut-preview", json=excerpt).status_code == 422
    snapshot = client.get(api).json()
    assert len(snapshot["assets"]) == 4 and not snapshot["jobs"] and not snapshot["edit_versions"]
    assert client.post(api + "/analyze").status_code == 503
    assert client.post(api + "/embeddings/reindex").status_code == 503
    assert client.get(api + "/search?q=foo&semantic=true").status_code == 503
    assert (
        client.post(api + "/messages", json={"text": "demo", "request_id": str(uuid4())}).status_code == 503
    )
    with connect() as conn:
        old = [
            enqueue(conn, project["id"], kind, {}, str(uuid4()), queue)
            for queue, kind in [
                ("ai", "apply_message"),
                ("io", "analyze_asset"),
                ("render", "reindex_embeddings"),
            ]
        ]
    assert not jobs.claim()
    with pytest.raises(jobs.EditError):
        pipeline.process(old[0])
    plan = {
        "title": "Sample",
        "summary": "",
        "clips": [{"asset_id": k, "start": 0, "end": t} for k, t in [(a, 2), (b, 3), (c, 3)]],
    }
    command = {"plan": plan, "request_id": str(uuid4())}

    def send(code=202):
        reply = client.post(api + "/cuts", json=command)
        assert reply.status_code == code, reply.text
        return reply.json()

    plan["clips"][2]["end"] = 5
    send(422)
    plan["clips"][2]["end"] = 3
    first = send()
    assert send() == first

    def play(version):
        assert worker.run_once()
        data = client.get(api).json()
        render = next((r for r in data["renders"] if r["version_id"] == version["version_id"]), None)
        assert render, data["jobs"]
        output = tmp_path / (version["version_id"] + ".mp4")
        output.write_bytes(client.get(api + "/objects/" + render["storage_object_id"]).content)
        return decoded(output)

    rgb1, sound1 = play(first)
    check_signals(rgb1, sound1, (0, 0, 255), 880)
    assert send() == first
    plan["clips"][1]["asset_id"] = d
    send(409)
    command.update(
        request_id=str(uuid4()),
        story_id=first["story_id"],
        parent_version_id=first["version_id"],
        protect_seconds=5,
    )
    assert "first 5" in send(409)["detail"]
    assert len(client.get(api).json()["edit_versions"]) == 1
    plan["clips"][1]["asset_id"] = b
    plan["clips"][2]["asset_id"] = d
    second = send()
    rgb2, sound2 = play(second)
    check_signals(rgb2, sound2, (255, 255, 0), 440)
    assert max(abs(x - y) for x, y in zip(rgb1[:450], rgb2[:450], strict=True)) <= 5
    assert (
        math.sqrt(sum((x - y) ** 2 for x, y in zip(sound1[:40000], sound2[:40000], strict=True)) / 40000) < 40
    )
    command["request_id"] = str(uuid4())
    send(409)
    snapshot = client.get(api).json()
    assert snapshot["stories"][0]["current_version_id"] == second["version_id"]
    assert len(snapshot["edit_versions"]) == 2 and len(snapshot["renders"]) == 2
    assert "Clip 3 · replaced" in snapshot["edit_versions"][-1]["change_summary"]
    assert not snapshot["ai_calls"]
    for job in old:
        assert client.post(api + f"/jobs/{job['id']}/cancel").status_code == 200


@pytest.mark.integration
def test_manual_idempotency_cancel_retry_and_failed_revision(client, project, videos, monkeypatch):
    monkeypatch.setattr(settings(), "edit_mode", "local_edit")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    api = f"/api/projects/{project['id']}"
    asset = client.post(api + "/assets?name=video.mp4", content=videos[0][0].read_bytes()).json()
    assert not client.get(api).json()["jobs"]
    body = {
        "plan": {"title": "Manual", "summary": "", "clips": [{"asset_id": asset["id"], "start": 0, "end": 1}]}
    }

    def cut():
        response = client.post(api + "/cuts", json={**body, "request_id": str(uuid4())})
        assert response.status_code == 202, response.text
        return response.json()

    first = cut()
    assert client.post(api + f"/jobs/{first['job_id']}/cancel").status_code == 200
    body["story_id"] = first["story_id"]
    second = cut()
    assert worker.run_once()
    body["parent_version_id"] = second["version_id"]
    cut()
    monkeypatch.setattr(media, "render", lambda *a: (_ for _ in ()).throw(ValueError("private file")))
    assert worker.run_once()
    snapshot = client.get(api).json()
    assert snapshot["stories"][0]["current_version_id"] == second["version_id"]
    assert snapshot["stories"][0]["status"] == "ready"
    assert "private file" not in str(snapshot)
    assert len(snapshot["renders"]) == 1
