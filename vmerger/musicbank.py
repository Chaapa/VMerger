"""A local, content-addressed cue library. Only selected songs become project media."""

import hashlib
import math
from collections import Counter
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import Field, TypeAdapter

from . import jobs, media, montage, music_search, soundtracks, storage
from .config import settings
from .db import connect, jsonb


class Recording(soundtracks.Song):
    genre: str = Field(pattern=r"^[a-z0-9 -]{2,30}$")
    seconds: float = Field(ge=30, le=600, allow_inf_nan=False)
    url: str = Field(
        max_length=420,
        pattern=r"^https://(files\.niftyshelf\.com/music/|audionautix\.com/Music/|incompetech\.com/music/royalty-free/mp3-royaltyfree/)[A-Za-z0-9%!_().,~'-]+\.mp3$",
    )


def directory():
    return (
        settings().soundtrack_dir or (Path(__file__).resolve().parents[1] / ".local/soundtracks")
    ).resolve()


def catalog():
    path = Path(__file__).with_name("collection.json")
    rows = TypeAdapter(list[Recording]).validate_json(path.read_bytes())
    if len({s.sha256 for s in rows}) != len(rows):
        raise ValueError("Duplicate songs in the music collection")
    return rows


def available():
    base = directory()
    result = []
    for song in catalog():
        path = base / (song.sha256 + ".mp3")
        try:
            if (
                not path.is_symlink()
                and path.is_file()
                and 0 < path.stat().st_size <= min(32, settings().max_upload_mb) * 1024**2
                and song.seconds <= settings().max_asset_seconds
            ):
                result.append(song)
        except OSError:
            continue
    return result


def read(song, root):
    base = directory()
    path = base / (song.sha256 + ".mp3")
    if path.is_symlink() or path.resolve().parent != base or path.stat().st_size > 32 * 1024**2:
        raise jobs.EditError("Invalid collection file")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != song.sha256:
        raise jobs.EditError("A collection track changed. Run Install music.cmd again.")
    dest = root / (song.sha256 + ".mp3")
    dest.write_bytes(data)
    return dest


def history(project_id):
    """Only finished masters count. Do not treat previews, suggestions or failed renders as plays."""
    with connect() as conn:
        return [
            r["sha256"]
            for r in conn.execute(
                """SELECT o.sha256 FROM renders r
            JOIN projects p ON p.id=r.project_id
            JOIN edit_versions v ON v.id=r.version_id AND v.project_id=r.project_id
            JOIN assets a ON a.project_id=r.project_id AND a.kind='audio'
                AND (v.plan->'montage'->'tracks' ? a.id::text OR v.plan->>'music_asset_id'=a.id::text)
            JOIN storage_objects o ON o.id=a.storage_object_id AND o.project_id=r.project_id
            WHERE r.purpose='export' AND r.status='ready'
              AND p.owner_id=(SELECT owner_id FROM projects WHERE id=%s)
            ORDER BY r.completed_at DESC, o.sha256 LIMIT 600""",
                (project_id,),
            ).fetchall()
        ]


FAMILIES = {
    "korean": (
        "hip hop",
        "trap",
        "city-pop",
        "contemporary-rnb",
        "east-asian",
        "trip-hop",
        "lofi",
        "breakbeat",
    ),
    "trap": ("hip hop", "breakbeat", "electronic", "trip-hop", "edm"),
    "hip hop": ("trap", "rap", "trip-hop", "breakbeat", "funk", "lofi", "contemporary-rnb"),
    "rap": ("hip hop", "trap", "breakbeat", "trip-hop", "funk"),
    "jazz": ("bossa-nova", "lounge", "blues", "funk", "lofi"),
    "lofi": ("trip-hop", "jazz", "lounge", "piano", "bossa-nova", "ambient"),
    "rock": ("blues", "oldies", "country", "pop", "western"),
    "acoustic": ("folk", "country", "bossa-nova", "blues", "piano"),
    "house": ("edm", "dance", "techno", "afro", "electronic", "synthwave"),
    "electronic": ("edm", "dance", "house", "techno", "synthwave", "breakbeat", "chiptune"),
    "cinematic": ("orchestral", "classical", "ambient", "piano", "western", "world"),
    "classical": ("orchestral", "piano", "cinematic", "acoustic"),
    "ambient": ("piano", "cinematic", "acoustic", "lofi", "traditional"),
    "piano": ("classical", "ambient", "acoustic", "jazz", "lofi"),
    "pop": ("city-pop", "dance", "funk", "house", "oldies", "contemporary-rnb"),
    "funk": ("city-pop", "hip hop", "jazz", "afro", "dance"),
}


def style(options, brief):
    return options.music_style or music_search.style_for(brief) or montage.MUSIC[options.style]


def shortlist(assets, options, brief, records, recent, seed, slots):
    """Prefer unused takes, then rotate least played ones. Try adjacent styles for a long film."""
    want = style(options, brief)
    family = FAMILIES.get(want, ())
    uses = Counter(recent)
    played = {s: i for i, s in reversed(list(enumerate(recent)))}
    rows = {}
    known = {r.sha256: r for r in records}
    for key, a in assets.items():
        if a["kind"] != "audio" or not a["metadata"].get("license_confirmed"):
            continue
        sha = a.get("sha256") or key
        meta = a["metadata"]
        genre = (
            known[sha].genre
            if sha in known
            else meta.get("genre") or music_search.style_for(a["original_name"]) or ""
        )
        rows[sha] = (key, genre, a["duration_us"] / 1e6)
    if slots:
        for record in records:
            rows.setdefault(record.sha256, (None, record.genre, record.seconds))
    needed = min(6, math.ceil(options.target_seconds / 150))
    length = options.target_seconds / needed

    def rank(sha):
        key, g, t = rows[sha]
        proximity = 0 if g == want else 1 if g in family else 2
        recently = len(recent) > 0 and sha in recent[: max(6, needed)]
        tie = hashlib.sha256((str(seed) + sha).encode()).hexdigest()
        return (
            int(t < min(60, length * 0.49)),
            int(recently),
            int(proximity == 2),
            uses[sha],
            proximity,
            int(t < length + 1),
            -played.get(sha, 9999),
            tie,
        )

    ordered = sorted(rows, key=rank)

    # First cycle through the requested palette. Expire the hard exclusion only
    # when the film would otherwise be short of usable music.
    def usable(keys):
        project = sum(bool(rows[s][0]) for s in keys)
        return project + min(len(keys) - project, slots)

    fresh = [s for s in ordered if s not in played]
    older = [s for s in ordered if s not in recent[:6]]
    if usable(fresh) >= max(needed, 4) and sum(rows[k][2] for k in fresh) >= options.target_seconds:
        ordered = fresh
    elif usable(older) >= needed:
        ordered = older
    picked = []
    additions = {}
    genres = Counter()
    for cap in (3, 6, 18):
        for sha in ordered:
            if sha in picked:
                continue
            key, g, t = rows[sha]
            if genres[g] >= cap or (not key and len(additions) >= slots):
                continue
            if len(picked) >= max(10, needed * 3):
                break
            if not key:
                key = str(uuid5(NAMESPACE_URL, "vmerger:local-song:" + sha))
                if key in assets:
                    continue
                song = known[sha]
                additions[key] = song
                assets[key] = {
                    "id": key,
                    "kind": "audio",
                    "original_name": song.name + ".mp3",
                    "sha256": sha,
                    "duration_us": round(t * 1e6),
                    "metadata": {
                        "genre": g,
                        "has_audio": True,
                        "license_confirmed": True,
                        "license_note": song.credit,
                        "public_credit": song.credit,
                        "collection": True,
                    },
                }
            rows[sha] = (key, g, t)
            picked.append(sha)
            genres[g] += 1
    return [rows[sha][0] for sha in picked], additions


def acquire(job, asset, path):
    """Materialize one chosen cue with the same project scoping and byte checks as uploads."""
    project_id = job["project_id"]
    info = media.probe(path)
    if info["kind"] != "audio" or abs(info["duration_us"] - asset["duration_us"]) > 100_000:
        raise jobs.EditError("Collection audio failed verification")
    ident = uuid4()
    key = f"projects/{project_id}/originals/{ident}"
    with connect() as conn:
        jobs.fence(conn, job)
        existing = conn.execute(
            """SELECT a.id FROM assets a JOIN storage_objects o ON o.id=a.storage_object_id
            WHERE a.project_id=%s AND o.sha256=%s AND o.status='available'
            AND a.kind='audio' AND a.metadata->>'license_confirmed'='true'""",
            (project_id, asset["sha256"]),
        ).fetchone()
        if existing:
            return existing["id"]
        count = conn.execute(
            """SELECT count(*) n FROM storage_objects WHERE project_id=%s
               AND purpose='original' AND status IN ('writing','available')""",
            (project_id,),
        ).fetchone()["n"]
        if count >= settings().max_project_assets:
            raise jobs.EditError("Not enough project slots for the music selection")
        conn.execute(
            """INSERT INTO storage_objects(id,project_id,bucket,object_key,purpose,status,content_type)
           VALUES (%s,%s,%s,%s,'original','writing','audio/mpeg')""",
            (ident, project_id, settings().s3_bucket, key),
        )
    try:
        verified = storage.upload_verified(path, key, "audio/mpeg")
        if verified["sha256"] != asset["sha256"]:
            raise jobs.EditError("Collection checksum changed")
        with connect() as conn:
            jobs.fence(conn, job)
            conn.execute(
                """UPDATE storage_objects SET status='available',byte_size=%s,sha256=%s,etag=%s,
                 verified_at=now() WHERE id=%s""",
                (verified["byte_size"], verified["sha256"], verified["etag"], ident),
            )
            return conn.execute(
                """INSERT INTO assets(project_id,storage_object_id,kind,original_name,duration_us,
                   metadata,status) VALUES (%s,%s,'audio',%s,%s,%s,'ready') RETURNING id""",
                (project_id, ident, asset["original_name"], info["duration_us"], jsonb(asset["metadata"])),
            ).fetchone()["id"]
    except Exception:
        with connect() as conn:
            conn.execute(
                "UPDATE storage_objects SET status='failed' WHERE id=%s AND status='writing'", (ident,)
            )
        raise


def pin(job, story, assets, additions, root):
    """Only real asset UUIDs enter a version. A retry resolves existing blobs by hash."""
    for i, k in enumerate(story.soundtrack()):
        if k not in additions:
            continue
        file = root / (additions[k].sha256 + ".mp3")
        real = acquire(job, assets[k], file)
        story.montage.tracks[i] = real
        assets[str(real)] = {**assets[k], "id": real}
    for k in additions:
        assets.pop(k, None)
