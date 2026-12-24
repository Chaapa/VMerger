"""Local sign-in and explicitly selected provider requests. Never contact an external service here."""

import json
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException, Response

from vmerger import accounts, chatgpt, drafts
from vmerger.config import settings

ORIGIN = "http://127.0.0.1:8055"
TEXT = '{"clips":[{"source":1,"start":0,"end":1}]}'


def response(payload):
    return httpx.Response(200, json=payload, request=httpx.Request("GET", "https://example.invalid"))


@pytest.fixture
def auth(monkeypatch, tmp_path):
    monkeypatch.setattr(accounts, "_connected", {})
    monkeypatch.setattr(chatgpt, "registry_path", lambda: tmp_path / "db" / "registrations.json")
    cfg = SimpleNamespace(app_origin=ORIGIN, cookie_secure=False, max_output_seconds=900)
    for module in (chatgpt, accounts, drafts):
        monkeypatch.setattr(module, "settings", lambda: cfg)
    for name in ("get", "post", "stream"):
        monkeypatch.setattr(httpx, name, lambda *a, **k: pytest.fail("Unexpected network access"))
    req = SimpleNamespace(cookies={})
    res = Response()
    flow = accounts.start(req, res, "chatgpt")
    req.cookies[accounts.COOKIE] = next(iter(accounts._connected))
    qs = {k: v[0] for k, v in parse_qs(urlsplit(flow["url"]).query).items()}
    assert qs["client_id"] == chatgpt.FIRST and qs["agent_name_hint"] == "VMerger"
    assert qs["redirect_uri"] == ORIGIN + "/auth/callback"
    assert qs["ext_agent_host_id"].startswith("urn:uuid:")
    assert qs["code_challenge_method"] == "S256" and "verifier" not in qs
    return req, res, qs


def fake_oauth(monkeypatch, qs, **override):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    claims = {
        "iss": chatgpt.ISSUER,
        "exp": int(time.time()) + 600,
        "aud": "client_a",
        "sub": "example",
        "nonce": qs["nonce"],
    } | override
    token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "one"})

    def get(url, **kwargs):
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        if url == chatgpt.JWKS:
            return response({"keys": [{**pub, "kid": "one", "alg": "RS256"}]})
        assert url == chatgpt.RESOURCE + "/models"
        assert kwargs["headers"]["Authorization"] == "Bearer session-access"
        return response(
            {
                "models": [
                    {"visibility": "hide"},
                    {"slug": "good", "display_name": "Good", "visibility": "list"},
                ]
            }
        )

    def post(url, **kwargs):
        assert url == chatgpt.TOKEN and not kwargs["trust_env"] and not kwargs["follow_redirects"]
        data = kwargs["data"]
        assert data["client_id"] == "client_a" and data["resource"] == chatgpt.RESOURCE
        assert data["redirect_uri"] == qs["redirect_uri"] and data["code_verifier"]
        return response(
            {
                "access_token": "session-access",
                "refresh_token": "session-refresh",
                "token_type": "Bearer",
                "scope": qs["scope"],
                "expires_in": 3600,
                "id_token": token,
            }
        )

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx, "get", get)


def test_openai_login_stream_and_sign_out(auth, monkeypatch):
    req, res, qs = auth
    fake_oauth(monkeypatch, qs)
    body = accounts.Exchange(code="short", client_id="client_a", state=qs["state"])
    assert accounts.complete(body, req, res) == {"connected": True}
    with pytest.raises(HTTPException):
        accounts.complete(body, req, res)
    config = accounts.status(req)
    assert config["chatgpt"] and config["client"] == "client_a"
    saved = chatgpt.registry_path().read_text()
    assert "session-" not in saved and "example" not in saved
    assert "session-" not in str(config)
    assert accounts.gpt_session(req).models() == [{"id": "good", "name": "Good"}]
    src = uuid4()
    request = drafts.RequestDraft(
        provider="chatgpt",
        model="good",
        profile="client_a",
        account=True,
        sources=[src],
        notes="Open",
        seconds=3,
        frames=False,
        filenames=False,
        confirmed=True,
    )
    assets = {str(src): {"kind": "video", "duration_us": 3000000}}

    def stream(method, url, **kw):
        assert url == chatgpt.RESOURCE + "/responses" and method == "POST"
        assert kw["headers"] == {"Authorization": "Bearer session-access"}
        payload = kw["json"]
        assert payload["stream"] is True and payload["store"] is False
        assert set(payload) == {"input", "stream", "store", "model"}
        return events([{"type": "response.output_text.delta", "delta": TEXT}, {"type": "response.completed"}])

    monkeypatch.setattr(httpx, "stream", stream)
    assert drafts.build(request, assets, accounts.credential(req, request))["seconds"] == 1
    with pytest.raises(HTTPException):
        accounts.credential(req, request.model_copy(update={"model": "other"}))
    calls = []

    def revoke(url, **kw):
        calls.append((url, kw["data"]["token"]))
        return response({})

    monkeypatch.setattr(httpx, "post", revoke)
    assert accounts.disconnect(req, res, "chatgpt")
    assert calls == [(chatgpt.REVOKE, "session-refresh")]
    url = accounts.start(req, res, "chatgpt", "client_a")["url"]
    assert "agent_name_hint" not in url and "client_id=client_a" in url
    assert parse_qs(urlsplit(url).query)["ext_agent_host_id"] == [qs["ext_agent_host_id"]]


@pytest.mark.parametrize("override", [{"exp": 1}, {"nonce": "bad"}, {"aud": "alien"}, {"iss": "unknown"}])
def test_bad_identity(auth, monkeypatch, override):
    req, res, qs = auth
    fake_oauth(monkeypatch, qs, **override)
    with pytest.raises(HTTPException, match="verified"):
        accounts.complete(accounts.Exchange(code="short", client_id="client_a", state=qs["state"]), req, res)
    assert not accounts.status(req)["chatgpt"]


def test_reject_cancelled_or_mismatched_login(auth):
    req, res, qs = auth
    for extra in ({"state": "wrong"}, {"state": qs["state"], "denied": True}):
        with pytest.raises(HTTPException):
            accounts.complete(accounts.Exchange(code="code", client_id="a", **extra), req, res)
    assert not accounts.status(req)["chatgpt"]
    with pytest.raises(HTTPException):
        chatgpt.exchange({"client_id": "a"}, "code", "b")


def test_refresh_rotates_credentials(auth, monkeypatch):
    g = chatgpt.Session("a", "old", "refresh1", 0)

    def refresh(url, **kw):
        assert url == chatgpt.TOKEN and kw["data"]["refresh_token"] == "refresh1"
        return response(
            {
                "access_token": "new",
                "refresh_token": "new2",
                "token_type": "Bearer",
                "expires_in": 600,
                "scope": "resource.invoke " + chatgpt.SCOPE,
            }
        )

    monkeypatch.setattr(httpx, "post", refresh)
    assert g.access() == g.access() == "new" and g.refresh == "new2"


def test_invalid_scope(auth, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: response({"scope": "openid"}))
    with pytest.raises(HTTPException, match="plan usage"):
        chatgpt.Session("a", "old", "refresh1", 0).access()


def events(rows):
    from contextlib import nullcontext

    return nullcontext(httpx.Response(200, text="".join("data: " + json.dumps(row) + "\n\n" for row in rows)))


@pytest.mark.parametrize(
    "last,status",
    [
        ({"type": "response.incomplete"}, 502),
        (
            {
                "type": "response.failed",
                "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}},
            },
            429,
        ),
        ({"type": "error"}, 502),
        ({"type": "unknown"}, 502),
    ],
)
def test_no_partial_output(auth, monkeypatch, last, status):
    monkeypatch.setattr(
        httpx, "stream", lambda *a, **k: events([{"type": "response.output_text.delta", "delta": TEXT}, last])
    )
    with pytest.raises(HTTPException) as e:
        chatgpt.stream("session", {})
    assert e.value.status_code == status


@pytest.mark.integration
def test_desktop_cloud_requires_opt_in_and_isolates_keys(client, project, monkeypatch, videos, tmp_path):
    monkeypatch.setattr(settings(), "edit_mode", "on_device")
    monkeypatch.setattr(chatgpt, "registry_path", lambda: tmp_path / "registry.json")
    monkeypatch.setattr(accounts, "_connected", {})
    path = f"/api/projects/{project['id']}"
    asset = client.post(path + "/assets?name=example.mp4", content=videos[0][0].read_bytes()).json()
    assert not client.get("/api/config").json()["cloud_enabled"]
    key = {"provider": "claude", "key": "demo-key-only"}
    assert client.post("/api/cloud/key", json=key).status_code == 403
    assert client.post("/api/cloud/enable").is_success
    assert client.post("/api/cloud/key", json=key).is_success
    result = client.get("/api/cloud/account")
    assert result.json()["keys"] == ["claude"] and key["key"] not in result.text
    request = dict(
        model="good",
        provider="gemini",
        saved=True,
        notes="Make a cut",
        seconds=2,
        sources=[asset["id"]],
        confirmed=True,
        frames=False,
        filenames=False,
    )
    assert client.post(path + "/cloud-draft", json=request).status_code == 422
    request["provider"] = "claude"

    def post(url, **kw):
        assert url == drafts.ENDPOINTS["claude"]
        assert kw["headers"]["Authorization"] == "Bearer demo-key-only"
        return response({"choices": [{"finish_reason": "stop", "message": {"content": TEXT}}]})

    monkeypatch.setattr(httpx, "post", post)
    assert client.post(path + "/cloud-draft", json=request).json()["seconds"] == 1
    assert client.delete("/api/cloud/account?target=key-claude").is_success
    assert client.post(path + "/cloud-draft", json=request).status_code == 422
    assert client.delete("/api/cloud/account").is_success
    assert client.post(path + "/cloud-draft", json=request).status_code == 403
