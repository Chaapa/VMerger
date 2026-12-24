"""Creative tools must only use real handles and licensed, project-scoped audio."""

import hashlib
from array import array
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from scripts import install_music
from vmerger import (
    continuity,
    contracts,
    creative,
    direction,
    edits,
    film,
    jobs,
    media,
    mix_review,
    montage,
    musicbank,
    offline_ai,
    offline_runtime,
    outtakes,
    pipeline,
    screenplay,
    soundtrack,
    studio,
    vision,
)
from vmerger.config import settings
from vmerger.offline_ai import Line, Window

A, B, C, D, E, F = [str(uuid4()) for _ in range(6)]


def shot(key, start=3, end=8, focus="scenery", **kw):
    return contracts.Clip(asset_id=key, start=start, end=end, focus=focus, **kw)


def plan(*clips, mode="auto"):
    return contracts.StoryPlan(
        title="Trip",
        summary="",
        clips=clips,
        montage=contracts.Montage(
            story_mode="story", cut_style=mode, tracks=[F], full_hd=False, mastered=True, full_review=True
        ),
    )


def source(k, *lines, motion=0.15):
    frame = direction.Frame(0.9, motion, 55, 115)
    w = Window(k, 0, 45, 45, Path("empty"), list(lines), frames=(frame,) * 45, dense=(frame,) * 180)
    return studio.Source([w], list(lines), (), 45)


def test_treatment_respects_explicit_style_and_evidence():
    acts = [SimpleNamespace(heading=c, purpose="walk", mood="warm") for c in ("Town", "Bay")]
    report = {"script": SimpleNamespace(acts=acts, chapters=["01", "02"])}
    m = [
        montage.Moment(A, 0, 5, 1, 1, highlight=True, chapter="01"),
        montage.Moment(B, 9, 13, 1, 0, chapter="02"),
        montage.Moment(C, 0, 5, 1, 0),
    ]

    def vote(prompt, sheet, schema):
        assert "Town" in prompt and schema["properties"]["rest"]["enum"] == [0, 1, 2]
        return '{"approach":"observe","build":1,"rest":2}'

    new = creative.treatment(vote, report, m, contracts.Montage(cut_style="playful"), "funny")
    assert report["approach"] == "playful" and new[0].quality > m[0].quality
    assert new[0].energy > new[1].energy and new[2].energy == m[2].energy
    assert [a.mood for a in acts] == ["drive", "calm"]
    new = creative.treatment(
        lambda *_: '{"approach":"pulse","build":0,"rest":0}',
        report,
        m,
        contracts.Montage(cut_style="auto"),
        "",
    )
    assert report["approach"] == "pulse" and new[2].energy == m[2].energy


def test_picture_audition_does_not_move_story_or_dialogue(monkeypatch, tmp_path):
    clips = [
        shot(A, chapter="01", card="Сеул", role="place"),
        shot(B),
        shot(C),
        shot(D),
        shot(E, 3, 11, "dialogue"),
    ]
    story = plan(*clips)
    src = {
        k: source(k, motion=v) for k, v in zip((A, B, C, D, E), (0.1, 0.64, 0.06, 0.22, 0.05), strict=True)
    }
    src[E] = source(E, Line(4, 8, "a private line"))
    src[E].reactions = ((8.0, 1.0, 1.0),)
    vectors = {
        id(c): v
        for c, v in zip(story.clips, [(1, 0), (0, 1), (0.72, 0.694), (0.72, 0.694), (1, 0)], strict=True)
    }
    monkeypatch.setattr(vision, "descriptors", lambda *a: vectors)

    def board(root, shots, sources):
        assert len(shots) == 6 and [s.key for s in shots[:3]] == [B, C, D]
        assert sorted(s.key for s in shots[3:]) == sorted((B, C, D))
        return root / "two.jpg"

    monkeypatch.setattr(studio, "_board", board)

    def ask(prompt, sheet, schema):
        if sheet:
            assert sheet.name == "two.jpg"
            return '{"choice":"alternate","pacing":"linger"}'
        assert "a private line" in prompt
        return '{"quiet":1,"reaction":1}'

    report = {"approach": "pulse"}
    creative.polish(ask, story, src, report, outtakes.occupied(story), tmp_path, tmp_path, lambda _: None)
    assert report["alternates"] == report["reordered"] == report["retimed"] == 1
    assert report["rests"] == 1 and story.clips[-1].pause_score
    assert str(story.clips[0].asset_id) == A and story.clips[0].card == "Сеул"
    assert story.clips[-1].start == 3 and story.clips[-1].end == 11
    assert sum(c.end - c.start for c in story.clips) == pytest.approx(28)
    assert "private" not in story.model_dump_json()
    locked = story.model_copy(deep=True)
    locked.clips[0].edit = "detail"
    with pytest.raises(edits.Conflict):
        edits.protect(story, locked, 2)
    legacy = plan(shot(A), shot(B), mode="off")
    before = legacy.model_dump()
    creative.polish(None, legacy, {}, {}, {}, tmp_path, tmp_path, None)
    assert legacy.model_dump() == before


def test_motion_match_and_safe_handles(monkeypatch, tmp_path):
    bits = 0x9B1C42EDE38D471D
    frames = [SimpleNamespace(signature=bits >> i) for i in range(4)]
    assert creative._pan(frames) == 1 and creative._pan(frames[::-1]) == -1
    assert creative._pan(frames[:1]) == 0
    st = plan(shot(A), shot(B, dip=True), shot(C))
    src = {k: source(k) for k in (A, B, C)}
    monkeypatch.setattr(
        vision,
        "descriptors",
        lambda views, *_: dict(zip(map(id, views), [(1, 0), (0.7, 0.714), (0.7, 0.714)], strict=True)),
    )
    report = {"approach": "observe"}
    taken = outtakes.occupied(st)
    creative.picture(None, st, src, report, taken, tmp_path, tmp_path, None)
    assert st.clips[1].continuous and not st.clips[1].dip and st.clips[1].edit == "match"
    assert st.clips[2].edit == "detail"
    taken[A].append((8.1, 10))
    assert not creative._pace(st.clips, "build", src, taken, 30)
    src[C].lines = [Line(8.15, 9, "No cutting this line")]
    assert not creative._pace(st.clips, "linger", src, taken, 30)
    assert not creative._pace(st.clips, "even", src, taken, 30)


@pytest.mark.parametrize("kind", ["J", "L"])
def test_split_edit_borrows_only_picture_and_respects_laughter(kind):
    view, talk = shot(A), shot(B, 2, 11, "dialogue")
    src = {A: source(A), B: source(B, Line(2, 10, "dialogue"))}
    taken = outtakes.occupied(plan(view, talk))
    src[B].reactions = ((2 if kind == "J" else 10.4, 1, 1),)
    assert not creative._bridge(view, talk, kind, src, taken)
    src[B].reactions = ()
    src[A].lines = [Line(0, 12, "not available")]
    assert not creative._bridge(view, talk, kind, src, taken)
    src[A].lines = []
    assert creative._bridge(view, talk, kind, src, taken)
    insert = talk.cutaways[0]
    assert insert.bridge == kind and insert.asset_id == view.asset_id
    assert (talk.start, talk.end) == (2, 11)
    assert insert.offset == pytest.approx(0 if kind == "J" else 9 - insert.seconds)
    assert insert.start == pytest.approx(view.end if kind == "J" else view.start - insert.seconds)
    assert not creative._bridge(view, talk, kind, src, taken)


def test_silence_and_gain_keep_time(tmp_path):
    st = plan(shot(A), shot(B, 3, 8, "dialogue", pause_score=True), shot(C))
    path = tmp_path / "gain"
    mix_review.envelope(st, 15 * mix_review.RATE, path)
    gain = array("f", path.read_bytes())
    assert gain[370] == 1 and 0 < gain[440] < 1 and max(gain[500:1000]) == 0
    assert 0 < gain[1090] < 1 and gain[1170] == 1
    raw = tmp_path / "excerpt.pcm"
    media.run(media.command() + ["-f", "lavfi", "-i", "sine=frequency=500:duration=2", *film.RAW, str(raw)])
    before = raw.read_bytes()
    film._level_cue(raw, tmp_path)
    assert len(before) == raw.stat().st_size and max(array("h", raw.read_bytes())) > max(array("h", before))
    raw.write_bytes(bytes(len(before)))
    film._level_cue(raw, tmp_path)
    assert not any(raw.read_bytes())


def test_vision_missing_and_corrupt_weights(monkeypatch, tmp_path):
    clip = shot(A, 40, 44)
    src = {A: source(A)}
    assert vision.cell(clip, src) == (Path("empty"), 5)
    assert vision.descriptors([clip], src, tmp_path, tmp_path) == {}
    (tmp_path / "dinov2-small.onnx").write_bytes(b"bad")
    monkeypatch.setattr(vision, "installed", lambda *_: True)
    assert vision.descriptors([clip], src, tmp_path, tmp_path) == {}


def record(n, content, seconds=32):
    return musicbank.Recording(
        name=f"Artist {n} — Cue",
        genre="hip hop",
        credit=f"Public credit {n}",
        sha256=hashlib.sha256(content).hexdigest(),
        seconds=seconds,
        url=f"https://audionautix.com/Music/Sample{n}.mp3",
    )


def test_catalog_rotation_and_finite_pool():
    songs = musicbank.catalog()
    assert len(songs) >= 125 and len({s.genre for s in songs}) >= 35
    assert all("https://" in s.credit for s in songs)
    options = contracts.Montage(music_style="korean", target_seconds=330)
    recent = []
    for seed in range(12):
        assets = {}
        keys, additions = musicbank.shortlist(assets, options, "", songs, recent, seed, 44)
        assert len(keys) == 10 and len(set(keys)) == 10
        assert all(assets[k]["sha256"] not in recent for k in keys)
        assert len({additions[k].genre for k in keys}) >= 4
        recent[0:0] = [additions[k].sha256 for k in keys[:3]]
    project = {
        A: {"kind": "video"},
        B: {"kind": "audio", "metadata": {"license_confirmed": False}},
        C: {
            "kind": "audio",
            "original_name": "hip hop.mp3",
            "metadata": {"license_confirmed": True},
            "sha256": songs[0].sha256,
            "duration_us": 30000000,
        },
    }
    ids, new = musicbank.shortlist(project, options, "", songs, [songs[0].sha256], "retry", 0)
    assert ids == [C] and not new
    ids, new = musicbank.shortlist({}, options, "", songs[:2], [s.sha256 for s in songs[:2]], "retry", 1)
    assert len(ids) == len(new) == 1


def test_installer_and_reader_verify_recordings(monkeypatch, tmp_path):
    payload = b"fixed recording"
    song = record(1, payload)
    with pytest.raises(ValueError):
        musicbank.Recording(**{**song.model_dump(), "url": "https://example.com/song.mp3"})
    monkeypatch.setattr(musicbank, "catalog", lambda: [song])
    monkeypatch.setattr(install_music, "catalog", lambda: [song])
    monkeypatch.setattr(settings(), "soundtrack_dir", tmp_path)
    assert not musicbank.available()
    assert install_music.install(tmp_path, verify=True) == 1
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, content=payload))) as cli:
        with pytest.raises(ValueError, match="Publisher"):
            install_music.fetch(cli, record(2, b"changed"), tmp_path.resolve())
        assert install_music.fetch(cli, song, tmp_path.resolve())
        assert not install_music.fetch(cli, song, tmp_path.resolve())
    assert musicbank.available() == [song] and not install_music.install(tmp_path, verify=True)
    root = tmp_path / "work"
    root.mkdir()
    assert musicbank.read(song, root).read_bytes() == payload
    (tmp_path / (song.sha256 + ".mp3")).write_bytes(b"tamper")
    with pytest.raises(jobs.EditError, match="changed"):
        musicbank.read(song, root)
    assert install_music.install(tmp_path, verify=True) == 1


def test_cue_candidate_overlap_and_reentry():
    st = plan(shot(A, cue=1), shot(B), shot(C))
    song = soundtrack.Track(100, 0.65, 0.3, 0.5, 0.1)
    st.clips[0].music_start = 500
    soundtrack.respot(st, [], {F: song})
    assert 0 <= st.clips[0].music_start < 100


@pytest.mark.integration
def test_two_completed_device_exports_use_fresh_music(client, project, videos, monkeypatch, tmp_path):
    cfg = settings()
    monkeypatch.setattr(cfg, "edit_mode", "on_device")
    monkeypatch.setattr(cfg, "soundtrack_dir", tmp_path)
    monkeypatch.setattr(offline_runtime, "ready", lambda p: True)
    songs = []
    for n in range(5):
        path = tmp_path / f"{n}.mp3"
        media.run(
            media.command()
            + ["-f", "lavfi", "-i", f"sine=frequency={250 + n * 40}:duration=32", "-b:a", "96k", str(path)]
        )
        song = record(n, path.read_bytes(), media.probe(path)["duration_us"] / 1e6)
        path.rename(tmp_path / (song.sha256 + ".mp3"))
        songs.append(song)
    monkeypatch.setattr(musicbank, "catalog", lambda: songs)

    def unexpected(*a, **kw):
        pytest.fail("Used external provider")

    def analyze(assets, *a, **kw):
        return [montage.Moment(k, 0, 2, 1.0, 0) for k, v in assets.items() if v["kind"] == "video"]

    monkeypatch.setattr(offline_ai, "analyze", analyze)
    base = f"/api/projects/{project['id']}"
    files, _ = videos
    for v in files:
        assert client.post(base + "/assets?name=" + v.name, content=v.read_bytes()).status_code == 201

    def plays():
        known = {s.sha256 for s in songs}
        return [s for s in musicbank.history(project["id"]) if s in known]

    heard = plays()
    assert not heard
    for n in range(2):
        payload = {
            "text": "trip",
            "request_id": str(uuid4()),
            "on_device": True,
            "montage": {
                "target_seconds": 4,
                "full_hd": False,
                "phone_copy": False,
                "review": False,
                "tracks": None,
                "music_style": "hip hop",
                "use_collection": True,
                "credits": "Author's note",
            },
        }
        response = client.post(base + "/messages", json=payload)
        assert response.status_code == 202, response.text
        for kind in ("build_project", "render_version"):
            job = jobs.claim(("render",))
            assert job["kind"] == kind
            pipeline.process(job, unexpected)
            if kind == "build_project":
                assert plays() == heard
        snap = client.get(base).json()
        assert not snap["ai_calls"] and snap["renders"][0]["status"] == "ready"
        assert len([a for a in snap["assets"] if a["kind"] == "audio"]) == n + 1
        score = snap["edit_versions"][0]["plan"]["montage"]
        assert len(score["tracks"]) == 1
        assert "Public credit" in score["credits"] and "Author's note" in score["credits"]
        heard = plays()
        assert len(heard) == len(set(heard)) == n + 1


def test_second_pass_moves_end_from_loud_attack_to_next_pause():
    src = source(A, Line(5, 9.85, "Take it!"), Line(10.3, 11, "Really?"), Line(11, 11.8, "Yes."))
    src.levels = tuple(-11 if 195 <= i <= 235 else -24 for i in range(900))
    clip = shot(A, 3, 10, "dialogue")
    assert continuity._live_tail(clip, src) == pytest.approx(12.25)
    other = shot(A, 10.8, 14)
    st = plan(clip, *[shot(str(uuid4())) for _ in range(8)], other)
    report = {}
    continuity._close_replies(st.clips, {A: src}, report)
    assert clip.end == 10 and not report
    st.clips.pop()
    total = sum(x.end - x.start for x in st.clips)
    continuity._close_replies(st.clips, {A: src}, report)
    assert report["live_replies"] == 1 and clip.end == pytest.approx(12.25)
    assert sum(x.end - x.start for x in st.clips) == pytest.approx(total)
    assert min(x.end - x.start for x in st.clips[1:]) >= 4.48
    assert continuity._live_tail(clip, src) is None
    src.levels = ()
    assert continuity._live_tail(clip, src) is None


def test_picture_retime_uses_whole_beats():
    st = plan(shot(A, cue=1), shot(B), shot(C), shot(D))
    src = {k: source(k) for k in (A, B, C, D)}
    song = soundtrack.Track(100, 0.65, 0.3, 0.5, 0.1)
    report = {"approach": "pulse", "cue_beats": soundtrack.cue_beats(st, {F: song})}
    assert report["cue_beats"] == {1: 0.5}
    assert creative._pace(st.clips[1:3], "build", src, outtakes.occupied(st), 30, 0.5)
    assert st.clips[1].end == 8.5 and st.clips[2].end == 7.5


def test_establishing_view_uses_unclaimed_lead_in_only(monkeypatch, tmp_path):
    from contextlib import contextmanager

    st = plan(shot(A, 10, 13, chapter="Home", card="Сеул", role="return"), shot(B, 42, 45), shot(C, 0, 2))
    src = {k: source(k) for k in (A, B, C)}
    taken = outtakes.occupied(st)
    c = st.clips[0]
    st.clips[1].chapter = "Another place"
    assert all(k == A for k, _ in screenplay._location_views(c, st, src, taken))
    st.clips[1].chapter = ""
    taken[B].append((0, 21))
    opts = screenplay._location_views(c, st, src, taken)
    assert any(k == B for k, _ in opts)
    assert all(t >= 21 and t + 3 < 42 for k, t in opts if k == B)
    bonus = plan(shot(B, 0, 21))

    @contextmanager
    def server(*args, **kwargs):
        def ask(prompt, sheet, schema):
            assert "keypad" in prompt
            return '{"best":"' + "ABCDEF"[next(i for i, s in enumerate(sheet) if s.key == B)] + '"}'

        yield ask

    monkeypatch.setattr(offline_runtime, "local_server", server)
    monkeypatch.setattr(studio, "_board", lambda root, shots, sources: shots)
    monkeypatch.setattr(screenplay, "_label_board", lambda x, n: x)
    monkeypatch.setattr(creative, "polish", lambda *a: None)
    report = {}
    screenplay.establish(st, src, report, tmp_path, tmp_path, lambda *_: None, reserved=bonus)
    assert report["neighbor_views"] == report["establishing"] == 1
    assert str(c.asset_id) == B and c.start >= 21 and c.end < 42 and c.card == "Сеул"
    assert c.end - c.start == pytest.approx(3)


def test_descriptor_pipeline_deduplicates_views_and_rejects_bad_rows(tmp_path, monkeypatch):
    sheet = tmp_path / "board.jpg"
    media.run(
        media.command() + ["-f", "lavfi", "-i", "testsrc2=s=768x288:r=1:d=1", "-frames:v", "1", str(sheet)]
    )
    src = source(A)
    from dataclasses import replace

    src.windows = [replace(src.windows[0], sheet=sheet)]
    c1, c2, c3 = shot(A, 0, 2), shot(A, 3, 5), shot(A, 40, 44)
    clips = [c1, c2, c3]
    payload = b"test model"
    (tmp_path / "dinov2-small.onnx").write_bytes(payload)
    monkeypatch.setattr(vision, "DIGEST", hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(vision, "installed", lambda *_: True)
    import json

    output = [
        json.dumps([1] + [0] * 383).encode() + b"\n" + json.dumps([0, 1] + [0] * 382).encode(),
        b"[]",
        b"bad",
    ]
    real = media.run

    def run(args, *a, **kw):
        if "-I" not in args:
            return real(args, *a, **kw)
        assert Path(args[-1]).stat().st_size == 2 * 224 * 224 * 3
        assert "-S" in args
        if not output:
            raise ValueError("Cancelled")
        return output.pop(0)

    monkeypatch.setattr(media, "run", run)
    result = vision.descriptors(clips, {A: src}, tmp_path, tmp_path)
    assert result[id(c1)] == result[id(c2)] != result[id(c3)]
    for _ in range(2):
        assert vision.descriptors(clips, {A: src}, tmp_path, tmp_path) == {}
    with pytest.raises(ValueError, match="Cancelled"):
        vision.descriptors(clips, {A: src}, tmp_path, tmp_path)
    assert not list(tmp_path.rglob("*.rgb"))


def test_playlist_prefers_genre_and_artist_variety():
    parts = [soundtrack.Chapter(i, 115, 0.5, 0.15) for i in range(3)]
    library = {k: soundtrack.Track(160, 0.55, 0.3, 0.55, 0) for k in (A, B, C, D)}
    genres = {A: "hip hop", B: "hip hop", C: "jazz", D: "jazz"}
    artists = {A: "group 1", B: "group 2", C: "group 3", D: "group 4"}
    seq = soundtrack.sequence(parts, library, set(), genres=genres, artists=artists)
    assert len({k for _, k in seq}) == len(seq) == 3
    assert all(genres[i] != genres[j] for (_, i), (_, j) in zip(seq, seq[1:]))


def test_non_linear_proposals_keep_title_and_speech_anchored():
    clips = [
        shot(A),
        shot(B),
        shot(C),
        shot(D, chapter="03", card="South"),
        shot(E),
        shot(F),
        shot(A, 9, 16, "dialogue"),
        shot(B, 12, 16),
    ]
    assert list(creative._runs(clips)) == [("", [1, 2]), ("03", [4, 5])]
    clips[1].speech_warning = True
    clips[4].continuous = True
    assert not list(creative._runs(clips))


def test_looping_transcript_cannot_chop_an_answer(tmp_path, monkeypatch):
    from dataclasses import replace

    question = "Which train goes to the city center?"
    s = source(
        A,
        Line(7, 8, question),
        Line(8, 9, "The green train!"),
        *[Line(t, t + 1, "The green train!") for t in (15, 17, 19, 21)],
    )
    s.windows = [replace(s.windows[0], sound=tmp_path / "realignment.wav")]
    talk = shot(A, 4, 16, "dialogue")
    fresh = [Line(14.85, 17, question), Line(17, 19, "The green train!")]
    assert continuity._looping(s, talk)
    assert not continuity._recover_exchange(talk, s, fresh[:1])
    assert not continuity._recover_exchange(talk, s, [Line(15, 18, "Who won?"), fresh[-1]])
    assert not continuity._recover_exchange(talk, s, [fresh[-1]])
    assert not continuity._recover_exchange(talk, s, [fresh[0], Line(21, 23, "Too late")])
    assert continuity._recover_exchange(talk, s, fresh)[0] > 4
    s.reactions = ((6, "laugh", 0.25),)
    assert continuity._recover_exchange(talk, s, fresh)[0] == 4
    st = plan(talk, *[shot(str(uuid4())) for _ in range(12)])
    total = sum(x.end - x.start for x in st.clips)
    report = {}
    calls = []
    monkeypatch.setattr(continuity, "_realign", lambda *_: fresh)
    continuity._close_replies(st.clips, {A: s}, report, tmp_path, tmp_path, calls.append)
    assert len(calls) == report["realigned_replies"] == 1
    assert talk.start == 4 and 19 < talk.end <= 20.85
    assert sum(x.end - x.start for x in st.clips) == pytest.approx(total)
    s.lines = s.lines[:2]
    assert not continuity._looping(s, talk)


def test_one_free_slot_keeps_other_music_available():
    rows = musicbank.catalog()[:8]
    assets = {}
    project = []
    for song in rows[:2]:
        key = str(uuid4())
        assets[key] = dict(
            kind="audio",
            sha256=song.sha256,
            original_name=song.name,
            duration_us=181000000,
            metadata=dict(license_confirmed=True, genre=song.genre),
        )
        project.append(song.sha256)
    keys, new = musicbank.shortlist(assets, contracts.Montage(target_seconds=420), "", rows, project, 42, 1)
    assert len(keys) == 3 and len(new) == 1
