import json
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import (
    acoustics,
    continuity,
    edits,
    film,
    jobs,
    media,
    montage,
    music_search,
    musicbank,
    offline_ai,
    outtakes,
    signals,
    soundtrack,
    storage,
)
from .config import settings
from .contracts import Montage, MusicChoice, ProjectPlan, Review, StoryPlan, canonical_hash, validate_plan
from .db import connect, jsonb
from .providers import ProviderRouter, context_json


def assets_for(project_id):
    with connect() as conn:
        rows = conn.execute(
            """SELECT a.*,o.object_key,o.byte_size,o.sha256 FROM assets a JOIN storage_objects o
            ON o.id=a.storage_object_id AND o.project_id=a.project_id WHERE a.project_id=%s AND o.status='available' ORDER BY a.created_at,a.id""",
            (project_id,),
        ).fetchall()
        return {str(x["id"]): x for x in rows}


def analyze(job, provider):
    assets = assets_for(job["project_id"])
    asset = assets[job["input"]["asset_id"]]
    duration = asset["duration_us"] / 1_000_000
    with TemporaryDirectory(dir=settings().scratch_dir) as directory:
        source, proxy = Path(directory) / "source", Path(directory) / "proxy.mp4"
        storage.download(asset["object_key"], source)
        media.proxy(source, proxy)
        analysis = provider.analyze(proxy, duration)
        for scene in analysis.scenes:
            if scene.end > duration + 0.001:
                raise ValueError("Analysis scene exceeds source duration")
        vectors = provider.embed([s.description + " " + s.speech for s in analysis.scenes])
        if len(vectors) != len(analysis.scenes):
            raise ValueError("Provider returned incomplete embeddings")
    fingerprint = canonical_hash({"route": provider.describe("analyst"), "analysis": analysis.model_dump()})
    with connect() as conn:
        jobs.fence(conn, job)
        # An already analyzed source is immutable; duplicate analyze jobs do not duplicate scenes.
        current = conn.execute("SELECT status FROM assets WHERE id=%s FOR UPDATE", (asset["id"],)).fetchone()
        if current["status"] == "ready":
            jobs.succeed(conn, job)
            return
        for scene, vector in zip(analysis.scenes, vectors, strict=True):
            text = scene.description + " " + scene.speech
            segment = conn.execute(
                """INSERT INTO segments(project_id,asset_id,start_us,end_us,description,
                search_text,analysis_fingerprint) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (
                    job["project_id"],
                    asset["id"],
                    round(scene.start * 1e6),
                    round(scene.end * 1e6),
                    scene.description,
                    text,
                    fingerprint,
                ),
            ).fetchone()["id"]
            conn.execute(
                """INSERT INTO segment_embeddings(project_id,segment_id,profile_key,provider,model,
                content_sha256,embedding) VALUES (%s,%s,%s,%s,%s,%s,%s::vector)""",
                (
                    job["project_id"],
                    segment,
                    provider.embedding_profile,
                    provider.describe("embedding")["provider"],
                    provider.describe("embedding")["model"],
                    canonical_hash(text),
                    str(vector),
                ),
            )
            if scene.speech:
                conn.execute(
                    """INSERT INTO transcript_spans(project_id,asset_id,start_us,end_us,text,
                    analysis_fingerprint) VALUES (%s,%s,%s,%s,%s,%s)""",
                    (
                        job["project_id"],
                        asset["id"],
                        round(scene.start * 1e6),
                        round(scene.end * 1e6),
                        scene.speech,
                        fingerprint,
                    ),
                )
        conn.execute("UPDATE assets SET status='ready' WHERE id=%s", (asset["id"],))
        jobs.succeed(conn, job)
    jobs.observe(job, "analyst", "source_bounds_pass", 1, len(analysis.scenes), len(analysis.scenes))


def music_suggestions(style, *, offline=False):
    cfg = settings()
    result = music_search.search(
        style, online=not offline and cfg.edit_mode == "cloud_ai" and cfg.music_search_online
    )
    lines = [f"Music suggestions ({style})"]
    for track in result["tracks"][:3]:
        lines.append(f"{track.artist} — {track.title} ({track.rights}) {track.url}")
    if not result["tracks"]:
        lines.append("No matching tracks in the available catalogs.")
    if result["unavailable"]:
        lines.append("Unavailable catalogs · " + ", ".join(result["unavailable"]))
    lines.append("Use Sources → Add music to check rights and import a track.")
    return "\n".join(lines)


def _ai_selection(job, provider, project, message, assets, options, moments):
    rows = montage.catalog(moments, options.style)
    if not rows:
        raise jobs.EditError("No scenes available. Analyze the videos before choosing AI montage.")
    context = {
        "brief": project["brief"],
        "request": message["text"],
        "style": options.style,
        "max_seconds": options.target_seconds,
        "scenes": rows,
    }
    direction = montage.STYLES[options.style].brief
    jobs.progress(job, "Choosing highlights and complete conversations", 0.17)
    selection = provider.call(
        "director",
        direction + " Pick favorite scene IDs, exclude unusable or redundant ones. "
        "Unlisted IDs remain eligible. The compiler preserves source order. "
        "Use the language of the request. " + context_json(context),
        montage.Selection,
    )
    montage.check_selection(selection, rows)
    search_style = None
    if options.tracks is None:
        library = [
            {"id": k, "name": v["original_name"]}
            for k, v in assets.items()
            if v["kind"] == "audio" and v["metadata"].get("license_confirmed")
        ]
        choice = provider.call(
            "music",
            "Build a short playlist of up to six distinct licensed library IDs. Start with music_asset_id, "
            "then additional_tracks in order. Prefer rhythmic hip-hop with melodic breaks for friends. "
            "Respect requests for silence. If unavailable, suggest a search_style such as korean without a URL. "
            + context_json(
                {
                    "style": options.style,
                    "request": message["text"],
                    "summary": selection.summary,
                    "library": library,
                }
            ),
            MusicChoice,
        )
        tracks = ([choice.music_asset_id] if choice.music_asset_id else []) + choice.additional_tracks
        options = Montage.model_validate({**options.model_dump(), "tracks": tracks})
        if not tracks:
            search_style = choice.search_style
    jobs.progress(job, "Balancing dialogue, reactions and scenic breaks", 0.45)
    selection = provider.call(
        "editor",
        direction + " Refine this selection of scene IDs. Keep setups, punchlines and reactions together. "
        "Check repetition, pace and user intent. Return the final selection. "
        + context_json({**context, "proposal": selection.model_dump()}),
        montage.Selection,
    )
    montage.check_selection(selection, rows)
    return selection, options, search_style


@lru_cache(maxsize=128)
def _local_signals(object_key, duration_us, has_audio):
    """Source keys are immutable. Reuse just the numeric measurements within one worker."""
    with TemporaryDirectory(dir=settings().scratch_dir) as directory:
        root = Path(directory)
        path = root / "source"
        storage.download(object_key, path)
        return signals.scan(path, {"duration_us": duration_us, "metadata": {"has_audio": has_audio}}, root)


def _auto_plan(job, provider, project, message, assets, scenes):
    payload = message["payload"]
    device = payload.get("on_device", False)
    if device != job["input"].get("on_device", False) or (
        device and (provider is not None or not settings().on_device)
    ):
        raise jobs.EditError("Enable Whisper and Qwen in AI models → On this PC.")
    if payload["local_montage"] != (provider is None):
        raise jobs.EditError("Editor mode has changed. Start the montage again.")
    assets = {k: assets[k] for k in payload["asset_ids"]}
    options = Montage.model_validate(payload["montage"])
    options.reuse_analysis = device and options.reuse_analysis
    options.mastered = bool(device and options.review)
    if not options.mastered:
        options.story_mode = "classic"
    if options.story_mode == "classic":
        options.cut_style = "off"
    options.full_review = options.full_review and options.mastered
    options.outtakes = options.outtakes and options.mastered
    observations = {}
    auto_score = device and options.tracks is None
    options.use_collection = auto_score and options.use_collection
    report = {}
    brief = (message["text"] + "\n" + (project.get("brief") or "")).strip()
    library = {}
    selected = None
    search_style = None
    measures, beats = {}, {}
    with TemporaryDirectory(dir=settings().scratch_dir) as directory:
        root = Path(directory)
        path = root / "source"
        if device:
            moments = offline_ai.analyze(
                assets,
                root,
                options,
                brief,
                progress=lambda stage, value: jobs.progress(job, stage, value),
                download=storage.download,
                report=report,
                observations=observations,
            )
        elif provider is None:
            moments = []
            videos = [k for k, v in assets.items() if v["kind"] == "video"]
            for i, key in enumerate(videos):
                jobs.progress(
                    job,
                    f"Reading picture and sound · {i + 1} of {len(videos)}",
                    0.05 + 0.65 * i / len(videos),
                )
                asset = assets[key]
                measures[key] = _local_signals(
                    asset["object_key"], asset["duration_us"], asset["metadata"].get("has_audio", False)
                )
                moments.extend(montage.local_moments(key, asset["duration_us"] / 1e6, measures[key]))
        else:
            moments = montage.observed_moments(scenes, assets)
            selected, options, search_style = _ai_selection(
                job, provider, project, message, assets, options, moments
            )
        if provider is None and options.tracks is None:
            search_style = (
                options.music_style or music_search.style_for(brief) or montage.MUSIC[options.style]
            )
        additions = {}
        rotation = None
        if auto_score and (options.use_collection or options.cut_style != "off"):
            records = musicbank.available() if options.use_collection else []
            rotation, additions = musicbank.shortlist(
                assets,
                options,
                brief,
                records,
                musicbank.history(job["project_id"]),
                message["id"],
                max(0, settings().max_project_assets - len(assets)),
            )
        options = montage.resolve_tracks(options, assets)
        tracks = (
            [
                key
                for key, a in assets.items()
                if a["kind"] == "audio" and a["metadata"].get("license_confirmed")
            ]
            if auto_score
            else list(map(str, options.tracks))
        )
        if rotation is not None:
            tracks = rotation
        for i, key in enumerate(tracks):
            jobs.progress(
                job, f"Listening to music · {i + 1} of {len(tracks)}", 0.805 + 0.045 * i / len(tracks)
            )
            if key in additions:
                track_path = musicbank.read(additions[key], root)
            else:
                storage.download(assets[key]["object_key"], path)
                track_path = path
            if auto_score:
                library[key] = soundtrack.listen(track_path, assets[key]["duration_us"] / 1e6)
                if options.full_review:
                    library[key] = replace(
                        library[key],
                        vocals=acoustics.vocals(settings().local_models_dir.resolve(), track_path),
                    )
            else:
                beats[key] = signals.tempo(path)
            if key not in additions:
                path.unlink()
        jobs.progress(job, "Assembling chapters", 0.85)
        story = montage.compose(
            project["title"][:140], options, moments, signals=measures, beats=beats, selection=selected
        )
        draft_summary = montage.timeline_summary(story.clips, options.style)
        if observations:
            continuity.finish(
                story,
                observations,
                report,
                root,
                settings().local_models_dir.resolve(),
                lambda message: jobs.progress(job, message, 0.855),
            )
            if options.story_mode != "classic":
                from . import screenplay

                screenplay.apply(story, observations, report)
            if options.outtakes and report.get("bonus_picks"):
                jobs.progress(job, "Whisper · rechecking bonus dialogue endings", 0.858)
                report["bonus_picks"] = outtakes.recheck(
                    story, observations, report["bonus_picks"], root, settings().local_models_dir.resolve()
                )
        if auto_score:
            jobs.progress(job, "Matching music to chapters", 0.86)
            soundtrack.arrange(story, moments, assets, library, brief)
        bonus = None
        if options.outtakes:
            bonus = outtakes.assemble(
                story, observations, report.get("bonus_picks", ()), settings().max_output_seconds
            )
        if observations and options.story_mode != "classic":
            report["cue_beats"] = soundtrack.cue_beats(story, library)
            screenplay.establish(
                story,
                observations,
                report,
                root,
                settings().local_models_dir.resolve(),
                lambda stage: jobs.progress(job, stage, 0.87),
                reserved=bonus,
            )
        if auto_score and options.cut_style != "off" and story.soundtrack():
            soundtrack.respot(story, moments, library)
        if additions:
            musicbank.pin(job, story, assets, additions, root)
        if options.use_collection or any(assets[k]["metadata"].get("collection") for k in story.soundtrack()):
            # A user note must never displace a selected artist's public attribution.
            credits = list(
                dict.fromkeys(assets[k]["metadata"].get("public_credit") for k in story.soundtrack())
            )
            notes = [c for c in credits if c]
            for note in story.montage.credits.split(" • "):
                if note and note not in notes:
                    notes.append(note)
            text = " • ".join(notes)
            if len(text) > 3000:
                raise jobs.EditError("Shorten the credit note to leave room for the music credits.")
            story.montage.credits = text
    if not story.montage.credits:
        credits = [assets[k]["metadata"].get("public_credit") for k in story.soundtrack()]
        story.montage.credits = " • ".join(c for c in credits if c)
    if device:
        if story.summary.startswith(draft_summary):
            story.summary = (
                montage.timeline_summary(story.clips, options.style) + story.summary[len(draft_summary) :]
            )
        story.summary = "Whisper + Qwen · " + story.summary
        story.summary += (
            f" · {sum(bool(c.chapter) for c in story.clips)} chapters · {len(story.soundtrack())} tracks"
        )
        story.summary += f" · {(options.model or '2b').upper()}"
        if options.reuse_analysis:
            story.summary += f" · Reused {report.get('speech_hits', 0)} transcripts and {report.get('pick_hits', 0)} scene choices"
        if report.get("reviewed"):
            story.summary += f" · Critic checked {report['reviewed']} cuts"
            if report["reverted"]:
                story.summary += " (kept the first draft)"
            else:
                story.summary += f", extended {report['extensions']}, replaced {report['swaps']}, softened {report['softened']}"
        if any(c.music_start for c in story.clips):
            story.summary += f" · {sum(bool(c.music_start) for c in story.clips)} custom music starts"
        restored = sum(report.get(k, 0) for k in ("restored", "live_replies", "realigned_replies"))
        if restored:
            story.summary += f" · {restored} replies extended"
        if report.get("linked"):
            story.summary += f" · {report['linked']} exchanges across recordings"
        if report.get("inserts"):
            story.summary += f" · {report['inserts']} picture inserts"
    duration = validate_plan(story, assets, settings().max_output_seconds)
    if options.outtakes:
        if bonus:
            validate_plan(bonus, assets, settings().max_output_seconds)
            story.summary += f" · {len(bonus.clips)} bonus scenes in a separate story"
        else:
            story.summary += " · No suitable unused scenes for the bonus reel"
    if report.get("acoustics"):
        story.summary += f" · {report['turns']} possible speaker changes · {report['reactions']} reactions"
    if provider is not None:
        # Use the actual chosen source windows, including eligible moments outside the short-list.
        cuts = []
        for clip in story.clips:
            evidence = next(
                m.text
                for m in moments
                if m.key == str(clip.asset_id) and m.start <= clip.start + 0.001 and m.end >= clip.end - 0.001
            )
            cuts.append([str(clip.asset_id), clip.start, clip.end, clip.focus, clip.chapter, evidence])
        review = provider.call(
            "reviewer",
            "Check the actual cuts against the request, rhythm, observed dialogue and supported events. "
            "Reject invented events or a misleading summary. "
            + context_json(
                {
                    "request": message["text"],
                    "style": options.style,
                    "title": story.title,
                    "summary": story.summary,
                    "duration": duration,
                    "cuts": cuts,
                    "music": [assets[k]["original_name"] for k in story.soundtrack()],
                }
            ),
            Review,
        )
        jobs.observe(
            job,
            "reviewer",
            "provider_approval",
            int(review.approved),
            int(review.approved),
            1,
            source="provider",
            details={"issues": review.issues},
        )
        if not review.approved:
            raise jobs.EditError("Reviewer rejected the montage. Change the brief or style and try again.")
    jobs.observe(job, "editor", "plan_valid", 1, 1, 1)
    reply = story.summary
    if not story.soundtrack() and search_style:
        reply += "\n\n" + music_suggestions(search_style, offline=provider is None)
    with connect() as conn:
        jobs.fence(conn, job)
        source = "on_device" if device else ("local_montage" if provider is None else "ai")
        result = edits.commit_plan(conn, message, story, assets, source)
        if bonus:
            edits.commit_plan(
                conn, {**message, "story_id": None, "context_version_id": None}, bonus, assets, source
            )
        conn.execute(
            "INSERT INTO messages(project_id,story_id,role,text) VALUES (%s,%s,'assistant',%s)",
            (job["project_id"], result["story_id"], reply),
        )
        jobs.succeed(conn, job)


def plan(job, provider):
    assets = assets_for(job["project_id"])
    with connect() as conn:
        project = conn.execute("SELECT * FROM projects WHERE id=%s", (job["project_id"],)).fetchone()
        message = conn.execute(
            "SELECT * FROM messages WHERE id=%s AND project_id=%s",
            (job["input"]["message_id"], job["project_id"]),
        ).fetchone()
        auto = message["payload"].get("montage")
        if provider is None and not auto:
            raise jobs.EditError("A local build requires a montage preset.")
        # Each imported asset has at most 40 observed scenes. Shortlist per project in Python.
        budget = 40 * len(assets) if auto else 301
        scenes = (
            []
            if provider is None
            else conn.execute(
                """SELECT asset_id,start_us,end_us,description,search_text FROM segments
            WHERE project_id=%s ORDER BY asset_id,start_us LIMIT %s""",
                (job["project_id"], budget),
            ).fetchall()
        )
        previous = None
        if message["context_version_id"]:
            previous = conn.execute(
                "SELECT plan FROM edit_versions WHERE id=%s", (message["context_version_id"],)
            ).fetchone()["plan"]
    if auto:
        return _auto_plan(job, provider, project, message, assets, scenes)
    if len(scenes) > 300:
        raise ValueError("Scene context budget exceeded; split this project")
    prior = StoryPlan.model_validate(previous) if previous else None
    locked = edits.requested_lock(message["text"]) if prior else 0
    roofs = edits.roof_scenes(message["text"], scenes) if prior else None
    correction_left = settings().ai_correction
    context = {
        "protect_seconds": locked,
        "brief": project["brief"],
        "request": message["text"],
        "previous_plan": previous,
        "scenes": scenes,
        "source_durations": {k: v["duration_us"] / 1e6 for k, v in assets.items()},
        "max_output_seconds": settings().max_output_seconds,
    }
    instruction = "Design coherent stories from these observed scenes. Use source seconds, not microseconds. "
    instruction += (
        "Return exactly one revised story. Preserve the protected interval, sound and unrelated clips."
        if previous
        else "Group related events into one or more stories."
    )
    proposal = provider.call("director", instruction + context_json(context), ProjectPlan)
    if previous and len(proposal.stories) != 1:
        raise ValueError("A story revision must produce exactly one story")
    library = [
        {"id": k, "name": v["original_name"], "rights": v["metadata"].get("license_note")}
        for k, v in assets.items()
        if v["kind"] == "audio" and v["metadata"].get("license_confirmed")
    ]
    plans = []
    search_style = None
    for story_number, candidate in enumerate(proposal.stories, start=1):
        choice = provider.call(
            "music",
            "Select suitable music ONLY from this licensed project library. "
            "Return null when no appropriate track exists. Respect requests for no music. "
            "If the user wants music and the library has no suitable track, request a catalog search "
            "using only the closest search_style from the schema. Prefer korean for K-hip-hop. "
            "Otherwise set search_style to null. Never propose your own URLs or licenses. "
            + context_json(
                {
                    "brief": project["brief"],
                    "request": message["text"],
                    "story": candidate.model_dump(mode="json"),
                    "library": library,
                }
            ),
            MusicChoice,
        )
        if not choice.music_asset_id and choice.search_style and not search_style:
            search_style = choice.search_style
        candidate.music_asset_id = choice.music_asset_id
        edited = provider.call(
            "editor",
            "Refine the rhythm and choose effects from none, warm, monochrome, fade. "
            "Preserve the music choice, source IDs, factual events and user constraints. Return the complete plan. "
            + context_json({"request": message["text"], "plan": candidate.model_dump(mode="json")}),
            StoryPlan,
        )
        # Music authorization is owned by the music role and deterministic validator.
        edited.music_asset_id = choice.music_asset_id
        while True:
            # Explicit preset settings are owned by the user, including public credits.
            edited.montage = prior.montage if prior else None
            if edited.montage:
                edited.music_asset_id = None
            try:
                validate_plan(edited, assets, settings().max_output_seconds)
                edits.validate_revision(prior, edited, locked, roofs, message["text"])
            except ValueError as error:
                jobs.observe(job, "editor", "plan_valid", 0, 0, 1)
                issues = [str(error)]
            else:
                jobs.observe(job, "editor", "plan_valid", 1, story_number, story_number)
                review = provider.call(
                    "reviewer",
                    "Review source support, requested changes, pacing and music choice. Reject invented events. "
                    + context_json(
                        {
                            "request": message["text"],
                            "scenes": scenes,
                            "previous_plan": previous,
                            "plan": edited.model_dump(mode="json"),
                        }
                    ),
                    Review,
                )
                jobs.observe(
                    job,
                    "reviewer",
                    "provider_approval",
                    int(review.approved),
                    int(review.approved),
                    1,
                    source="provider",
                    details={"issues": review.issues},
                )
                if review.approved:
                    break
                issues = review.issues or ["Reviewer rejected the plan."]
            if not correction_left:
                raise jobs.EditError(
                    "Plan rejected. Check scene availability, clip timing and the protected opening."
                )
            correction_left = False
            jobs.observe(job, "editor", "correction_used", 1, 1, 1, details={"issues": issues})
            edited = provider.call(
                "editor",
                "Fix these issues using only the allowed sources. Return one plan. "
                + context_json(
                    {
                        "issues": issues,
                        "allowed_sources": {
                            key: seconds
                            for key, seconds in context["source_durations"].items()
                            if assets[key]["kind"] == "video"
                            or assets[key]["metadata"].get("license_confirmed")
                        },
                    }
                ),
                StoryPlan,
            )
            edited.music_asset_id = choice.music_asset_id
        plans.append(edited)
    reply = f"Plan ready. Rendering {len(plans)} stories."
    if search_style:
        reply += "\n\n" + music_suggestions(search_style)
    with connect() as conn:
        jobs.fence(conn, job)
        for edited in plans:
            edits.commit_plan(conn, message, edited, assets, "ai", locked)
        conn.execute(
            "INSERT INTO messages(project_id,story_id,role,text) VALUES (%s,%s,'assistant',%s)",
            (job["project_id"], message["story_id"], reply),
        )
        jobs.succeed(conn, job)


def render_version(job):
    assets = assets_for(job["project_id"])
    with connect() as conn:
        version = conn.execute(
            "SELECT * FROM edit_versions WHERE id=%s AND project_id=%s",
            (job["input"]["version_id"], job["project_id"]),
        ).fetchone()
        if not version:
            raise ValueError("Version not found")
    plan = StoryPlan.model_validate(version["plan"])
    expected = validate_plan(plan, assets, settings().max_output_seconds)
    hd = plan.montage and plan.montage.full_hd
    profiles = {"export": {"height": 1080 if hd else 720, "fps": 50 if hd else 30}}
    if plan.montage and plan.montage.phone_copy:
        profiles["preview"] = {"height": 480, "fps": 25}
    outputs = {}
    with connect() as conn:
        jobs.fence(conn, job)
        for purpose in profiles:
            object_id = uuid4()
            key = f"projects/{job['project_id']}/renders/{object_id}.mp4"
            conn.execute(
                """INSERT INTO storage_objects(id,project_id,bucket,object_key,purpose,status,content_type)
                VALUES (%s,%s,%s,%s,'render','writing','video/mp4')""",
                (object_id, job["project_id"], settings().s3_bucket, key),
            )
            outputs[purpose] = (object_id, key)
    try:
        with TemporaryDirectory(dir=settings().scratch_dir) as directory:
            root = Path(directory)
            jobs.progress(job, "Reading sources", 0.1)
            # Release the downloads, video parts and sound stems before the phone encode.
            with TemporaryDirectory(dir=root) as work:
                work = Path(work)
                paths = {}
                for asset_id in plan.source_ids():
                    paths[asset_id] = work / asset_id
                    storage.download(assets[asset_id]["object_key"], paths[asset_id])
                jobs.progress(job, "Encoding clips", 0.2)
                output, duration = media.render(
                    plan, paths, assets, work, lambda stage, value: jobs.progress(job, stage, value)
                )
                receipt = work / "mix-review.txt"
                mix_note = " " + receipt.read_text(encoding="ascii") if receipt.is_file() else ""
                checked_picture = work / "picture-review.json"
                if checked_picture.is_file():
                    profiles["export"]["review"] = json.loads(checked_picture.read_bytes())
                output = output.replace(root / "output.mp4")
            files = {"export": (output, duration)}
            if "preview" in profiles:
                jobs.progress(job, "Making the phone copy", 0.83)
                files["preview"] = film.phone_copy(output, duration, plan)
            jobs.progress(job, "Verifying export", 0.9)
            checked = {
                p: storage.upload_verified(files[p][0], key, "video/mp4") for p, (_, key) in outputs.items()
            }
        with connect() as conn:
            jobs.fence(conn, job)
            story = conn.execute(
                "SELECT current_version_id FROM stories WHERE id=%s FOR UPDATE", (version["story_id"],)
            ).fetchone()
            if story["current_version_id"] != version["parent_version_id"]:
                raise ValueError("A newer version already exists; stale render cannot become current")
            for purpose, (object_id, _) in outputs.items():
                verified = checked[purpose]
                profile = profiles[purpose]
                conn.execute(
                    """UPDATE storage_objects SET status='available',byte_size=%s,sha256=%s,etag=%s,
                    verified_at=now() WHERE id=%s""",
                    (verified["byte_size"], verified["sha256"], verified["etag"], object_id),
                )
                conn.execute(
                    """INSERT INTO renders(project_id,story_id,version_id,job_id,purpose,profile,profile_hash,
                    status,storage_object_id,duration_us,completed_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,'ready',%s,%s,now())""",
                    (
                        job["project_id"],
                        version["story_id"],
                        version["id"],
                        job["id"],
                        purpose,
                        jsonb(profile),
                        canonical_hash(profile) if plan.montage else "720p-v1",
                        object_id,
                        round(files[purpose][1] * 1e6),
                    ),
                )
            conn.execute(
                """UPDATE stories SET current_version_id=%s,status='ready',title=%s,description=%s,
                updated_at=now() WHERE id=%s""",
                (version["id"], plan.title, plan.summary, version["story_id"]),
            )
            conn.execute(
                "INSERT INTO messages(project_id,story_id,role,text) VALUES (%s,%s,'assistant',%s)",
                (
                    job["project_id"],
                    version["story_id"],
                    f"Ready: “{plan.title}”, version {version['revision']}." + mix_note,
                ),
            )
            jobs.succeed(conn, job)
        jobs.observe(job, "renderer", "decode_pass", 1, 1, 1)
        jobs.observe(job, "renderer", "duration_error_seconds", abs(duration - expected))
    except Exception:
        with connect() as conn:
            for object_id, _ in outputs.values():
                conn.execute(
                    "UPDATE storage_objects SET status='failed' WHERE id=%s AND status='writing'",
                    (object_id,),
                )
        raise


def reindex_embeddings(job, provider):
    profile = provider.embedding_profile
    if job["input"]["profile"] != profile:
        raise ValueError("Embedding configuration changed; request reindexing again")
    while True:
        with connect() as conn:
            jobs.fence(conn, job)
            rows = conn.execute(
                """SELECT s.id,s.search_text FROM segments s
                LEFT JOIN segment_embeddings e ON e.segment_id=s.id AND e.profile_key=%s
                WHERE s.project_id=%s AND e.segment_id IS NULL ORDER BY s.id LIMIT 32""",
                (profile, job["project_id"]),
            ).fetchall()
        if not rows:
            break
        vectors = provider.embed([row["search_text"] for row in rows])
        if len(vectors) != len(rows):
            raise ValueError("Provider returned incomplete embeddings")
        with connect() as conn:
            jobs.fence(conn, job)
            for row, vector in zip(rows, vectors, strict=True):
                conn.execute(
                    """INSERT INTO segment_embeddings(project_id,segment_id,profile_key,provider,model,
                    content_sha256,embedding) VALUES (%s,%s,%s,%s,%s,%s,%s::vector)
                    ON CONFLICT(segment_id,profile_key) DO NOTHING""",
                    (
                        job["project_id"],
                        row["id"],
                        profile,
                        provider.describe("embedding")["provider"],
                        provider.describe("embedding")["model"],
                        canonical_hash(row["search_text"]),
                        str(vector),
                    ),
                )
    with connect() as conn:
        jobs.fence(conn, job)
        jobs.succeed(conn, job)


def process(job, provider_factory=ProviderRouter):
    local = job["kind"] == "build_project" and job.get("input", {}).get("local_montage") is True
    if job.get("input", {}).get("on_device") and (not settings().on_device or not local):
        raise jobs.EditError("Enable Whisper and Qwen in AI models → On this PC.")
    if not settings().uses_providers and job["kind"] != "render_version" and not local:
        raise jobs.EditError("Provider AI is disabled in this mode.")
    settings().scratch_dir.mkdir(parents=True, exist_ok=True)
    with jobs.keep_alive(job):
        if job["kind"] == "analyze_asset":
            analyze(job, provider_factory(job))
        elif job["kind"] in {"apply_message", "build_project"}:
            plan(job, None if local else provider_factory(job))
        elif job["kind"] == "render_version":
            render_version(job)
        elif job["kind"] == "reindex_embeddings":
            reindex_embeddings(job, provider_factory(job))
        else:
            raise ValueError("Unsupported job kind")
