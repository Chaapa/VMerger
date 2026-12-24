import json
import shutil
import wave
from dataclasses import replace
from uuid import uuid4

import pytest

from vmerger import (
    acoustics,
    contracts,
    dialogue,
    jobs,
    media,
    montage,
    offline_ai,
    offline_runtime,
    outtakes,
    pipeline,
    soundtrack,
    studio,
)
from vmerger.config import settings
from vmerger.offline_ai import Line, Window

V, T = str(uuid4()), str(uuid4())


def clip(start, end, focus="dialogue", **kw):
    return contracts.Clip(asset_id=V, start=start, end=end, focus=focus, **kw)


def plan(*takes):
    return contracts.StoryPlan(
        title="Trip",
        summary="",
        clips=takes,
        montage=contracts.Montage(
            full_hd=False, tracks=[], mastered=True, clean_voice=True, full_review=True
        ),
    )


def test_styles_and_legacy_serialization():
    for style in montage.STYLES:
        assert style in offline_ai._STYLES and style in montage.VOICES and style in montage.MUSIC
        opts = contracts.Montage(style=style, model="8b", tracks=[], target_seconds=9)
        assert not {"full_review", "outtakes"} & opts.model_dump().keys()
        story = montage.compose("Trip", opts, [montage.Moment(V, i, i + 4, 1, 0) for i in range(0, 40, 5)])
        assert soundtrack.chapters(story, [])[0].length > 0
        assert contracts.validate_plan(
            story, {V: dict(kind="video", duration_us=50000000)}, 9
        ) == pytest.approx(9)
    assert montage.STYLES["extended"].conversation > montage.STYLES["vlog"].conversation
    assert montage.STYLES["party"].shot < montage.STYLES["memories"].shot


def test_phrase_selection_and_complete_dialogue_checks():
    ref = plan(clip(0, 1.2, "scenery"), clip(3, 53), clip(54, 54.7, "recording"))
    a, b, c, d = dialogue.passages(ref)
    assert a[1] == 1.2 and c[2] == 51.2 and a[2] > b[1] and b[2] > c[1]
    assert d == pytest.approx((2, 51.2, 51.9))
    scores = {a: 0.31, b: 0.72, c: 0.82, d: 0.58}
    assert dialogue.choose(scores, {a: 0.42, b: 0.72, c: 0.81, d: 0.72}) == {2}
    assert dialogue.choose(scores, {a: 0.55, b: 0.72, d: 0.62}) == set()
    assert dialogue.choose(scores, {a: 0.42, b: 0.72, c: 0.82}) == {1}
    words = "один два три четыре пять".split()
    before = {a: words, b: words, c: [], d: ["да"]}
    assert dialogue.acceptable(before, {a: words, b: words[:3], d: ["да"]}, {1, 2}) == set()
    assert dialogue.acceptable(before, before, {1, 2, 3}) == {1}
    assert dialogue.scores(before, before) == {a: 1, b: 1}
    song = soundtrack.Track(15, 0.7, 0.5, 0.5, 0, ((0.7, 0.5, 0),) * 15)
    assert soundtrack._entry(song, [clip(1, 6)], 0) == 0
    assert soundtrack._entry(replace(song, vocals=(0.7,) * 7 + (0,) * 8), [clip(1, 6)], 0) >= 7


def test_noise_filter_padding_fallback_and_batch_recognition(tmp_path, monkeypatch):
    s = plan(clip(0, 2), clip(2, 2.4), clip(3, 5))
    loc = tmp_path / "take.pcm"
    loc.write_bytes(b"\x20\x32" * 2 * round(4.4 * 48000))
    assert not dialogue.filter_ready(tmp_path)
    assert not dialogue.recognize(loc, tmp_path, [])
    assert not dialogue._transcripts(tmp_path, [])

    def run(args, **kw):
        cwd = kw["cwd"]
        if args[0].endswith(dialogue.DEEP_FILTER):
            for name in args[6:]:
                with wave.open(str(cwd / name)) as f:
                    assert f.getnframes() == 105600
                shutil.copyfile(cwd / name, cwd / "clean" / name)
        else:
            for file in cwd.glob("*.wav"):
                file.with_suffix(".json").write_text(
                    json.dumps({"transcription": [{"text": "Ещё один тест!"}]})
                )

    monkeypatch.setattr(media, "run", run)
    file = tmp_path / "part012.wav"
    file.touch()
    assert dialogue._transcripts(tmp_path, [file]) == [["еще", "один", "тест"]]
    monkeypatch.setattr(dialogue, "filter_ready", lambda f: True)
    monkeypatch.setattr(
        dialogue, "recognize", lambda path, folder, cuts: {k: ["три", "ясных", "слова"] for k in cuts}
    )
    words, n = dialogue.prepare(s, loc, tmp_path, lambda *_: None)
    assert n == 2 and len(words) == 3 and loc.stat().st_size == 844800

    def fail(*args):
        raise ValueError("Unavailable")

    monkeypatch.setattr(dialogue, "_enhance", fail)
    assert dialogue.prepare(s, loc, tmp_path, None) == (words, 0)

    def cancel(*args):
        raise ValueError("Cancelled")

    monkeypatch.setattr(dialogue, "_enhance", cancel)
    with pytest.raises(ValueError, match="Cancelled"):
        dialogue.prepare(s, loc, tmp_path, None)


def test_audio_estimates_are_local_and_optional(tmp_path, monkeypatch):
    assert acoustics.classify(tmp_path, tmp_path, [("missing", [])]) == []
    assert acoustics.vocals(tmp_path, tmp_path / "file") == ()
    w = Window(V, 0, 12, 12, tmp_path / "sheet", [Line(1, 3, "Привет")], sound=tmp_path / "audio.wav")
    src = studio.sources([w])
    monkeypatch.setattr(acoustics, "available", lambda _: True)

    def result(args, **kw):
        assert "-I" in args and "OPENAI_API_KEY" not in kw["env"]
        data = json.loads((kw["cwd"] / "inputs.json").read_bytes())
        assert data[0][1] == [[1, 3]]
        return b'{"turns":[1.05],"reactions":[[3.2,"laugh",0.31]]}\n'

    monkeypatch.setattr(media, "run", result)
    report = {}
    acoustics.annotate(tmp_path, tmp_path, src, report)
    assert report == dict(acoustics=1, turns=1, reactions=1)
    hints = acoustics.hints(w, src[V])
    assert "speaker change" in hints and "reaction" in hints and "Привет" not in hints
    assert "nonverbal" in acoustics.hints(replace(w, lines=[]), src[V])
    monkeypatch.setattr(media, "run", lambda *a, **kw: b"not json")
    assert acoustics.classify(tmp_path, tmp_path, [("file", [])]) == []


def test_outtakes_respect_cutaways_and_real_boundaries(tmp_path):
    s = plan(clip(0, 6, cutaways=[contracts.Cutaway(start=8, offset=1, seconds=3)]))
    assert list(outtakes.gaps(40, [(0, 7), (4, 6), (8, 11)])) == [(11, 40)]
    lines = [
        Line(12, 14, "А где вообще все друзья?"),
        Line(14, 17, "Да вот же мы за камерой!"),
        Line(17, 19, "Теперь едем в отель."),
    ]
    source = studio.sources([Window(V, 0, 40, 40, tmp_path / "sheet", lines)])
    source[V].turns = (14,)
    source[V].reactions = ((16.9, "laugh", 0.35),)
    moments = [montage.Moment(V, 24, 30, 0.97, 0, highlight=True)]

    def ask(prompt, sheet, schema):
        if "best" in schema["properties"]:
            assert "за камерой" in prompt
            return '{"best":1,"next_best":1}'
        return '{"first":1,"last":2}'

    result = outtakes.rank(ask, s, source, moments, "", lambda *_: None)
    assert len(result) == 2 and result[0].b == 17
    assert not list(outtakes.trim(lambda *_: '{"first":0,"last":0}', result[:1], source))
    bad = [outtakes.Find(V, 9, 13, 99, True), outtakes.Find(V, -4, 1, 99, False)]
    assert outtakes.assemble(s, source, bad, 30) is None
    bonus = outtakes.assemble(s, source, bad + result + result, 900)
    assert len(bonus.clips) == 2 and bonus.clips[0].start >= 11 and bonus.clips[0].end == 17
    assert not bonus.soundtrack() and "камерой" not in bonus.model_dump_json()
    assert contracts.validate_plan(bonus, {V: dict(kind="video", duration_us=40_000_000)}, 180) < 12
    s.clips.append(clip(11, 20))
    assert outtakes.assemble(s, source, result[:1], 900) is None


@pytest.mark.integration
def test_complete_mix_writes_audio_only_trial(videos, tmp_path, monkeypatch):
    sources, track = videos
    s = plan(clip(0, 2))
    s.montage.tracks = [T]
    s.montage.clean_voice = False
    assets = {
        V: dict(kind="video", metadata={"has_audio": True}, duration_us=2_000_000),
        T: dict(kind="audio", metadata={"license_confirmed": True}, duration_us=3_000_000),
    }
    monkeypatch.setattr(settings(), "edit_mode", "on_device")
    monkeypatch.setattr(offline_runtime, "ready", lambda _: True)
    words = "один два три четыре пять".split()
    attempts = iter([words, words[:2], words, words[:3]])

    def batch(folder, files):
        assert len(files) == 1
        with wave.open(str(files[0])) as f:
            assert f.getframerate() == 16000 and f.getnframes() == 32000
        return [next(attempts)]

    monkeypatch.setattr(dialogue, "_transcripts", batch)
    movie, duration = media.render(s, {V: sources[1], T: track}, assets, tmp_path, lambda *_: None)
    assert movie.exists() and duration == 2
    note = (tmp_path / "mix-review.txt").read_text()
    assert "Lowered music in 1" in note
    assert "Listen at 00:00" in note
    assert media.probe(tmp_path / "quieter.m4a")["kind"] == "audio"


@pytest.mark.integration
def test_separate_bonus_export_in_one_job(client, project, tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "edit_mode", "on_device")
    monkeypatch.setattr(offline_runtime, "ready", lambda _: True)
    base = f"/api/projects/{project['id']}"
    files = media.sample_sources(tmp_path)
    keys = []
    for src in files[:2]:
        upload = client.post(base + "/assets?name=" + src.name, content=src.read_bytes())
        assert upload.status_code == 201
        keys.append(upload.json()["id"])

    def analyze(assets, root, options, brief, progress, download, report, observations):
        assert options.outtakes and options.mastered
        observations.update(
            {k: studio.Source([Window(k, 0, 4, 4, root / "sheet", [])], [], (), 4) for k in keys}
        )
        report["bonus_picks"] = [outtakes.Find(keys[1], 0, 3.8, 0.9, False)]
        return [montage.Moment(keys[0], 0, 4, 0.9, 0)]

    monkeypatch.setattr(offline_ai, "analyze", analyze)
    body = {
        "text": "Друзья",
        "request_id": str(uuid4()),
        "on_device": True,
        "montage": {
            "target_seconds": 4,
            "outtakes": True,
            "tracks": [],
            "phone_copy": False,
            "full_hd": False,
        },
    }
    for _ in range(2):
        assert client.post(base + "/messages", json=body).status_code == 202
    for kind in ("build_project", "render_version", "render_version"):
        job = jobs.claim(("render",))
        assert job["kind"] == kind
        pipeline.process(job, lambda *_: pytest.fail("Unexpected provider"))
    snap = client.get(base).json()
    assert len(snap["renders"]) == len(snap["stories"]) == 2
    assert all(r["status"] == "ready" for r in snap["renders"])
    assert sum("За кадром" in s["title"] for s in snap["stories"]) == 1
    assert not snap["ai_calls"]
