"""Sign in with ChatGPT for local open-source clients. Only registration IDs survive a restart."""

import hashlib
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse
from uuid import uuid4

import httpx
import jwt
from fastapi import HTTPException

from .config import settings

ISSUER = "https://auth.openai.com"
AUTH = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
JWKS = ISSUER + "/.well-known/jwks.json"
REVOKE = ISSUER + "/api/accounts/oauth/revoke"
RESOURCE = "https://api.openai.com/v1"
FIRST = "dynamic_agent_client"
SCOPE = "chatgpt.tokens.use.direct"
_REGISTRY = threading.Lock()
EXPIRED = "Reconnect your ChatGPT account in AI models."


def supported():
    url = urlparse(settings().app_origin)
    return url.scheme == "http" and url.hostname == "127.0.0.1" and url.path in ("", "/")


def registry_path():
    if run := os.getenv("VMERGER_RUN_DIR"):
        folder = Path(run).parent.parent / "accounts"
    else:
        folder = Path(os.getenv("VMERGER_DESKTOP_DIR", Path.home() / ".config/vmerger")) / "accounts"
    return folder / "registrations.json"


def registrations(*, create=False, new=None):
    """Persist a UUID and public client bindings only. Tokens and personal details stay out."""
    path = registry_path()
    with _REGISTRY:
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data["clients"], dict) or not isinstance(data["host"], str):
                    raise ValueError()
                if not new:
                    return data
            elif not create:
                return {"clients": {}}
            else:
                data = {"host": uuid4().urn, "clients": {}}
            if new:
                client, identity = new
                if data["clients"].setdefault(client, identity) != identity:
                    raise HTTPException(400, "That ChatGPT registration belongs to another account.")
            path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as temp:
                json.dump(data, temp)
            os.replace(temp.name, path)
            return data
        except (OSError, ValueError, KeyError, TypeError):
            raise HTTPException(503, "Cannot open the local ChatGPT account settings.") from None


def authorize(profile):
    if not supported():
        raise HTTPException(400, "Continue with ChatGPT from the local 127.0.0.1 editor.")
    data = registrations(create=True)
    if profile and profile not in data["clients"]:
        raise HTTPException(400, "Select an existing account or add a new one.")
    params = {
        "client_id": profile or FIRST,
        "ext_agent_host_id": data["host"],
        "response_type": "code",
        "scope": "openid profile email offline_access resource.invoke " + SCOPE,
        "resource": RESOURCE,
        "redirect_uri": settings().app_origin.rstrip("/") + "/auth/callback",
        "nonce": secrets.token_urlsafe(32),
    }
    if not profile:
        params["agent_name_hint"] = "VMerger"
    return params


def _post(data):
    try:
        res = httpx.post(
            TOKEN, data={**data, "resource": RESOURCE}, timeout=25, follow_redirects=False, trust_env=False
        )
        res.raise_for_status()
        result = res.json()
        if not isinstance(result, dict):
            raise ValueError()
        if not {SCOPE, "resource.invoke"} <= set(str(result.get("scope", "")).split()):
            raise HTTPException(403, "Enable ChatGPT plan usage during sign-in, or choose an API key.")
        for item in ("access_token", "refresh_token"):
            if not isinstance(result.get(item), str) or not re.fullmatch(r"[!-~]{1,32768}", result[item]):
                raise ValueError()
        if result.get("token_type", "").lower() != "bearer" or int(result["expires_in"]) <= 0:
            raise ValueError()
        return result
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise HTTPException(502, "ChatGPT could not complete authorization. " + EXPIRED) from None


def _identity(result, client_id, nonce):
    try:
        raw = result["id_token"]
        header = jwt.get_unverified_header(raw)
        response = httpx.get(JWKS, timeout=10, trust_env=False, follow_redirects=False)
        response.raise_for_status()
        key = jwt.PyJWKSet.from_dict(response.json())[header["kid"]]
        payload = jwt.decode(
            raw,
            key.key,
            algorithms=["RS256"],
            issuer=ISSUER,
            audience=client_id,
            options={"require": ["iss", "aud", "exp", "sub", "nonce"]},
        )
        if not secrets.compare_digest(payload["nonce"], nonce) or not payload["sub"]:
            raise ValueError()
        return hashlib.sha256(payload["sub"].encode()).hexdigest()
    except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise HTTPException(400, "The ChatGPT account could not be verified. Start sign-in again.") from None


@dataclass(repr=False)
class Session:
    client_id: str
    token: str
    refresh: str
    expires: float
    lock: threading.Lock = field(default_factory=threading.Lock)
    catalog: list = field(default_factory=list)

    def access(self):
        with self.lock:
            if not self.token:
                raise HTTPException(400, EXPIRED)
            if time.monotonic() + 60 >= self.expires:
                result = _post(
                    {
                        "grant_type": "refresh_token",
                        "client_id": self.client_id,
                        "refresh_token": self.refresh,
                    }
                )
                self.token, self.refresh = result["access_token"], result["refresh_token"]
                self.expires = time.monotonic() + int(result["expires_in"])
            return self.token

    def models(self):
        token = self.access()
        try:
            res = httpx.get(
                RESOURCE + "/models",
                headers={"Authorization": "Bearer " + token},
                follow_redirects=False,
                trust_env=False,
                timeout=20,
            )
            res.raise_for_status()
            options = [
                {"id": m["slug"], "name": m["display_name"]}
                for m in res.json()["models"]
                if m.get("visibility") == "list"
                and re.fullmatch(r"[a-zA-Z0-9._:/-]{1,120}", m["slug"])
                and isinstance(m["display_name"], str)
            ]
            if not options:
                raise ValueError()
            self.catalog = options
            return options
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
            raise HTTPException(502, "ChatGPT models unavailable. Refresh the list or reconnect.") from None

    def close(self):
        with self.lock:
            refresh, self.refresh, self.token = self.refresh, "", ""
        if refresh:
            try:
                httpx.post(
                    REVOKE,
                    data={"token": refresh, "token_type_hint": "refresh_token", "client_id": self.client_id},
                    timeout=6,
                    trust_env=False,
                    follow_redirects=False,
                ).raise_for_status()
            except httpx.HTTPError:
                return False
        return True


def exchange(params, code, client_id):
    registered = params["client_id"]
    issued = client_id or registered
    if (
        issued == FIRST
        or not re.fullmatch(r"[a-zA-Z0-9._-]{1,256}", issued)
        or (registered != FIRST and registered != issued)
    ):
        raise HTTPException(400, "ChatGPT registration did not match this sign-in.")
    result = _post(
        {
            "grant_type": "authorization_code",
            "client_id": issued,
            "code": code,
            "code_verifier": params["verifier"],
            "redirect_uri": params["redirect_uri"],
        }
    )
    identity = _identity(result, issued, params["nonce"])
    registrations(create=True, new=(issued, identity))
    return Session(
        issued, result["access_token"], result["refresh_token"], time.monotonic() + int(result["expires_in"])
    )


def _failure(error):
    code = error.get("code") if isinstance(error, dict) else None
    if code in {"subscription_sharing_usage_limit_exceeded", "subscription_sharing_usage_unavailable"}:
        raise HTTPException(429, "ChatGPT plan usage is unavailable or at its limit. Check Manage usage.")
    raise HTTPException(502, "ChatGPT did not complete the draft. Your timeline is unchanged.")


def stream(token, payload):
    """Accept only a completed Responses stream. Never apply partial text or retry usage."""
    try:
        with httpx.stream(
            "POST",
            RESOURCE + "/responses",
            json=payload,
            headers={"Authorization": "Bearer " + token},
            timeout=100,
            follow_redirects=False,
            trust_env=False,
        ) as res:
            if res.status_code in {401, 403}:
                raise HTTPException(400, EXPIRED)
            if res.status_code in {402, 429}:
                _failure({"code": "subscription_sharing_usage_unavailable"})
            if not res.is_success:
                _failure(json.loads(res.read()).get("error"))
            output = ""
            for line in res.iter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:])
                kind = event["type"]
                if kind == "response.output_text.delta":
                    output += event["delta"]
                    if len(output) > 1024 * 1024:
                        break
                elif kind == "response.completed":
                    if event.get("response", {}).get("status", "completed") != "completed":
                        break
                    return output
                elif kind in {"error", "response.failed", "response.incomplete"}:
                    _failure(event.get("response", event).get("error") or event)
    except (ValueError, KeyError, AttributeError, TypeError, httpx.HTTPError):
        pass
    raise HTTPException(502, "ChatGPT stream interrupted. Your timeline is unchanged.")
