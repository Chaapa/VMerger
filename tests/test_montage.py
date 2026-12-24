import hashlib
import json
import math
import wave
from array import array
from collections import Counter
from uuid import uuid4

import pytest
from pydantic import ValidationError

from vmerger import edits, film, jobs, montage, pipeline, signals, soundtracks
from vmerger.config import settings
from vmerger.contracts import MAX_CLIPS, Montage, validate_plan
from vmerger.signals import Signals


def footage(count):
    return {str(uuid4()): {"kind": "video", "duration_us": 60_000_000, "metadata": {}} for _ in range(count)}


def test_ending_uses_a_clear_window_without_repeating_the_previous_clip():
    signal = Signals([1.3] * 5 + [0.1] * 5 + [1.1] * 5 + [0.3] * 5, [])
    assert montage._ending(signal, 0, 20, 3.8, 16) == 1
    assert 10 <= montage._ending(signal, 5, 20, 3.8, 16) <= 11


def test_short_tail_is_shared_and_only_used_sources_are_reported():
    assets = footage(4)
    moments = [montage.Moment(k, 0, 4, 0.2, 0) for k in assets]
    plan = montage.compose("Sample", Montage(target_seconds=9, full_hd=False, tracks=[]), moments)
    assert validate_plan(plan, assets, 9) == pytest.approx(9)
    assert min(c.end - c.start for c in plan.clips) >= 1.65
    assert f"{len(plan.source_ids())} sources" in plan.summary


def test_scenic_edits_move_to_the_measured_grid_without_changing_duration():
    assets = footage(10)
    music = str(uuid4())
    moments = [montage.Moment(k, 0, 12, 1, 0) for k in assets]
    assets[music] = {"kind": "audio", "metadata": {"license_confirmed": True}}
    options = Montage(target_seconds=25, tracks=[music])
    story = montage.compose("Rhythm", options, moments, beats={music: 0.5})
    assert story.clips[0].end - story.clips[0].start == pytest.approx(4)
    assert validate_plan(story, assets, 25) == pytest.approx(25)


@pytest.mark.integration
def test_measured_beat_and_returning_track_crossfade(tmp_path):
    paths = {}
    assets = {}
    for key, frequency in (("low", 100), ("high", 150)):
        paths[key] = tmp_path / (key + ".wav")
        # Half-second pulses. Two seconds in, the first song changes pitch, so
        # restarting that song from zero would produce a different final cue.
        with wave.open(str(paths[key]), "wb") as stream:
            stream.setparams((1, 2, 4000, 0, "NONE", ""))
            pcm = array(
                "h",
                (
                    int(
                        (19000 if i % 2000 < 300 else 1000)
                        * math.sin(
                            2 * math.pi * (130 if key == "low" and i >= 8000 else frequency) * i / 4000
                        )
                    )
                    for i in range(4000 * 8)
                ),
            )
            stream.writeframes(pcm.tobytes())
        assets[key] = {"duration_us": 8_000_000}
        assert signals.tempo(paths[key]) == pytest.approx(0.5, abs=0.01)
    rate = film.RATE
    cues = [(0, "low"), (2 * rate, "high"), (4 * rate, "low"), (6 * rate, None)]
    score = film._score(cues, paths, assets, tmp_path)
    samples = array("h", score.read_bytes())[::2]
    assert len(samples) == 6 * rate

    def energy(start, frequency):
        samples_at = samples[start * rate : start * rate + rate]
        return abs(sum(v * math.sin(2 * math.pi * frequency * i / rate) for i, v in enumerate(samples_at)))

    assert energy(0, 100) > 10 * energy(0, 150)
    assert energy(1, 100) > 1e6 and energy(1, 150) > 1e6
    assert energy(2, 150) > 10 * energy(2, 100)
    assert energy(4, 130) > 10 * max(energy(4, 100), energy(4, 150))


def test_shelf_rejects_non_hash_names_and_changed_content(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "soundtrack_dir", tmp_path)
    index = tmp_path / "playlist.json"
    song = {"name": "Fixture", "credit": "Original", "sha256": "../secret"}
    index.write_text(json.dumps([song]))
    assert not soundtracks.shelf()
    song["sha256"] = hashlib.sha256(b"authorized").hexdigest()
    index.write_text(json.dumps([song]))
    path = tmp_path / (song["sha256"] + ".mp3")
    path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        soundtracks.read_song(soundtracks.shelf()[0])


@pytest.mark.integration
def test_saved_song_import_requires_rights(client, project, videos, tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "soundtrack_dir", tmp_path)
    content = videos[1].read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    song = {"name": "Fixture", "credit": "Authorized public credit", "sha256": digest}
    (tmp_path / "playlist.json").write_text(json.dumps([song]))
    (tmp_path / (digest + ".mp3")).write_bytes(content)
    assert client.get("/api/config").json()["saved_songs"] == [song]
    url = f"/api/projects/{project['id']}/saved-music"
    body = {"sha256": digest, "rights_confirmed": False}
    assert client.post(url, json=body).status_code == 422
    body["rights_confirmed"] = True
    assert client.post(url, json={**body, "sha256": "0" * 64}).status_code == 404
    result = client.post(url, json=body)
    assert result.status_code == 201
    assert result.json()["metadata"]["public_credit"] == song["credit"]


def test_long_film_respects_order_budget_and_real_source_ranges():
    assets = footage(84)
    observations = Signals([1.0] * 60, ([-47.0] * 5 + [-19.0] * 5) * 30 + [-60.0] * 300)
    moments = [m for k in assets for m in montage.local_moments(k, 60, observations)]
    rows = montage.catalog(moments, "friends")
    assert len(rows) == 240
    assert len({x["source"] for x in rows}) == len(assets)
    plan = montage.compose(
        "Road trip", Montage(tracks=[]), moments, signals=dict.fromkeys(assets, observations)
    )
    assert validate_plan(plan, assets, 900) == pytest.approx(900)
    assert 60 < len(plan.clips) <= MAX_CLIPS
    assert len(plan.source_ids()) >= 60
    assert sum(bool(c.chapter) for c in plan.clips) >= 18
    order = {k: i for i, k in enumerate(assets)}
    tail = {}
    last = -1
    for clip in plan.clips:
        key = str(clip.asset_id)
        assert tail.get(key, 0) <= clip.start
        assert last <= order[key]
        last = order[key]
        tail[key] = clip.end
        assert (clip.end - clip.start) * 50 == pytest.approx(round((clip.end - clip.start) * 50))


def test_styles_change_pacing_and_do_not_pad_short_projects():
    assets = footage(50)
    moments = [montage.Moment(k, 0, 14, 1.0, 0.0) for k in assets]
    counts = []
    for style in ("highlights", "friends", "cinematic"):
        options = Montage(style=style, target_seconds=90, tracks=[], full_hd=False)
        plan = montage.compose("Pacing", options, moments)
        assert validate_plan(plan, assets, 90) == pytest.approx(90)
        counts.append(len(plan.clips))
        short = montage.compose("Short", options, moments[:1])
        assert len(short.clips) == 1 and short.clips[0].end == 14
    assert counts[0] > counts[1] > counts[2]


def test_director_keeps_complete_banter_and_cannot_invent_ranges():
    assets = footage(1)
    key = next(iter(assets))
    scenes = [
        dict(asset_id=key, start_us=0, end_us=8_000_000, description="Shaky", search_text="Shaky "),
        dict(
            asset_id=key,
            start_us=8_000_000,
            end_us=26_000_000,
            description="Шутка и реакция",
            search_text="Шутка и реакция Всё сняли?",
        ),
    ]
    moments = montage.observed_moments(scenes, assets)
    rows = montage.catalog(moments, "friends")
    choice = montage.Selection(title="Friends", summary="Reaction", favorites=[1], exclude=[0])
    montage.check_selection(choice, rows)
    options = Montage(target_seconds=20, tracks=[])
    story = montage.compose("Trip", options, moments, selection=choice)
    assert [(c.start, c.end, c.focus) for c in story.clips] == [(8, 26, "dialogue")]
    with pytest.raises(jobs.EditError):
        montage.compose("Trip", Montage(target_seconds=10, tracks=[]), moments, selection=choice)
    for ids in ([0], [2]):
        with pytest.raises(jobs.EditError):
            montage.check_selection(choice.model_copy(update={"favorites": ids}), rows)


def test_playlist_rights_locks_and_explicit_silence():
    assets = footage(1)
    key = next(iter(assets))
    licensed, other = str(uuid4()), str(uuid4())
    for k in (licensed, other):
        assets[k] = {
            "kind": "audio",
            "original_name": "hip hop.mp3",
            "metadata": {"license_confirmed": k == licensed},
        }
    auto = montage.resolve_tracks(Montage(), assets)
    assert list(map(str, auto.tracks)) == [licensed]
    assert not montage.resolve_tracks(Montage(tracks=[]), assets).tracks
    for unusable in (key, other, uuid4()):
        with pytest.raises(ValueError):
            montage.resolve_tracks(Montage(tracks=[licensed, unusable]), assets)
    with pytest.raises(ValidationError):
        Montage(tracks=[licensed, licensed])
    story = montage.compose("Trip", auto, [montage.Moment(key, 0, 12, 1, 1)])
    modified = story.model_copy(deep=True)
    modified.montage.tracks = []
    with pytest.raises(edits.Conflict):
        edits.protect(story, modified, 5)
    modified = story.model_copy(deep=True)
    modified.clips[0].focus = "scenery"
    with pytest.raises(edits.Conflict):
        edits.protect(story, modified, 5)


@pytest.mark.integration
def test_offline_montage_two_exports_revision_and_safe_metadata(client, project, videos, monkeypatch):
    monkeypatch.setattr(settings(), "edit_mode", "local_edit")

    def no_provider(*args, **kwargs):
        pytest.fail("A local montage must never contact an AI or catalog provider")

    monkeypatch.setattr(pipeline.music_search, "search", no_provider)
    base = f"/api/projects/{project['id']}"
    paths, wav = videos
    for p in paths:
        assert client.post(base + "/assets?name=" + p.name, content=p.read_bytes()).status_code == 201
    music = client.post(
        base + "/assets?name=track.wav&license_note=PRIVATE_NOTE", content=wav.read_bytes()
    ).json()
    body = {
        "request_id": str(uuid4()),
        "text": "friends",
        "local_montage": True,
        "montage": {"target_seconds": 8, "full_hd": False, "credits": "PUBLIC_CREDIT"},
    }
    for bad in ({"target_seconds": 3600}, {"tracks": [str(uuid4())]}, None):
        assert client.post(base + "/messages", json={**body, "montage": bad}).status_code == 422
    first = client.post(base + "/messages", json=body)
    assert first.status_code == 202, first.text
    assert client.post(base + "/messages", json=body).json()["id"] == first.json()["id"]
    for kind in ("build_project", "render_version"):
        job = jobs.claim(("render",))
        assert job["kind"] == kind
        pipeline.process(job, no_provider)
    snapshot = client.get(base).json()
    assert not snapshot["ai_calls"]
    assert snapshot["edit_versions"][0]["plan"]["montage"]["tracks"] == [music["id"]]
    assert {x["purpose"]: x["profile"]["height"] for x in snapshot["renders"]} == {
        "export": 720,
        "preview": 480,
    }
    for render in snapshot["renders"]:
        assert abs(render["duration_us"] - 4_000_000) < 100000
        data = client.get(base + "/objects/" + render["storage_object_id"]).content
        assert data.index(b"moov") < data.index(b"mdat")
        assert b"PRIVATE_NOTE" not in data and b"PUBLIC_CREDIT" in data
        assert (b"Chapter 01" in data) == (render["purpose"] == "export")
    story = snapshot["stories"][0]
    body.update(
        story_id=story["id"],
        context_version_id=story["current_version_id"],
        request_id=str(uuid4()),
        montage={
            "style": "highlights",
            "target_seconds": 3,
            "tracks": [],
            "phone_copy": False,
            "full_hd": False,
        },
    )
    assert client.post(base + "/messages", json=body).status_code == 202
    monkeypatch.setattr(pipeline.signals, "scan", no_provider)
    for _ in range(2):
        pipeline.process(jobs.claim(("render",)), no_provider)
    latest = client.get(base).json()
    assert latest["edit_versions"][-1]["parent_version_id"] == story["current_version_id"]
    assert Counter(r["purpose"] for r in latest["renders"]) == {"export": 2, "preview": 1}
    assert [r["storage_object_id"] for r in latest["renders"][:2]] == [
        r["storage_object_id"] for r in snapshot["renders"]
    ]
