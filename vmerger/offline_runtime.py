"""Short-lived, job-private whisper.cpp and llama.cpp processes for Windows."""

import base64
import json
import os
import secrets
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import psutil

from . import media
from .jobs import EditError

WHISPER = "ggml-large-v3-turbo-q5_0.bin"
QWEN = "Qwen3VL-2B-Instruct-Q4_K_M.gguf"
VISION = "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf"
QWEN_LARGE = "Qwen3VL-4B-Instruct-Q4_K_M.gguf"
VISION_LARGE = "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"
QWEN_XL = "Qwen3VL-8B-Instruct-Q4_K_M.gguf"
VISION_XL = "mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf"
ASR = "whisper/whisper-cli.exe"
SERVER = "cuda/llama-server.exe"
MISSING = "Run Install local AI.cmd to restore Whisper and Qwen, then restart VMerger."


def ready(folder: Path) -> bool:
    required = {WHISPER: 574041195, QWEN: 1107409952, VISION: 445053216}
    try:
        return all(
            (folder / f).is_file() for f in (ASR, SERVER, "cuda/mtmd.dll", "whisper/whisper.dll")
        ) and all((folder / f).stat().st_size == n for f, n in required.items())
    except OSError:
        return False


def large_ready(folder: Path, *, xl=False) -> bool:
    files = (
        ((QWEN_XL, 5027784800), (VISION_XL, 752289728))
        if xl
        else ((QWEN_LARGE, 2497281664), (VISION_LARGE, 453974304))
    )
    try:
        return all(
            not (folder / name).is_symlink()
            and (folder / name).is_file()
            and (folder / name).stat().st_size == size
            for name, size in files
        )
    except OSError:
        return False


def _env(root: Path):
    # No inherited API keys, proxy settings, model or server overrides.
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "SYSTEMROOT",
            "WINDIR",
            "SYSTEMDRIVE",
            "PATH",
            "NUMBER_OF_PROCESSORS",
            "PROCESSOR_ARCHITECTURE",
        }
    }
    return dict(
        env,
        TMP=str(root),
        TEMP=str(root),
        CUDA_CACHE_PATH=str(root / "cache"),
        HF_HUB_OFFLINE="1",
        NO_PROXY="127.0.0.1",
    )


def transcribe(folder: Path, wave: Path) -> list:
    prefix = wave.with_suffix("")
    result = wave.with_suffix(".json")
    try:
        media.run(
            [
                str(folder / ASR),
                "-m",
                str(folder / WHISPER),
                "-l",
                "ru",
                "-bs",
                "3",
                "-t",
                "4",
                "-oj",
                "-of",
                str(prefix),
                "-f",
                str(wave),
            ],
            env=_env(wave.parent),
        )
        return json.loads(result.read_bytes())["transcription"]
    except (ValueError, KeyError, OSError, TypeError) as error:
        raise EditError(
            "Whisper could not read this recording. Check the local installation and free memory."
        ) from error
    finally:
        result.unlink(missing_ok=True)
        wave.unlink(missing_ok=True)


def _listener(process, *, timeout=210):
    child = psutil.Process(process.pid)
    deadline = time.monotonic() + timeout
    run = os.getenv("VMERGER_RUN_DIR")
    url = None
    with httpx.Client(trust_env=False, timeout=1) as client:
        while process.poll() is None and time.monotonic() < deadline:
            if run and (Path(run) / "cancel").exists():
                raise EditError("Stopping local AI.")
            if url is None:
                for conn in child.net_connections(kind="tcp"):
                    if conn.status == psutil.CONN_LISTEN and conn.laddr.ip == "127.0.0.1":
                        url = f"http://127.0.0.1:{conn.laddr.port}"
                        break
            if url:
                try:
                    if client.get(url + "/health").is_success:
                        return url
                except httpx.HTTPError:
                    pass
            time.sleep(0.35)
    raise EditError("Qwen could not start. Close other GPU applications and check the local models.")


@contextmanager
def local_server(folder: Path, root: Path, *, large=False, xl=False):
    if xl and not large_ready(folder, xl=True):
        raise EditError("Install Qwen 8B with Install local AI 8B.cmd or choose a smaller model.")
    if large and not large_ready(folder):
        raise EditError("Install Qwen 4B with Install local AI 4B.cmd or choose Qwen 2B.")
    token = secrets.token_urlsafe(32)
    key = root / "session.key"
    key.write_text(token, encoding="ascii")
    args = [
        folder / SERVER,
        "--offline",
        "--no-webui",
        "--no-agent",
        "--no-slots",
        "--host",
        "127.0.0.1",
        "--port",
        "0",
        "--api-key-file",
        key,
        "-m",
        folder / (QWEN_XL if xl else QWEN_LARGE if large else QWEN),
        "--mmproj",
        folder / (VISION_XL if xl else VISION_LARGE if large else VISION),
        "-c",
        "3072",
        "-np",
        "1",
        "-t",
        "5",
        "-ngl",
        "29" if xl else "99",
        "-b",
        "256",
        "-ub",
        "128",
        "--image-max-tokens",
        "384",
        "--cache-ram",
        "0",
        "--no-warmup",
        "-fa",
        "on",
    ]
    proc = None
    try:
        proc = subprocess.Popen(
            args,
            cwd=root,
            env=_env(root),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        url = _listener(proc, timeout=480) if xl else _listener(proc)
        key.unlink(missing_ok=True)
        with httpx.Client(
            base_url=url, trust_env=False, timeout=180, headers={"Authorization": "Bearer " + token}
        ) as client:

            def ask(prompt, sheet, schema):
                if proc.poll() is not None:
                    raise EditError("Qwen stopped. Check available memory.")
                content = [{"type": "text", "text": prompt}]
                if sheet is not None:
                    image = base64.b64encode(sheet.read_bytes()).decode("ascii")
                    content.append(
                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image}}
                    )
                response = client.post(
                    "/v1/chat/completions",
                    json={
                        "messages": [{"role": "user", "content": content}],
                        "temperature": 0,
                        "max_tokens": 96,
                        "response_format": {
                            "type": "json_schema",
                            "json_schema": {"name": "moment", "schema": schema},
                        },
                    },
                )
                response.raise_for_status()
                return response.json()["choices"][0]["message"]["content"]

            yield ask
    except (httpx.HTTPError, psutil.Error, OSError, KeyError, IndexError) as error:
        raise EditError("Local Qwen failed. Check the installed files and free memory and retry.") from error
    finally:
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        key.unlink(missing_ok=True)
