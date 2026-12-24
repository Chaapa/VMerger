"""Install the public cue list locally. Do not fetch media during editing."""

import argparse
import hashlib
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from scripts.configure import ROOT
from vmerger.musicbank import catalog


def fetch(client, song, dest, *, verify=False):
    target = dest / (song.sha256 + ".mp3")
    if target.is_symlink() or target.resolve().parent != dest:
        raise ValueError("Unexpected local link")
    if target.exists():
        with target.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == song.sha256:
                return False
        raise ValueError("Local copy changed. Move it out of the collection and retry.")
    if verify:
        raise ValueError("Missing local file")
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        part = Path(tmp) / "music"
        with client.stream("GET", song.url, follow_redirects=False) as response:
            response.raise_for_status()
            with part.open("xb") as f:
                for data in response.iter_bytes(256 * 1024):
                    if f.tell() + len(data) > 32 * 1024 * 1024:
                        raise ValueError("Music exceeds size limit")
                    digest.update(data)
                    f.write(data)
        if digest.hexdigest() != song.sha256:
            raise ValueError("Publisher file has changed")
        part.rename(target)
    return True


def install(dest, verify=False):
    if dest.is_symlink():
        raise ValueError("Choose a local folder")
    dest.mkdir(parents=True, exist_ok=True)
    dest = dest.resolve()
    rows = catalog()
    misses = 0
    last = {}
    unavailable = set()
    with httpx.Client(
        timeout=90, headers={"User-Agent": "VMerger/1.0 (licensed music for video editing)"}
    ) as client:
        for i, song in enumerate(rows, 1):
            target = dest / (song.sha256 + ".mp3")
            host = urlsplit(song.url).hostname
            try:
                if not target.is_file():
                    if verify or host in unavailable:
                        raise ValueError("Unavailable")
                    delay = 3.2 if host == "audionautix.com" else 1
                    time.sleep(max(0, last.get(host, 0) + delay - time.monotonic()))
                    last[host] = time.monotonic()
                changed = fetch(client, song, dest, verify=verify)
                if changed:
                    print(f"{i}/{len(rows)} · {song.name}", flush=True)
            except (OSError, ValueError, httpx.HTTPError) as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (403, 429):
                    unavailable.add(host)
                print("Skipped", song.name, type(exc).__name__, flush=True)
                misses += 1
    print(f"Verified {len(rows) - misses}/{len(rows)} tracks. Include the credit text when publishing.")
    return misses


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, default=ROOT / ".local/soundtracks")
    parser.add_argument("--verify", action="store_true", help="Check local files only.")
    args = parser.parse_args()
    raise SystemExit(int(install(args.folder, args.verify) > 0))
