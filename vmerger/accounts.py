"""Per-browser cloud access. Provider tokens are kept only in the local API process."""

import base64
import hashlib
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import HTTPException
from pydantic import Field, SecretStr

from . import chatgpt, drafts
from .config import settings
from .contracts import StrictModel

COOKIE = "vmerger_connection"
_LOCK = threading.Lock()
_connected = {}


@dataclass(repr=False)
class Browser:
    expires: float
    timer: threading.Timer | None = None
    pending: dict = field(default_factory=dict)
    keys: dict = field(default_factory=dict)
    router: str = ""
    gpt: chatgpt.Session | None = None


class Exchange(StrictModel):
    code: str = Field(default="", max_length=4096)
    state: str = Field(min_length=1, max_length=128)
    client_id: str = Field(default="", max_length=256)
    denied: bool = Field(default=False, strict=True)


class StoreKey(StrictModel):
    provider: str
    key: SecretStr


def optional():
    origin = urlparse(settings().app_origin)
    return (
        settings().edit_mode in {"local_edit", "on_device", "local_ai"}
        and origin.scheme == "http"
        and origin.hostname in {"localhost", "127.0.0.1"}
    )


def _expire(sid):
    with _LOCK:
        browser = _connected.pop(sid, None)
    if browser and browser.gpt:
        browser.gpt.close()


def session(request, response=None):
    sid = request.cookies.get(COOKIE)
    with _LOCK:
        now = time.monotonic()
        for expired in [k for k, v in _connected.items() if v.expires <= now]:
            del _connected[expired]
        if sid in _connected:
            return _connected[sid]
        if response is None:
            return None
        if len(_connected) >= 64:
            raise HTTPException(429, "Too many active connections. Try again later.")
        sid = secrets.token_urlsafe(32)
        _connected[sid] = Browser(now + 3600)
        cleanup = threading.Timer(3600, _expire, args=(sid,))
        _connected[sid].timer = cleanup
        cleanup.daemon = True
        cleanup.start()
        response.set_cookie(
            COOKIE, sid, max_age=3600, httponly=True, secure=settings().cookie_secure, samesite="strict"
        )
        return _connected[sid]


def status(request):
    browser = session(request)
    profiles = []
    if chatgpt.supported():
        profiles = list(chatgpt.registrations()["clients"])
    gpt = browser.gpt if browser else None
    return {
        "connected": bool(browser and browser.router),
        "chatgpt": bool(gpt),
        "client": gpt.client_id if gpt else "",
        "can_sign_in": chatgpt.supported(),
        "profiles": profiles,
        "keys": list(browser.keys) if browser else [],
    }


def save_key(body, request, response):
    key = body.key.get_secret_value().strip()
    if body.provider not in drafts.ENDPOINTS or not re.fullmatch(r"[!-~]{1,4096}", key):
        raise HTTPException(422, "Enter a valid API key for the selected provider.")
    session(request, response).keys[body.provider] = key
    return {"stored": True}


def disconnect(request, response, target="all"):
    browser = session(request)
    previous = None
    with _LOCK:
        if target == "all":
            _connected.pop(request.cookies.get(COOKIE), None)
            response.delete_cookie(COOKIE)
        if browser:
            if target == "all" or target in {"pending", browser.pending.get("provider")}:
                browser.pending = {}
            if target in {"all", "chatgpt"}:
                previous, browser.gpt = browser.gpt, None
            if target in {"all", "openrouter"}:
                browser.router = ""
            if target == "all":
                if browser.timer:
                    browser.timer.cancel()
                browser.keys.clear()
            elif target.startswith("key-"):
                browser.keys.pop(target[4:], None)
    if previous:
        return previous.close()
    return True


def start(request, response, provider: Literal["chatgpt", "openrouter"] = "openrouter", profile=""):
    origin = settings().app_origin
    if not (
        urlparse(origin).scheme == "https"
        or (urlparse(origin).scheme == "http" and urlparse(origin).hostname in {"localhost", "127.0.0.1"})
    ):
        raise HTTPException(400, "Sign-in requires a local workspace or HTTPS.")
    auth = "https://openrouter.ai/auth"
    params = {"callback_url": origin.rstrip("/") + "/", "key_label": "VMerger"}
    if provider == "chatgpt":
        auth, params = chatgpt.AUTH, chatgpt.authorize(profile)
    browser = session(request, response)
    verifier = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params.update(state=secrets.token_urlsafe(32), code_challenge=challenge, code_challenge_method="S256")
    with _LOCK:
        browser.pending = {
            **params,
            "expires": time.monotonic() + 600,
            "provider": provider,
            "verifier": verifier,
        }
    return {"url": auth + "?" + urlencode(params)}


def _router_key(code, verifier):
    try:
        result = httpx.post(
            "https://openrouter.ai/api/v1/auth/keys",
            json={"code": code, "code_verifier": verifier, "code_challenge_method": "S256"},
            timeout=30,
            follow_redirects=False,
            trust_env=False,
        )
        result.raise_for_status()
        key = result.json()["key"]
        if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,4096}", key):
            raise ValueError()
        return key
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "OpenRouter could not finish sign-in. Please try again.") from None


def complete(body, request, response):
    browser = session(request)
    with _LOCK:
        pending = browser and browser.pending
        if (
            not pending
            or pending["expires"] <= time.monotonic()
            or pending.get("started")
            or not secrets.compare_digest(pending["state"].encode(), body.state.encode())
        ):
            raise HTTPException(400, "Sign-in expired. Start again from the same browser.")
        pending["started"] = True
        if body.denied or not body.code:
            browser.pending = {}
            raise HTTPException(400, "Sign-in cancelled. Return to the editor to try again.")
    gpt = pending["provider"] == "chatgpt"
    value = (
        chatgpt.exchange(pending, body.code, body.client_id)
        if gpt
        else _router_key(body.code, pending["verifier"])
    )
    with _LOCK:
        changed = browser.pending is not pending or browser.expires <= time.monotonic()
        previous = None
        if not changed:
            browser.pending = {}
            if gpt:
                previous, browser.gpt = browser.gpt, value
            else:
                browser.router = value
    if changed:
        if gpt:
            value.close()
        raise HTTPException(400, "This sign-in attempt was cancelled.")
    if previous and previous.client_id != value.client_id:
        previous.close()
    return {"connected": True}


def gpt_session(request):
    browser = session(request)
    if not browser or not browser.gpt:
        raise HTTPException(400, chatgpt.EXPIRED)
    return browser.gpt


def credential(request, body):
    browser = session(request)
    if body.saved and browser:
        return browser.keys.get(body.provider, "")
    if body.account and body.provider == "chatgpt":
        gpt = gpt_session(request)
        if body.profile != gpt.client_id or not any(m["id"] == body.model for m in gpt.catalog):
            raise HTTPException(400, "Refresh ChatGPT models and select a model from your account.")
        return gpt.access()
    if body.account and browser and body.provider == "openrouter":
        return browser.router
    return ""
