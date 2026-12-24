"""Editing rules shared by the timeline and the creative pipeline."""

import re
from itertools import zip_longest
from uuid import UUID

from pydantic import Field

from .config import settings
from .contracts import StoryPlan, StrictModel, canonical_hash, validate_plan
from .db import enqueue, jsonb
from .jobs import EditError


class Cut(StrictModel):
    request_id: UUID
    story_id: UUID | None = None
    parent_version_id: UUID | None = None
    protect_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    plan: StoryPlan


class Conflict(EditError):
    pass


def prefix(plan, seconds):
    remaining = round(seconds * 1e6)
    result = []
    for pos, clip in enumerate(plan.clips):
        if remaining <= 0:
            break
        start = round(clip.start * 1e6)
        length = min(remaining, round(clip.end * 1e6) - start)
        fade_out = False
        if plan.montage and remaining >= round((clip.end - clip.start) * 1e6) - 220000:
            next_clip = plan.clips[pos + 1] if pos + 1 < len(plan.clips) else None
            fade_out = (
                next_clip is None or (bool(next_clip.chapter) and not next_clip.continuous) or next_clip.dip
            )
        result.append(
            (
                clip.asset_id,
                start,
                start + length,
                clip.effect,
                clip.focus,
                clip.chapter,
                clip.card,
                clip.role,
                clip.cue,
                clip.music_start,
                clip.dip,
                clip.continuous,
                clip.edit,
                clip.pause_score,
                clip.cutaways,
                fade_out,
            )
        )
        remaining -= length
    if remaining:
        raise Conflict("The protected interval exceeds the video length.")
    style = (
        (
            plan.montage.style,
            plan.montage.full_hd,
            plan.montage.stabilize,
            plan.montage.clean_voice,
            plan.montage.mastered,
            plan.montage.full_review,
            plan.montage.story_mode,
            plan.montage.title_style,
            plan.montage.cut_style,
        )
        if plan.montage
        else None
    )
    return result, style, plan.soundtrack(), plan.music_gain if plan.soundtrack() else None


def protect(previous, plan, seconds):
    if seconds and (not previous or prefix(previous, seconds) != prefix(plan, seconds)):
        raise Conflict(f"Keep the first {seconds:g} seconds unchanged, including effects and sound.")


def changes(previous, plan):
    if not previous:
        return f"Created a cut with {len(plan.clips)} clips"
    descriptions = []
    time = 0
    for i, (old, new) in enumerate(zip_longest(previous.clips, plan.clips), 1):
        end = time + (new.end - new.start if new else 0)
        if old != new:
            if old is None:
                action = "added"
            elif new is None:
                action = "removed"
            elif old.asset_id != new.asset_id:
                action = "replaced"
            elif (old.start, old.end) != (new.start, new.end):
                action = "trimmed"
            else:
                action = "effect changed"
            descriptions.append(f"Clip {i} · {action} · {time:.1f}–{end:.1f} s")
        time = end
    if (previous.soundtrack(), previous.music_gain) != (plan.soundtrack(), plan.music_gain):
        descriptions.append("Soundtrack changed")
    if previous.montage != plan.montage:
        descriptions.append("Montage settings changed")
    if len(descriptions) > 4:
        return f"{len(plan.clips)} clips · {len(descriptions)} timeline changes"
    return " / ".join(descriptions) or "Same timeline"


def commit_plan(conn, message, plan, assets, source, seconds=0):
    """Caller owns the project lock and, for workers, a fenced job lease."""
    project_id, story_id = message["project_id"], message["story_id"]
    parent = message["context_version_id"]
    validate_plan(plan, assets, settings().max_output_seconds)
    previous = None
    if story_id:
        story = conn.execute(
            """SELECT s.current_version_id, v.plan FROM stories s
            LEFT JOIN edit_versions v ON v.id=s.current_version_id
            WHERE s.id=%s AND s.project_id=%s FOR UPDATE OF s""",
            (story_id, project_id),
        ).fetchone()
        if not story or story["current_version_id"] != parent:
            raise Conflict("Story version changed. Reload the current cut before editing.")
        if parent:
            previous = StoryPlan.model_validate(story["plan"])
        revision = conn.execute(
            "SELECT coalesce(max(revision),0)+1 n FROM edit_versions WHERE story_id=%s", (story_id,)
        ).fetchone()["n"]
    else:
        if parent:
            raise Conflict("Choose the story for this version.")
        story_id = conn.execute(
            """INSERT INTO stories(project_id,title,description,status)
            VALUES (%s,%s,%s,'rendering') RETURNING id""",
            (project_id, plan.title, plan.summary),
        ).fetchone()["id"]
        revision = 1
    protect(previous, plan, seconds)
    serialized = plan.model_dump(mode="json")
    version = conn.execute(
        """INSERT INTO edit_versions(project_id,story_id,revision,parent_version_id,
        source_message_id,plan,plan_hash,schema_version,change_summary,constraints)
        VALUES (%s,%s,%s,%s,%s,%s,%s,1,%s,%s) RETURNING id""",
        (
            project_id,
            story_id,
            revision,
            parent,
            message["id"],
            jsonb(serialized),
            canonical_hash(serialized),
            changes(previous, plan),
            jsonb({"source": source, "protect_seconds": seconds}),
        ),
    ).fetchone()["id"]
    conn.execute("UPDATE stories SET status='rendering' WHERE id=%s", (story_id,))
    conn.execute("UPDATE projects SET updated_at=now() WHERE id=%s", (project_id,))
    job = enqueue(conn, project_id, "render_version", {"version_id": str(version)}, str(version), "render")
    return {"story_id": story_id, "version_id": version, "job_id": job["id"], "revision": revision}


def requested_lock(text):
    match = re.search(
        r"\b(?:первые|первых|первую|first)\s+(пять|five|\d{1,6}(?:[.,]\d{1,3})?)"
        r"\s*(?:сек(?:унд[ауы]?)?|с|s|secs?|seconds?)\b",
        text,
        re.I,
    )
    if not match:
        return 0
    amount = match[1].casefold()
    return 5 if amount in ("пять", "five") else float(amount.replace(",", "."))


def roof_scenes(request, scenes):
    if not re.search(r"крыш[иеуыа]|roof(?:top)?", request, re.I) or not re.search(
        r"финальн|последн|final|last|ending", request, re.I
    ):
        return None
    matches = [s for s in scenes if re.search(r"крыш[иеуыа]|roof(?:top)?", s["description"], re.I)]
    if not matches:
        raise EditError("No rooftop scene was found. Add matching footage and analyze it first.")
    return matches


def validate_revision(previous, plan, seconds, roofs, request):
    protect(previous, plan, seconds)
    if roofs is not None:
        last = plan.clips[-1]
        if not any(
            str(s["asset_id"]) == str(last.asset_id)
            and s["start_us"] <= round(last.start * 1e6)
            and s["end_us"] >= round(last.end * 1e6)
            for s in roofs
        ):
            raise EditError("The final clip must come from an observed rooftop scene.")
        if previous and plan.clips[:-1] != previous.clips[:-1]:
            raise EditError("Only replace the final clip.")
    if re.search(r"убери эффект в конце|remove (?:the )?(?:last|final) effect", request, re.I):
        if plan.clips[-1].effect != "none":
            raise EditError("Remove the effect on the last clip.")
