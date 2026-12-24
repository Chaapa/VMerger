import hashlib
import json
import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .music_search import Style


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Scene(StrictModel):
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)
    description: str = Field(min_length=1, max_length=2000)
    speech: str = Field(default="", max_length=5000)

    @model_validator(mode="after")
    def ordered(self):
        if self.end <= self.start:
            raise ValueError("Scene end must follow start")
        return self


class Analysis(StrictModel):
    scenes: list[Scene] = Field(min_length=1, max_length=40)


MAX_CLIPS = 300
TALK_STYLES = ("friends", "vlog", "extended")


class Montage(StrictModel):
    style: Literal["friends", "highlights", "cinematic", "vlog", "party", "memories", "extended"] = "friends"
    target_seconds: int = Field(default=900, ge=1, le=3600, strict=True)
    # None requests automatic selection. An empty list explicitly keeps location sound only.
    tracks: list[UUID] | None = Field(default=None, max_length=6)
    music_style: Style | None = Field(default=None, exclude_if=lambda value: value is None)
    model: Literal["2b", "4b", "8b"] | None = Field(default=None, exclude_if=lambda value: value is None)
    review: bool = Field(default=True, strict=True, exclude_if=lambda value: value)
    reuse_analysis: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    # Stamped by the on-device planner. Keep previously saved versions reproducible.
    mastered: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    full_review: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    # Opt in at creation. Reopening an older version must not add pictures or titles.
    story_mode: Literal["classic", "linear", "story"] = Field(
        default="classic", exclude_if=lambda value: value == "classic"
    )
    title_style: Literal["atlas", "quiet", "off"] = Field(
        default="atlas", exclude_if=lambda value: value == "atlas"
    )
    cut_style: Literal["off", "auto", "pulse", "observe", "playful"] = Field(
        default="off", exclude_if=lambda v: v == "off"
    )
    use_collection: bool = Field(default=False, strict=True, exclude_if=lambda v: not v)
    outtakes: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    clean_voice: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    stabilize: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    full_hd: bool = Field(default=True, strict=True)
    phone_copy: bool = Field(default=True, strict=True)
    # Only this explicit public attribution may be copied into an export.
    credits: str = Field(default="", max_length=3000, pattern=r"^[^\x00]*$")

    @model_validator(mode="after")
    def unique_tracks(self):
        if self.tracks and len(self.tracks) != len(set(self.tracks)):
            raise ValueError("Choose each track only once")
        return self


class Cutaway(StrictModel):
    """Silent insert. Offset is relative to the dialogue. Default to the speaking camera."""

    asset_id: UUID | None = Field(default=None, exclude_if=lambda v: v is None)
    memory: bool = Field(default=False, strict=True, exclude_if=lambda v: not v)
    bridge: Literal["", "J", "L"] = Field(default="", exclude_if=lambda v: not v)
    start: float = Field(ge=0, allow_inf_nan=False)
    offset: float = Field(ge=0, allow_inf_nan=False)
    seconds: float = Field(ge=0.5, le=8, allow_inf_nan=False)


class Clip(StrictModel):
    asset_id: UUID
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)
    effect: Literal["none", "warm", "monochrome", "fade", "night"] = "none"
    focus: Literal["natural", "dialogue", "scenery", "recording", "music"] = "natural"
    chapter: str = Field(default="", max_length=80)
    card: str = Field(
        default="", max_length=38, pattern=r"^[a-zA-Zа-яА-ЯЁё0-9 ·–-]*$", exclude_if=lambda v: not v
    )
    role: Literal["", "place", "chapter", "teaser", "return", "ending"] = Field(
        default="", exclude_if=lambda v: not v
    )
    speech_warning: bool = Field(default=False, strict=True, exclude_if=lambda v: not v)
    dip: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    continuous: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    edit: Literal["", "match", "contrast", "detail", "hold"] = Field(default="", exclude_if=lambda v: not v)
    pause_score: bool = Field(default=False, strict=True, exclude_if=lambda v: not v)
    cutaways: list[Cutaway] = Field(default_factory=list, max_length=2, exclude_if=lambda value: not value)
    music_start: float = Field(
        default=0, ge=0, le=3600, allow_inf_nan=False, exclude_if=lambda value: not value
    )
    # One-based index into the already validated playlist, only at chapter boundaries.
    cue: int | None = Field(default=None, ge=1, le=6, strict=True, exclude_if=lambda value: value is None)


class Act(StrictModel):
    """Public outline. Keep the directing notes and all speech in memory only."""

    heading: str = Field(max_length=46, pattern=r"^[a-zA-Zа-яА-ЯЁё0-9 ·–-]+$")
    purpose: Literal["opening", "setup", "journey", "peak", "payoff", "ending"]
    mood: Literal["warm", "calm", "drive"]
    cast: int = Field(default=0, ge=0, le=12, strict=True)
    teaser: bool = False


class StoryPlan(StrictModel):
    title: str = Field(min_length=1, max_length=140)
    summary: str = Field(max_length=2000)
    clips: list[Clip] = Field(min_length=1, max_length=MAX_CLIPS)
    music_asset_id: UUID | None = None
    music_gain: float = Field(default=0.12, ge=0, le=0.25, allow_inf_nan=False)
    montage: Montage | None = None
    script: list[Act] = Field(default_factory=list, max_length=24, exclude_if=lambda value: not value)

    def soundtrack(self) -> list[str]:
        if self.montage:
            return [str(key) for key in self.montage.tracks or []]
        return [str(self.music_asset_id)] if self.music_asset_id else []

    def source_ids(self) -> set[str]:
        inserts = {str(v.asset_id) for c in self.clips for v in c.cutaways if v.asset_id}
        return {str(c.asset_id) for c in self.clips}.union(inserts, self.soundtrack())


class ProjectPlan(StrictModel):
    stories: list[StoryPlan] = Field(min_length=1, max_length=6)


class MusicChoice(StrictModel):
    music_asset_id: UUID | None = None
    additional_tracks: list[UUID] = Field(default_factory=list, max_length=5)
    rationale: str = Field(max_length=1000)
    search_style: Style | None = None


class Review(StrictModel):
    approved: bool
    issues: list[str] = Field(max_length=20)


def canonical_hash(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def check_music(keys, assets):
    for key in keys:
        music = assets.get(str(key))
        if not music or music["kind"] != "audio" or not music["metadata"].get("license_confirmed"):
            raise ValueError("Music must come from the project's licensed library")


def validate_plan(plan: StoryPlan, assets: dict, max_duration: float) -> float:
    total = 0.0
    check_music(plan.soundtrack(), assets)
    occupied = {}
    for selected in plan.clips:
        occupied.setdefault(selected.asset_id, []).append((selected.start, selected.end))
    for clip in plan.clips:
        if clip.cue is not None and (
            not plan.montage or not clip.chapter or clip.cue > len(plan.soundtrack())
        ):
            raise ValueError("A music cue needs a chapter and a track in this montage")
        if clip.music_start:
            if (
                not clip.cue
                or clip.music_start >= assets[plan.soundtrack()[clip.cue - 1]]["duration_us"] / 1e6
            ):
                raise ValueError("A music start needs a valid track and an in-range offset")
        asset = assets.get(str(clip.asset_id))
        if not asset or asset["kind"] != "video":
            raise ValueError("Clip must reference a video in this project")
        duration = asset["duration_us"] / 1_000_000
        if clip.end <= clip.start or clip.end > duration + 0.001:
            raise ValueError("Clip range exceeds its source")
        if clip.end - clip.start < 0.25:
            raise ValueError("Clip must be at least 250 ms")
        previous = 0
        for view in clip.cutaways:
            owner = view.asset_id or clip.asset_id
            donor = assets.get(str(owner))
            if (
                not plan.montage
                or clip.focus not in ("dialogue", "recording")
                or not donor
                or donor["kind"] != "video"
                or not asset["metadata"].get("has_audio")
                or view.offset < previous - 1e-6
                or view.offset + view.seconds > clip.end - clip.start + 1e-6
                or view.start + view.seconds > donor["duration_us"] / 1e6 + 1e-6
                or any(
                    view.start < b - 1e-6 and view.start + view.seconds > a + 1e-6
                    for a, b in occupied.get(owner, ())
                )
            ):
                raise ValueError("A cutaway needs unused footage and must fit its spoken clip")
            occupied.setdefault(owner, []).append((view.start, view.start + view.seconds))
            previous = view.offset + view.seconds
        total += clip.end - clip.start
    if total > max_duration + 1e-7:
        raise ValueError("Output exceeds configured duration budget")
    if plan.montage and (plan.music_asset_id or plan.montage.tracks is None):
        raise ValueError("A montage needs a resolved playlist instead of a single track")
    return total


def normalize_embedding(values: list[float]) -> list[float]:
    if len(values) != 768 or not all(math.isfinite(x) for x in values):
        raise ValueError("Embedding must contain 768 finite values")
    norm = math.sqrt(sum(x * x for x in values))
    if norm < 1e-10:
        raise ValueError("Zero embedding is invalid")
    return [x / norm for x in values]
