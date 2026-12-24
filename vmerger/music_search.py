"""Find soundtrack references. Only imported project assets can reach the renderer."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from typing import Literal, get_args
from uuid import UUID

import httpx
from pydantic import BaseModel

Style = Literal[
    "korean",
    "hip hop",
    "trap",
    "rap",
    "lofi",
    "jazz",
    "funk",
    "electronic",
    "house",
    "ambient",
    "piano",
    "acoustic",
    "cinematic",
    "rock",
    "pop",
    "classical",
    "afro",
    "blues",
    "bossa-nova",
    "breakbeat",
    "chiptune",
    "city-pop",
    "contemporary-rnb",
    "country",
    "dance",
    "east-asian",
    "edm",
    "folk",
    "latin",
    "lounge",
    "oldies",
    "orchestral",
    "reggae",
    "ska",
    "synthwave",
    "tango",
    "techno",
    "traditional",
    "trip-hop",
    "western",
    "world",
    "disco",
]
STYLES = get_args(Style)
_ALIASES = {
    "korean": ("корей", "корея", "korean", "k-hip", "k-rap", "한국"),
    "trap": ("трэп", "треп", "trap"),
    "hip hop": ("хип-хоп", "хип хоп", "hiphop", "hip-hop", "hip hop", "boom bap"),
    "rap": ("рэп", "репчик", "rap"),
    "jazz": ("джаз",),
    "rock": ("рок",),
    "piano": ("пианино", "фортепиано"),
    "cinematic": ("киношн", "кинематограф"),
    "electronic": ("электрон",),
    "acoustic": ("акустик",),
    "ambient": ("эмбиент",),
    "lofi": ("лофи", "lo-fi"),
    "house": ("хаус",),
    "pop": ("поп",),
    "classical": ("классик", "классич"),
    "funk": ("фанк",),
    "reggae": ("регги",),
    "techno": ("техно",),
    "blues": ("блюз",),
    "country": ("кантри",),
    "orchestral": ("оркестр",),
    "synthwave": ("синтвейв",),
    "folk": ("фолк",),
    "tango": ("танго",),
    "latin": ("латин",),
    "dance": ("танцеваль",),
    "city-pop": ("сити-поп", "city pop"),
}


def style_for(text: str) -> Style | None:
    lowered = text.casefold()
    return next(
        (
            s
            for s in STYLES
            if any(re.search(r"(?<!\w)" + re.escape(word), lowered) for word in (*_ALIASES.get(s, ()), s))
        ),
        None,
    )


class Track(BaseModel):
    title: str
    artist: str
    url: str
    rights: str
    license_url: str
    seconds: int
    source: str


def _track(title, artist, url, license_url, seconds, source):
    if not isinstance(title, str) or not isinstance(artist, str) or not isinstance(seconds, int):
        return None
    if not 30 <= seconds <= 1800 or not title.strip() or not artist.strip():
        return None
    if not re.fullmatch(
        r"https?://creativecommons\.org/(licenses/by/(?:[1-4]\.0|2\.5)|publicdomain/zero/1\.0)/",
        str(license_url),
    ):
        return None
    path = license_url.rstrip("/").split("/")
    rights = "CC0 1.0" if path[-2] == "zero" else "CC BY " + path[-1]
    return Track(
        title=" ".join(title.split())[:120],
        artist=" ".join(artist.split())[:90],
        url=url,
        rights=rights,
        license_url=license_url.replace("http:", "https:"),
        seconds=seconds,
        source=source,
    )


def _featured(style):
    # Local index of landing pages, including music that can be used without API keys.
    if style in ("korean", "rap", "hip hop"):
        for title, number, length in (
            ("Sunshine (ft. D-ai)", 1406178, 195),
            ("Close (ft. 선호)", 1406175, 196),
        ):
            yield _track(
                title,
                "Artem Koker",
                f"https://www.jamendo.com/track/{number}",
                "https://creativecommons.org/licenses/by/3.0/",
                length,
                "Jamendo",
            )
    for title, length, styles in (
        ("Eastern Night Run", 126, ("trap", "hip hop")),
        ("Brick and Vinyl", 118, ("hip hop", "rap", "jazz", "piano")),
        ("Cotton Candy Cloud", 170, ("trap", "hip hop")),
        ("Head-Nodding Swing", 152, ("jazz", "hip hop")),
    ):
        if style in styles:
            yield Track(
                title=title,
                artist="ziniyeons",
                seconds=length,
                source="NiftyShelf",
                url=f"https://niftyshelf.com/music/{title.lower().replace(' ', '-')}/",
                license_url="https://niftyshelf.com/license/",
                rights="NiftyShelf · credit artist",
            )


def _read(url, params):
    deadline = monotonic() + 6
    with httpx.stream(
        "GET",
        url,
        params=params,
        timeout=4,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": "VMerger/0.1 (soundtrack search)", "Accept-Encoding": "identity"},
    ) as res:
        res.raise_for_status()
        data = bytearray()
        for chunk in res.iter_raw():
            if len(data) + len(chunk) > 512_000 or monotonic() > deadline:
                raise ValueError("Catalog response exceeded limits")
            data.extend(chunk)
    return json.loads(data)


def _openverse(style):
    data = _read(
        "https://api.openverse.org/v1/audio/", {"q": style, "license": "by,cc0", "category": "music"}
    )
    for item in data["results"]:
        if not isinstance(item, dict) or item.get("mature") or item.get("category") != "music":
            continue
        url = str(item.get("foreign_landing_url"))
        if not re.fullmatch(r"https://www\.jamendo\.com/track/\d+", url):
            try:
                url = f"https://openverse.org/audio/{UUID(str(item.get('id')))}/"
            except ValueError:
                continue
        duration = item.get("duration")
        expected = {"by": "/licenses/by/", "cc0": "/publicdomain/zero/"}.get(item.get("license"))
        if isinstance(duration, int) and expected and expected in str(item.get("license_url")):
            yield _track(
                item.get("title"),
                item.get("creator"),
                url,
                item.get("license_url"),
                duration // 1000,
                "Openverse",
            )


def _ccmixter(style):
    data = _read(
        "https://ccmixter.org/api/query", {"f": "json", "tags": style.replace(" ", "_"), "limit": 16}
    )
    for item in data:
        if not isinstance(item, dict) or item.get("upload_extra", {}).get("nsfw"):
            continue
        url = str(item.get("file_page_url"))
        if not re.fullmatch(r"https://ccmixter\.org/files/[a-zA-Z0-9_][a-zA-Z0-9_.-]*/[0-9]+", url):
            continue
        for file in item.get("files", []):
            info = file.get("file_format_info", {})
            duration = re.fullmatch(r"(\d{1,2}):([0-5]\d)", str(info.get("ps")))
            if duration and info.get("media-type") == "audio":
                minutes, seconds = map(int, duration.groups())
                yield _track(
                    item.get("upload_name"),
                    item.get("user_real_name"),
                    url,
                    item.get("license_url"),
                    minutes * 60 + seconds,
                    "ccMixter",
                )
                break


def _lookup(provider, style):
    try:
        return list(provider(style))
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


def search(style: Style, online=False):
    if style not in STYLES:
        raise ValueError("Unknown music style")
    tracks = {t.url: t for t in _featured(style)}
    unavailable = []
    if online:
        providers = {"Openverse": _openverse, "ccMixter": _ccmixter}
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {name: pool.submit(_lookup, provider, style) for name, provider in providers.items()}
            for name, future in futures.items():
                found = future.result()
                if found is None:
                    unavailable.append(name)
                    continue
                added = 0
                for track in found:
                    if track:
                        added += track.url not in tracks
                        tracks[track.url] = track
                        if added == 6:
                            break
    return {"style": style, "tracks": list(tracks.values())[:12], "unavailable": unavailable}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("style", help=", ".join(STYLES))
    parser.add_argument("--online", action="store_true", help="Query Openverse and ccMixter by genre")
    args = parser.parse_args()
    if not (style := style_for(args.style)):
        parser.error("Choose a supported style")
    print(
        json.dumps(search(style, args.online), default=lambda t: t.model_dump(), ensure_ascii=False, indent=2)
    )
