import base64
import hashlib
import json
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from vmerger import accounts, drafts
from vmerger.config import settings

ID = uuid4()
ASSETS = {
    str(ID): {
        "kind": "video",
        "duration_us": 4_000_000,
        "original_name": "private/test.mov",
        "object_key": "unsafe",
    }
}
BODY = dict(
    provider="openai",
    model="model-id",
    key="fixture",
    notes="Start outside",
    seconds=3,
    sources=[str(ID)],
    frames=False,
    filenames=False,
    confirmed=True,
)
TEXT = '{"clips":[{"source":1,"start":1,"end":3}]}'


def response(payload):
    return httpx.Response(200, json=payload, request=httpx.Request("POST", "https://example.invalid"))


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(drafts, "settings", lambda: type("Config", (), {"max_output_seconds": 900})())
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: pytest.fail("Unexpected outbound request"))


@pytest.mark.parametrize("provider", list(drafts.ENDPOINTS))
def test_text_provider_protocols(offline, monkeypatch, provider):
    def post(url, **args):
        assert url == drafts.ENDPOINTS[provider] and args["follow_redirects"] is False
        assert args["headers"]["Authorization"] == "Bearer fixture"
        body = args["json"]
        text = json.dumps(body)
        for hidden in ("test.mov", "unsafe", "private", str(ID), "fixture"):
            assert hidden not in text
        if provider in drafts.RESPONSES:
            assert "input" in body
            return response(
                {"output": [{"type": "message", "content": [{"type": "output_text", "text": TEXT}]}]}
            )
        assert "messages" in body
        return response({"choices": [{"finish_reason": "stop", "message": {"content": TEXT}}]})

    monkeypatch.setattr(httpx, "post", post)
    result = drafts.build(drafts.RequestDraft(**(BODY | {"provider": provider})), ASSETS, "")
    assert result["seconds"] == 2
    assert result["clips"][0].asset_id == ID


@pytest.mark.parametrize(
    "update",
    [
        {"provider": "other"},
        {"sources": [str(uuid4())]},
        {"sources": [str(ID)] * 2},
        {"key": " "},
        {"account": True},
        {"provider": "deepseek", "frames": True},
        {"confirmed": False},
        {"seconds": 901},
    ],
)
def test_bad_request_stays_local(offline, update):
    with pytest.raises(HTTPException) as e:
        drafts.build(drafts.RequestDraft(**(BODY | update)), ASSETS, "")
    assert e.value.status_code == 422


@pytest.mark.parametrize("code", [401, 403, 429, 500, 200, 302])
def test_cloud_errors_are_sanitized(offline, monkeypatch, code):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(code, text="sensitive data"))
    with pytest.raises(HTTPException) as e:
        drafts.build(drafts.RequestDraft(**BODY), ASSETS, "")
    assert "sensitive" not in e.value.detail
    assert e.value.status_code in {400, 429, 502}


def test_frame_opt_in_checks_ranges(offline, monkeypatch):
    monkeypatch.setattr(drafts.storage, "download", lambda key, path: path.write_bytes(b"private"))
    monkeypatch.setattr(drafts.media, "sample_frames", lambda *a: [(1, b"image1"), (3, b"image2")])

    def post(url, **kw):
        payload = json.dumps(kw["json"])
        assert "test.mov" in payload and "private" not in payload and payload.count("data:image/jpeg") == 2
        return response(
            {
                "choices": [
                    {"finish_reason": "stop", "message": {"content": TEXT.replace('"end":3', '"end":8')}}
                ]
            }
        )

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(HTTPException, match="available footage"):
        drafts.build(drafts.RequestDraft(**(BODY | {"frames": True, "filenames": True})), ASSETS, "")


@pytest.mark.integration
def test_cloud_login_and_draft(client, project, monkeypatch, videos):
    monkeypatch.setattr(settings(), "edit_mode", "local_edit")
    assert client.post("/api/cloud/connect").status_code == 403
    monkeypatch.setattr(settings(), "edit_mode", "cloud_drafts")
    path = f"/api/projects/{project['id']}"
    asset = client.post(path + "/assets?name=example.mp4", content=videos[0][0].read_bytes()).json()
    assert not client.get(path).json()["jobs"]
    start = client.post("/api/cloud/connect")
    params = parse_qs(urlsplit(start.json()["url"]).query)
    params2 = {"state": params["state"][0], "code": "test"}
    assert "code_verifier" not in params
    assert client.post("/api/cloud/complete", json=params2 | {"state": "wrong"}).status_code == 400

    def post(url, **kw):
        if url.endswith("/auth/keys"):
            verifier = kw["json"]["code_verifier"]
            digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            assert digest == params["code_challenge"][0]
            return response({"key": "account-secret"})
        assert url == drafts.ENDPOINTS["openrouter"]
        assert kw["headers"]["Authorization"] == "Bearer account-secret"
        return response(
            {
                "choices": [
                    {"finish_reason": "stop", "message": {"content": TEXT.replace('"end":3', '"end":2')}}
                ]
            }
        )

    monkeypatch.setattr(httpx, "post", post)
    result = client.post("/api/cloud/complete", json=params2)
    assert result.json() == {"connected": True} and "account-secret" not in str(result.headers)
    assert client.post("/api/cloud/complete", json=params2).status_code == 400
    request = BODY | dict(provider="openrouter", key="", account=True, sources=[asset["id"]])
    assert client.post(path + "/cloud-draft", json=request).json()["seconds"] == 1
    assert client.get(path).json()["edit_versions"] == []
    assert "account-secret" not in client.get("/api/config").text
    assert client.delete("/api/cloud/account").json() == {"connected": False}
    assert client.post(path + "/cloud-draft", json=request).status_code == 422
    assert not accounts._connected
