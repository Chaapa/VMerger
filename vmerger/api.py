import hashlib
import os
import secrets
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import accounts, desktop, drafts, jobs, media, music_search, musicbank, soundtracks, storage
from .ai_config import public_status
from .config import settings
from .contracts import (
    MAX_CLIPS,
    Clip,
    Montage,
    StoryPlan,
    StrictModel,
    canonical_hash,
    check_music,
    validate_plan,
)
from .db import connect, enqueue, jsonb
from .edits import Conflict, Cut, commit_plan
from .local_models import models as local_models
from .pipeline import assets_for
from .providers import ProviderRouter

app = FastAPI(title="VMerger", version="5.5.1-rc.3", docs_url=None, redoc_url=None, openapi_url=None)


def signer():
    if len(settings().app_token) < 32:
        raise RuntimeError("APP_TOKEN must have at least 32 characters")
    return URLSafeTimedSerializer(settings().app_token, salt="vmerger-session-v1")


@app.middleware("http")
async def security(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        control = os.getenv("VMERGER_RUN_DIR")
        if control and (Path(control) / "drain").exists():
            return JSONResponse({"detail": "VMerger is stopping."}, status_code=503)
        if (
            request.headers.get("origin") != settings().app_origin
            or request.headers.get("x-vmerger-request") != "1"
        ):
            return JSONResponse({"detail": "Invalid request origin"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def owner(request: Request):
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
    try:
        value = (
            "owner"
            if bearer and secrets.compare_digest(bearer, settings().app_token)
            else signer().loads(request.cookies.get("vmerger_session", ""), max_age=43200)
        )
        if value != "owner":
            raise BadSignature("Unknown subject")
    except (BadSignature, SignatureExpired):
        raise HTTPException(401, "Sign in to your workspace") from None
    with connect() as conn:
        return conn.execute("""INSERT INTO users(auth_issuer,auth_subject,display_name)
            VALUES ('local','owner','Owner') ON CONFLICT(auth_issuer,auth_subject)
            DO UPDATE SET display_name=users.display_name RETURNING id""").fetchone()["id"]


def project_access(conn, project_id, owner_id, lock=False):
    row = conn.execute(
        "SELECT * FROM projects WHERE id=%s AND owner_id=%s AND status='active'"
        + (" FOR UPDATE" if lock else ""),
        (project_id, owner_id),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Project not found")
    return row


class Login(StrictModel):
    token: str = Field(max_length=512)


@app.post("/api/session")
def login(body: Login, response: Response):
    if not body.token.isascii() or not secrets.compare_digest(body.token, settings().app_token):
        raise HTTPException(401, "Invalid workspace key")
    return start_session(response)


@app.post("/api/session/desktop")
def desktop_login(body: Login, response: Response):
    if not desktop.consume(body.token):
        raise HTTPException(401, "This link expired. Choose Open editor in the launcher to sign in again.")
    return start_session(response)


def start_session(response):
    response.set_cookie(
        "vmerger_session",
        signer().dumps("owner"),
        httponly=True,
        secure=settings().cookie_secure,
        samesite="strict",
        max_age=43200,
    )
    return {"ok": True}


@app.delete("/api/session")
def logout(request: Request, response: Response):
    accounts.disconnect(request, response)
    response.delete_cookie("vmerger_session")
    return {"ok": True}


@app.exception_handler(RequestValidationError)
async def input_error(request: Request, exc: RequestValidationError):
    # Never echo credential fields, even from a malformed request.
    if "/cloud" in request.url.path or request.url.path.startswith("/api/session"):
        return JSONResponse({"detail": "Check the connection and request fields."}, status_code=422)
    if any(error["type"] == "json_invalid" for error in exc.errors()):
        return JSONResponse(
            {"detail": "The request was incomplete. Reopen the editor and try again."}, status_code=422
        )
    return await request_validation_exception_handler(request, exc)


def cloud_allowed(request):
    return settings().edit_mode in ("cloud_drafts", "cloud_ai") or (
        accounts.optional() and accounts.session(request) is not None
    )


def cloud_owner(request: Request, user=Depends(owner)):
    if not cloud_allowed(request):
        raise HTTPException(403, "Choose AI models and enable cloud drafts for this session.")
    return user


@app.post("/api/cloud/enable")
def enable_cloud(request: Request, response: Response, user=Depends(owner)):
    if not (accounts.optional() or cloud_allowed(request)):
        raise HTTPException(403, "Select Cloud drafts in the launcher to use a hosted model.")
    accounts.session(request, response)
    return {"enabled": True}


@app.get("/api/cloud/account")
def connection(request: Request, user=Depends(owner)):
    if not accounts.optional() and not cloud_allowed(request):
        raise HTTPException(403, "Cloud connections are disabled.")
    return {**accounts.status(request), "enabled": cloud_allowed(request)}


@app.get("/api/cloud/models")
def models(request: Request, user=Depends(cloud_owner)):
    return accounts.gpt_session(request).models()


@app.post("/api/cloud/key")
def store_key(body: accounts.StoreKey, request: Request, response: Response, user=Depends(cloud_owner)):
    return accounts.save_key(body, request, response)


@app.post("/api/cloud/connect")
def begin_login(
    request: Request,
    response: Response,
    provider: Literal["chatgpt", "openrouter"] = "openrouter",
    profile: str = "",
    user=Depends(cloud_owner),
):
    return accounts.start(request, response, provider, profile)


@app.post("/api/cloud/complete")
def finish_login(body: accounts.Exchange, request: Request, response: Response, user=Depends(cloud_owner)):
    return accounts.complete(body, request, response)


@app.delete("/api/cloud/account")
def forget_login(request: Request, response: Response, target: str = "all", user=Depends(owner)):
    if not accounts.disconnect(request, response, target):
        raise HTTPException(502, "Signed out locally. Check app access in ChatGPT settings.")
    return {"connected": False}


@app.post("/api/projects/{project_id}/cloud-draft")
def suggest_cut(project_id: UUID, body: drafts.RequestDraft, request: Request, user=Depends(cloud_owner)):
    with connect() as conn:
        project_access(conn, project_id, user)
    return drafts.build(body, assets_for(project_id), accounts.credential(request, body))


class LocalModelAction(StrictModel):
    action: Literal["install", "cancel", "enable", "disable"]


@app.get("/api/local-models")
def local_status(user=Depends(owner)):
    return local_models.request()


@app.post("/api/local-models")
def manage_local_models(body: LocalModelAction, user=Depends(owner)):
    return local_models.request(body.action)


@app.get("/api/config")
def config(request: Request, user=Depends(owner)):
    collection = musicbank.available() if settings().on_device else []
    return {
        **public_status(),
        "edit_mode": "on_device" if settings().on_device else settings().edit_mode,
        "desktop_models": settings().desktop_run is not None,
        "cloud_optional": accounts.optional(),
        "cloud_enabled": cloud_allowed(request),
        "max_output_seconds": settings().max_output_seconds,
        "max_upload_mb": settings().max_upload_mb,
        "max_project_assets": settings().max_project_assets,
        "max_clips": MAX_CLIPS,
        "saved_songs": [s.model_dump() for s in soundtracks.shelf()],
        "collection_size": len(collection),
        "collection_genres": sorted({s.genre for s in collection}),
        "max_asset_seconds": settings().max_asset_seconds,
        "authentication": "single-owner",
    }


class MusicSearch(StrictModel):
    style: str = Field(min_length=1, max_length=100)
    online: bool = Field(default=False, strict=True)


@app.post("/api/music/search")
def find_music(body: MusicSearch, user=Depends(owner)):
    style = music_search.style_for(body.style)
    if not style:
        raise HTTPException(422, "Try one of these styles · " + ", ".join(music_search.STYLES))
    return music_search.search(style, online=body.online)


class NewProject(StrictModel):
    title: str = Field(min_length=1, max_length=140)
    brief: str = Field(default="", max_length=4000)


@app.get("/api/projects")
def projects(user=Depends(owner)):
    with connect() as conn:
        return conn.execute(
            """SELECT p.*, videos.n AS video_count, videos.duration_us AS footage_us,
               COALESCE(last_cut.storage_object_id,videos.cover_id) AS cover_id,
               last_job.status AS last_job_status, last_cut.duration_us AS export_us, videos.camera_id
               FROM projects p
               CROSS JOIN LATERAL (
                 SELECT count(*) n,COALESCE(sum(a.duration_us),0)::bigint AS duration_us,
                   (array_agg(a.storage_object_id ORDER BY a.created_at)
                     FILTER (WHERE a.original_name ~* '[.](mp4|mov|webm)$'))[1] AS cover_id,
                   (array_agg(a.storage_object_id ORDER BY a.created_at)
                     FILTER (WHERE a.original_name ~* '[.](mts|m2ts)$'))[1] AS camera_id
                 FROM assets a WHERE a.project_id=p.id AND a.kind='video'
               ) videos
               LEFT JOIN LATERAL (
                 SELECT storage_object_id,duration_us FROM renders
                 WHERE project_id=p.id AND status='ready' AND purpose='export'
                 ORDER BY created_at DESC LIMIT 1
               ) last_cut ON true
               LEFT JOIN LATERAL (
                 SELECT status,created_at FROM jobs WHERE project_id=p.id
                 ORDER BY created_at DESC LIMIT 1
               ) last_job ON true
               WHERE p.owner_id=%s AND p.status='active'
               ORDER BY greatest(p.updated_at,last_job.created_at) DESC""",
            (user,),
        ).fetchall()


_posters = BoundedSemaphore(2)


@lru_cache(maxsize=12)
def _camera_cover(key):
    # Read a bounded prefix. Do not fetch a multi-gigabyte camera clip to draw a card.
    prefix = 4 * 1024**2
    with _posters, TemporaryDirectory() as folder:
        result = storage.client().get_object(
            Bucket=settings().s3_bucket, Key=key, Range=f"bytes=0-{prefix - 1}"
        )
        path = Path(folder) / "start.mts"
        with result["Body"] as stream:
            path.write_bytes(stream.read(prefix))
        return media.camera_poster(path)


@app.get("/api/projects/{project_id}/poster/{object_id}")
def camera_preview(project_id: UUID, object_id: UUID, user=Depends(owner)):
    with connect() as conn:
        project_access(conn, project_id, user)
        row = conn.execute(
            """SELECT o.object_key FROM storage_objects o JOIN assets a
               ON o.id=a.storage_object_id AND o.project_id=a.project_id
               WHERE o.project_id=%s AND o.id=%s AND o.status='available'
               AND a.kind='video' AND a.original_name ~* '[.](mts|m2ts)$'""",
            (project_id, object_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Preview not found")
    try:
        return Response(_camera_cover(row["object_key"]), media_type="image/jpeg")
    except Exception:
        raise HTTPException(503, "Camera preview unavailable") from None


@app.post("/api/projects", status_code=201)
def create_project(body: NewProject, user=Depends(owner)):
    with connect() as conn:
        return conn.execute(
            "INSERT INTO projects(owner_id,title,brief) VALUES (%s,%s,%s) RETURNING *",
            (user, body.title, body.brief),
        ).fetchone()


@app.get("/api/projects/{project_id}")
def project(project_id: UUID, user=Depends(owner)):
    with connect() as conn:
        result = dict(project_access(conn, project_id, user))
        for table in ("assets", "stories", "messages", "jobs", "edit_versions", "eval_results"):
            # Table names come exclusively from this constant tuple.
            result[table] = conn.execute(
                f"SELECT * FROM {table} WHERE project_id=%s ORDER BY created_at",  # noqa: S608
                (project_id,),
            ).fetchall()
        result["renders"] = conn.execute(
            """SELECT r.id,r.version_id,r.story_id,r.status,r.duration_us,r.purpose,r.profile,
            r.storage_object_id FROM renders r WHERE r.project_id=%s ORDER BY created_at""",
            (project_id,),
        ).fetchall()
        result["ai_calls"] = conn.execute(
            """SELECT purpose,model,status,input_tokens,output_tokens,duration_ms,
            estimated_cost_microusd,created_at FROM ai_calls WHERE project_id=%s ORDER BY created_at""",
            (project_id,),
        ).fetchall()
        return result


@app.post("/api/projects/{project_id}/assets", status_code=201)
async def upload(project_id: UUID, request: Request, name: str, license_note: str = "", user=Depends(owner)):
    return await import_asset(project_id, request.stream(), name, license_note, user)


class ImportSong(StrictModel):
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    rights_confirmed: bool = Field(strict=True)


@app.post("/api/projects/{project_id}/saved-music", status_code=201)
async def import_song(project_id: UUID, body: ImportSong, user=Depends(owner)):
    with connect() as conn:
        project_access(conn, project_id, user)
    if not body.rights_confirmed:
        raise HTTPException(422, "Confirm the usage rights before importing music.")
    song = next((s for s in soundtracks.shelf() if s.sha256 == body.sha256), None)
    if not song:
        raise HTTPException(404, "Saved song not found.")
    try:
        content = await run_in_threadpool(soundtracks.read_song, song)
    except (OSError, ValueError):
        raise HTTPException(409, "Saved music is missing or changed. Check the local music folder.") from None

    async def chunks():
        yield content

    return await import_asset(
        project_id, chunks(), song.name + ".mp3", song.credit, user, public_credit=song.credit
    )


async def import_asset(project_id, chunks, name, license_note, user, sample=False, public_credit=""):
    if not name or len(name) > 240 or len(license_note) > 1000:
        raise HTTPException(422, "Invalid filename or license note")
    object_id = uuid4()
    key = f"projects/{project_id}/originals/{object_id}"
    limit = settings().max_upload_mb * 1024 * 1024
    with connect() as conn:
        project_access(conn, project_id, user, lock=True)
        count = conn.execute(
            "SELECT count(*) n FROM storage_objects WHERE project_id=%s AND purpose='original' AND status IN ('writing','available')",
            (project_id,),
        ).fetchone()["n"]
        if count >= settings().max_project_assets:
            raise HTTPException(
                409,
                f"Project already contains the maximum of {settings().max_project_assets} files. Start another project.",
            )
        conn.execute(
            """INSERT INTO storage_objects(id,project_id,bucket,object_key,purpose,status,content_type)
            VALUES (%s,%s,%s,%s,'original','writing','application/octet-stream')""",
            (object_id, project_id, settings().s3_bucket, key),
        )
    settings().scratch_dir.mkdir(parents=True, exist_ok=True)
    try:
        with TemporaryDirectory(dir=settings().scratch_dir) as directory:
            path = Path(directory) / "source"
            size = 0
            digest = hashlib.sha256()
            with path.open("wb") as output:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(
                            413, f"File exceeds the upload limit of {settings().max_upload_mb} MiB per file."
                        )
                    output.write(chunk)
                    digest.update(chunk)
            if not size:
                raise HTTPException(422, "Empty file")
            try:
                info = await run_in_threadpool(media.probe, path)
            except ValueError as error:
                if str(error).startswith("Media command failed"):
                    raise ValueError("Unreadable media. Choose a valid video or audio file.") from None
                raise
            if info["kind"] == "audio" and not license_note.strip():
                raise HTTPException(422, "Audio requires a rights/provenance note")
            if public_credit and info["kind"] != "audio":
                raise HTTPException(422, "The saved soundtrack must contain audio only.")
            content_type = "video/mp4" if info["kind"] == "video" else "audio/mpeg"
            verified = await run_in_threadpool(storage.upload_verified, path, key, content_type)
            with connect() as conn:
                project_access(conn, project_id, user, lock=True)
                duplicate = conn.execute(
                    """SELECT a.* FROM assets a JOIN storage_objects o ON o.id=a.storage_object_id
                    WHERE a.project_id=%s AND o.sha256=%s AND o.status='available'""",
                    (project_id, digest.hexdigest()),
                ).fetchone()
                if duplicate:
                    conn.execute("UPDATE storage_objects SET status='failed' WHERE id=%s", (object_id,))
                    # This new key has never been published; the original duplicate stays available.
                    # Cleanup removes the unused key after this transaction commits.
                    return duplicate
                conn.execute(
                    """UPDATE storage_objects SET status='available',byte_size=%s,sha256=%s,
                    etag=%s,verified_at=now(),content_type=%s WHERE id=%s""",
                    (verified["byte_size"], verified["sha256"], verified["etag"], content_type, object_id),
                )
                asset = conn.execute(
                    """INSERT INTO assets(project_id,storage_object_id,kind,original_name,
                    duration_us,width,height,metadata,status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'imported') RETURNING *""",
                    (
                        project_id,
                        object_id,
                        info["kind"],
                        name,
                        info["duration_us"],
                        info["width"],
                        info["height"],
                        jsonb(
                            {
                                "has_audio": info["has_audio"],
                                "license_confirmed": bool(license_note.strip()),
                                "license_note": license_note,
                                "public_credit": public_credit,
                            }
                        ),
                    ),
                ).fetchone()
                if info["kind"] == "audio":
                    conn.execute("UPDATE assets SET status='ready' WHERE id=%s", (asset["id"],))
                elif not sample and public_status()["analysis_available"]:
                    enqueue(
                        conn, project_id, "analyze_asset", {"asset_id": str(asset["id"])}, str(asset["id"])
                    )
                return asset
    except HTTPException:
        with connect() as conn:
            conn.execute(
                "UPDATE storage_objects SET status='failed' WHERE id=%s AND status='writing'", (object_id,)
            )
        raise
    except ValueError as error:
        with connect() as conn:
            conn.execute(
                "UPDATE storage_objects SET status='failed' WHERE id=%s AND status='writing'", (object_id,)
            )
        raise HTTPException(422, str(error)) from None
    except Exception as error:
        with connect() as conn:
            conn.execute(
                "UPDATE storage_objects SET status='failed' WHERE id=%s AND status='writing'", (object_id,)
            )
        raise HTTPException(503, jobs.failure_message(error)) from None


@app.post("/api/sample", status_code=201)
async def sample_project(user=Depends(owner)):
    if settings().edit_mode not in {"local_edit", "cloud_drafts"}:
        raise HTTPException(409, "Switch to Local edit to use the sample.")
    scratch = settings().scratch_dir
    scratch.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=scratch) as root:
        try:
            files = await run_in_threadpool(media.sample_sources, Path(root))
        except (ValueError, OSError):
            raise HTTPException(503, "Check FFmpeg and available disk space.") from None
        project = create_project(NewProject(title="Colour study", brief="Scripted sample · no AI"), user)
        ids = []
        for path in files:

            async def chunks(file=path):
                yield file.read_bytes()

            asset = await import_asset(project["id"], chunks(), path.name, "", user, sample=True)
            ids.append(str(asset["id"]))
    with connect() as conn:
        return conn.execute(
            "UPDATE projects SET settings=%s WHERE id=%s RETURNING *", (jsonb({"sample": ids}), project["id"])
        ).fetchone()


class CutPreview(StrictModel):
    clips: list[Clip] = Field(min_length=1, max_length=2)


_preview_slot = BoundedSemaphore()


@app.post("/api/projects/{project_id}/cut-preview")
def cut_preview(project_id: UUID, body: CutPreview, user=Depends(owner)):
    """Render a short timing check from local sources, with no job or published version."""
    with connect() as conn:
        project_access(conn, project_id, user)
    assets = assets_for(project_id)
    plan = StoryPlan(title="Preview", summary="", clips=body.clips)
    try:
        validate_plan(plan, assets, 6)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not _preview_slot.acquire(blocking=False):
        raise HTTPException(409, "Wait for the current preview to finish.")
    try:
        with TemporaryDirectory(dir=settings().scratch_dir) as folder:
            root = Path(folder)
            paths = {key: root / key for key in plan.source_ids()}
            for key, path in paths.items():
                storage.download(assets[key]["object_key"], path)
            output, _ = media.render(plan, paths, assets, root)
            return Response(output.read_bytes(), media_type="video/mp4")
    except (OSError, ValueError, TimeoutError):
        raise HTTPException(422, "Could not preview these ranges. Check the original files.") from None
    finally:
        _preview_slot.release()


@app.post("/api/projects/{project_id}/cuts", status_code=202)
def create_cut(project_id: UUID, body: Cut, user=Depends(owner)):
    fingerprint = canonical_hash({"cut": body.model_dump(mode="json")})
    with connect() as conn:
        project = project_access(conn, project_id, user, lock=True)
        existing = conn.execute(
            "SELECT * FROM messages WHERE project_id=%s AND request_id=%s", (project_id, body.request_id)
        ).fetchone()
        if existing:
            if existing["request_fingerprint"] != fingerprint:
                raise HTTPException(409, "Request ID already used for a different command")
            return existing["payload"]["result"]
        if jobs.busy(conn, project_id):
            raise HTTPException(409, "Wait for the current cut or cancel it first.")
        assets = assets_for(project_id)
        ids = body.plan.source_ids()
        client = storage.client()
        for key in ids:
            asset = assets.get(key)
            if (
                not asset
                or not asset["duration_us"]
                or (asset["kind"] == "video" and not (asset["width"] and asset["height"]))
            ):
                raise HTTPException(422, "Choose an available source from this project.")
            try:
                info = client.head_object(Bucket=settings().s3_bucket, Key=asset["object_key"])
                if info["ContentLength"] != asset["byte_size"]:
                    raise ValueError()
            except Exception:
                raise HTTPException(
                    409, "Source missing or incomplete. Check storage before rendering."
                ) from None
        source = "sample" if ids.issubset(project["settings"].get("sample", [])) else "manual"
        if body.parent_version_id and not body.story_id:
            raise HTTPException(422, "A parent version requires a story.")
        message = {
            "id": uuid4(),
            "project_id": project_id,
            "story_id": body.story_id,
            "context_version_id": body.parent_version_id,
        }
        try:
            result = commit_plan(conn, message, body.plan, assets, source, body.protect_seconds)
        except Conflict as error:
            raise HTTPException(409, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        # The source_message_id foreign key is deferred until commit.
        payload = {
            "command": body.model_dump(mode="json"),
            "result": {k: str(v) if isinstance(v, UUID) else v for k, v in result.items()},
        }
        conn.execute(
            """INSERT INTO messages(id,project_id,story_id,context_version_id,author_id,role,
            text,request_id,request_fingerprint,payload) VALUES (%s,%s,%s,%s,%s,'user',%s,%s,%s,%s)""",
            (
                message["id"],
                project_id,
                result["story_id"],
                body.parent_version_id,
                user,
                f"Create cut V{result['revision']} with {len(body.plan.clips)} clips",
                body.request_id,
                fingerprint,
                jsonb(payload),
            ),
        )
        return result


class ChatMessage(StrictModel):
    text: str = Field(min_length=1, max_length=4000)
    request_id: UUID
    story_id: UUID | None = None
    context_version_id: UUID | None = None
    montage: Montage | None = None
    local_montage: bool = Field(default=False, strict=True)
    on_device: bool = Field(default=False, strict=True)


@app.post("/api/projects/{project_id}/messages", status_code=202)
def message(project_id: UUID, body: ChatMessage, user=Depends(owner)):
    local = body.local_montage or body.on_device
    if body.local_montage and body.on_device:
        raise HTTPException(422, "Choose one montage engine.")
    if local and not body.montage:
        raise HTTPException(422, "Choose an editing style for local montage.")
    if body.on_device and (not settings().on_device or not public_status()["ai_available"]):
        raise HTTPException(409, "Open AI models → On this PC to set up Whisper and Qwen.")
    if body.on_device and body.montage.model == "4b" and not public_status().get("qwen_4b"):
        raise HTTPException(409, "Run Install local AI 4B.cmd first or select Qwen 2B.")
    if body.on_device and body.montage.model == "8b" and not public_status().get("qwen_8b"):
        raise HTTPException(409, "Run Install local AI 8B.cmd first or select a smaller model.")
    if not local and not public_status()["planning_available"]:
        raise HTTPException(503, "Configure the creative AI routes and their credentials")
    excluded = set() if body.on_device else {"on_device"}
    if not body.montage:
        excluded.update({"montage", "local_montage"})
    fingerprint = canonical_hash(body.model_dump(mode="json", exclude=excluded))
    with connect() as conn:
        project_access(conn, project_id, user, lock=True)
        existing = conn.execute(
            "SELECT * FROM messages WHERE project_id=%s AND request_id=%s", (project_id, body.request_id)
        ).fetchone()
        if existing:
            if existing["request_fingerprint"] != fingerprint:
                raise HTTPException(409, "Request ID already used for a different command")
            return existing
        if jobs.busy(conn, project_id):
            raise HTTPException(409, "Wait for the current operation or cancel it")
        unready = conn.execute(
            "SELECT 1 FROM assets WHERE project_id=%s AND kind='video' AND status<>'ready'", (project_id,)
        ).fetchone()
        videos = conn.execute(
            "SELECT 1 FROM assets WHERE project_id=%s AND kind='video'", (project_id,)
        ).fetchone()
        if (unready and not local) or not videos:
            raise HTTPException(409, "Upload videos and run analysis before creating a story")
        payload = {}
        if body.montage:
            if body.montage.target_seconds > settings().max_output_seconds:
                raise HTTPException(422, f"Montage is limited to {settings().max_output_seconds} seconds.")
            assets = assets_for(project_id)
            if not any(a["kind"] == "video" for a in assets.values()):
                raise HTTPException(409, "Upload at least one video.")
            try:
                check_music(body.montage.tracks or [], assets)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            payload = {
                "montage": body.montage.model_dump(mode="json"),
                "asset_ids": list(assets),
                "local_montage": local,
                "on_device": body.on_device,
            }
        if body.story_id:
            story = conn.execute(
                "SELECT * FROM stories WHERE project_id=%s AND id=%s", (project_id, body.story_id)
            ).fetchone()
            if not story or story["current_version_id"] != body.context_version_id:
                raise HTTPException(409, "Story version changed; refresh before submitting")
        elif body.context_version_id:
            raise HTTPException(422, "Version context requires a story")
        row = conn.execute(
            """INSERT INTO messages(project_id,story_id,context_version_id,author_id,role,text,
            request_id,request_fingerprint,payload) VALUES (%s,%s,%s,%s,'user',%s,%s,%s,%s) RETURNING *""",
            (
                project_id,
                body.story_id,
                body.context_version_id,
                user,
                body.text,
                body.request_id,
                fingerprint,
                jsonb(payload),
            ),
        ).fetchone()
        if local:
            enqueue(
                conn,
                project_id,
                "build_project",
                {"message_id": str(row["id"]), "local_montage": True, "on_device": body.on_device},
                str(row["id"]),
                "render",
            )
        else:
            enqueue(conn, project_id, "apply_message", {"message_id": str(row["id"])}, str(row["id"]))
        return row


@app.post("/api/projects/{project_id}/analyze", status_code=202)
def analyze_pending(project_id: UUID, user=Depends(owner)):
    if not public_status()["analysis_available"]:
        raise HTTPException(503, "Configure analysis and embedding providers")
    with connect() as conn:
        project_access(conn, project_id, user, lock=True)
        assets = conn.execute(
            "SELECT id FROM assets WHERE project_id=%s AND kind='video' AND status<>'ready'", (project_id,)
        ).fetchall()
        queued = 0
        for asset in assets:
            active = conn.execute(
                """SELECT 1 FROM jobs WHERE project_id=%s AND kind='analyze_asset'
                AND status IN ('queued','running') AND input->>'asset_id'=%s""",
                (project_id, str(asset["id"])),
            ).fetchone()
            if not active:
                enqueue(conn, project_id, "analyze_asset", {"asset_id": str(asset["id"])}, str(uuid4()))
                queued += 1
        return {"queued": queued}


@app.post("/api/projects/{project_id}/jobs/{job_id}/cancel")
def cancel(project_id: UUID, job_id: UUID, user=Depends(owner)):
    with connect() as conn:
        project_access(conn, project_id, user, lock=True)
        row = conn.execute(
            """UPDATE jobs SET cancel_requested=true,
            status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END
            WHERE project_id=%s AND id=%s AND status IN ('queued','running') RETURNING *""",
            (project_id, job_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Active job not found")
        if row["kind"] == "render_version" and row["status"] == "cancelled":
            jobs.restore_story(conn, row)
        return {"ok": True}


@app.get("/api/projects/{project_id}/objects/{object_id}")
def media_stream(project_id: UUID, object_id: UUID, request: Request, user=Depends(owner)):
    with connect() as conn:
        project_access(conn, project_id, user)
        row = conn.execute(
            "SELECT * FROM storage_objects WHERE project_id=%s AND id=%s AND status='available'",
            (project_id, object_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Media not found")
    kwargs = {"Bucket": row["bucket"], "Key": row["object_key"]}
    byte_range = request.headers.get("range")
    if byte_range:
        import re

        if not re.fullmatch(r"bytes=(\d+-\d*|-\d+)", byte_range):
            raise HTTPException(416, "Unsupported byte range")
        kwargs["Range"] = byte_range
    try:
        obj = storage.client().get_object(**kwargs)
    except Exception:
        raise HTTPException(416 if byte_range else 503, "Media unavailable") from None

    def chunks():
        with obj["Body"] as stream:
            yield from iter(lambda: stream.read(256 * 1024), b"")

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(obj["ContentLength"])}
    if "ContentRange" in obj:
        headers["Content-Range"] = obj["ContentRange"]
    return StreamingResponse(
        chunks(), status_code=206 if byte_range else 200, media_type=row["content_type"], headers=headers
    )


@app.get("/api/projects/{project_id}/search")
def search(project_id: UUID, q: str, semantic: bool = False, user=Depends(owner)):
    if not 1 <= len(q) <= 1000:
        raise HTTPException(422, "Search must contain 1–1000 characters")
    with connect() as conn:
        project_access(conn, project_id, user)
    if semantic:
        if not public_status()["embedding_available"]:
            raise HTTPException(503, "Configure an embedding provider")
        provider = ProviderRouter({"project_id": project_id, "id": None})
        with connect() as conn:
            missing = conn.execute(
                """SELECT 1 FROM segments s LEFT JOIN segment_embeddings e
                ON e.segment_id=s.id AND e.profile_key=%s
                WHERE s.project_id=%s AND e.segment_id IS NULL LIMIT 1""",
                (provider.embedding_profile, project_id),
            ).fetchone()
        if missing:
            raise HTTPException(409, "Reindex this project's embeddings for the selected profile first")
        try:
            vector = provider.embed([q], query=True)[0]
        except Exception:
            raise HTTPException(503, "Semantic search provider unavailable") from None
        with connect() as conn:
            project_access(conn, project_id, user)
            return conn.execute(
                """WITH scoped AS MATERIALIZED (
                SELECT e.segment_id,e.embedding FROM segment_embeddings e
                WHERE e.project_id=%s AND e.profile_key=%s)
                SELECT s.id,s.asset_id,s.start_us,s.end_us,s.description,
                1-(e.embedding <=> %s::vector) score FROM scoped e JOIN segments s ON s.id=e.segment_id
                ORDER BY e.embedding <=> %s::vector,s.id LIMIT 30""",
                (project_id, provider.embedding_profile, str(vector), str(vector)),
            ).fetchall()
    with connect() as conn:
        return conn.execute(
            """SELECT id,asset_id,start_us,end_us,description,
            ts_rank_cd(search_vector,plainto_tsquery('simple',%s)) score
            FROM segments WHERE project_id=%s AND search_vector@@plainto_tsquery('simple',%s)
            ORDER BY score DESC,id LIMIT 30""",
            (q, project_id, q),
        ).fetchall()


@app.post("/api/projects/{project_id}/embeddings/reindex", status_code=202)
def reindex(project_id: UUID, user=Depends(owner)):
    status = public_status()
    if not status["embedding_available"]:
        raise HTTPException(503, "Configure an embedding provider")
    profile = status["embedding_profile"]
    with connect() as conn:
        project_access(conn, project_id, user, lock=True)
        active = conn.execute(
            """SELECT * FROM jobs WHERE project_id=%s AND kind='reindex_embeddings'
            AND status IN ('queued','running') AND input->>'profile'=%s""",
            (project_id, profile),
        ).fetchone()
        if active:
            return active
        return enqueue(conn, project_id, "reindex_embeddings", {"profile": profile}, str(uuid4()))


@app.get("/livez")
def live():
    return {"status": "alive"}


@app.get("/readyz")
def ready():
    try:
        with connect() as conn:
            conn.execute("SELECT 1 FROM alembic_version").fetchone()
        storage.client().head_bucket(Bucket=settings().s3_bucket)
        return {"status": "ready", "ai_available": public_status()["ai_available"]}
    except Exception:
        return JSONResponse({"status": "unavailable"}, status_code=503)


@app.get("/api/metrics")
def metrics(user=Depends(owner)):
    from .monitoring import exposition

    return Response(exposition(user), media_type="text/plain; version=0.0.4")


web = Path(__file__).resolve().parents[1] / "web" / "dist"
if web.exists():

    @app.get("/auth/callback")
    def auth_callback():
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/", StaticFiles(directory=web, html=True), name="web")
