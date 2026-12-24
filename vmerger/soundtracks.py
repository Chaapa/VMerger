"""Optional machine-local music shelf. Only a verified list of audio blobs can be imported."""

import hashlib
from pathlib import Path
from typing import Annotated

from pydantic import Field, TypeAdapter

from .config import settings
from .contracts import StrictModel


class Song(StrictModel):
    name: str = Field(min_length=1, max_length=180, pattern=r"^[^\x00-\x1f/\\]+$")
    credit: str = Field(min_length=1, max_length=480, pattern=r"^[^\x00-\x1f]+$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


Playlist = TypeAdapter(Annotated[list[Song], Field(min_length=1, max_length=6)])


def shelf() -> list[Song]:
    folder = settings().soundtrack_dir
    if not folder:
        return []
    try:
        index = folder / "playlist.json"
        if index.stat().st_size > 32768 or index.is_symlink():
            return []
        songs = Playlist.validate_json(index.read_bytes())
        if len({s.sha256 for s in songs}) != len(songs):
            return []
        return songs
    except (OSError, ValueError):
        return []


def read_song(song: Song) -> bytes:
    folder = Path(settings().soundtrack_dir).resolve()
    path = folder / (song.sha256 + ".mp3")
    if path.is_symlink() or path.resolve().parent != folder or path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Invalid local music file")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != song.sha256:
        raise ValueError("The saved soundtrack has changed")
    return data
