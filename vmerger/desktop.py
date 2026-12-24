"""One-time browser handoff. Only a local launcher with filesystem access can issue a ticket."""

import hashlib
import os
import re
import secrets
import time
from pathlib import Path

TTL = 90


def directory():
    root = os.getenv("VMERGER_RUN_DIR") or os.getenv("VMERGER_DESKTOP_DIR")
    return Path(root) / "handoff" if root else None


def _path(folder, ticket):
    return folder / hashlib.sha256(ticket.encode("ascii")).hexdigest()


def issue(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for old in folder.iterdir():
        if re.fullmatch("[0-9a-f]{64}", old.name):
            try:
                if time.time() - old.stat().st_mtime > TTL:
                    old.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
    ticket = secrets.token_urlsafe(32)
    _path(folder, ticket).touch(mode=0o600, exist_ok=False)
    return ticket


def consume(ticket):
    folder = directory()
    if not folder or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", ticket):
        return False
    path = _path(folder, ticket)
    try:
        age = time.time() - path.stat().st_mtime
        path.unlink()  # A racing request cannot remove the same entry twice.
    except OSError:
        return False
    # NTFS timestamps can round slightly ahead of time.time() on immediate use.
    return -1 < age < TTL


if __name__ == "__main__":
    target = directory()
    if not target:
        raise SystemExit("Local sessions are disabled.")
    print(issue(target))
