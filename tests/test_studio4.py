"""Studio 4 invariants: proposals use source evidence; the preview and master stay reproducible."""

import json
import wave
from array import array
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from vmerger import (
    cards,
    continuity,
    contracts,
    dialogue,
    direction,
    edits,
    film,
    media,
    mix_review,
    montage,
    offline_runtime,
    outtakes,
    postflight,
    screenplay,
    studio,
)
from vmerger.config import settings
from vmerger.offline_ai import Line, Window

A, B, C, D, E = [str(uuid4()) for _ in range(5)]


def take(k, start, end, focus="dialogue", **kw):
    return contracts.Clip(asset_id=k, start=start, end=end, focus=focus, **kw)


def plan(*clips, **opts):
    return contracts.StoryPlan(
        title="Trip",
        summary="",
        clips=clips,
        montage=contracts.Montage(
            story_mode="story", tracks=[], full_hd=False, full_review=True, mastered=True, **opts
        ),
    )


def source(k, *lines, light=116, quality=0.8, motion=0.25, sound=None):
    f = direction.Frame(quality, motion, 55, light)
    w = Window(k, 0, 45, 45, Path("empty"), list(lines), frames=(f,) * 45, dense=(f,) * 180, sound=sound)
    return studio.Source([w], list(lines), (), 45)


def assets(*keys):
    return {k: dict(kind="video", duration_us=45000000, metadata={"has_audio": True}) for k in keys}


def test_cross_recording_credits_and_validation():
    v = contracts.Cutaway(asset_id=B, start=1, seconds=2, offset=3, memory=True)
    st = plan(take(A, 0, 10, cutaways=[v]))
    assert st.source_ids() == {A, B}
    assert outtakes.occupied(st)[B] == [(1, 3)]
    assert contracts.validate_plan(st, assets(A, B), 20) == 10
    for donor in (None, dict(kind="audio"), dict(kind="video", duration_us=2_000_000)):
        lookup = assets(A)
        if donor:
            lookup[B] = donor
        with pytest.raises(ValueError):
            contracts.validate_plan(st, lookup, 20)
    st.clips.append(take(B, 2.4, 6))
    with pytest.raises(ValueError):
        contracts.validate_plan(st, assets(A, B), 20)
    with pytest.raises(ValueError):
        take(A, 0, 3, card=r"{\pos(0,0)}")
    legacy = contracts.Montage().model_dump()
    assert "story_mode" not in legacy and "title_style" not in legacy
    old = plan(take(A, 1, 6))
    for prop, value in (("role", "place"), ("card", "Киото")):
        new = old.model_copy(deep=True)
        setattr(new.clips[0], prop, value)
        with pytest.raises(edits.Conflict):
            edits.protect(old, new, 3)


def test_audio_review_keeps_every_timestamp_without_the_words(tmp_path, monkeypatch):
    movie = tmp_path / "output.mp4"
    st = plan(take(A, 0, 7))
    ref = {(i, i * 7.1, i * 7.1 + 6): ["private", "source", str(i)] for i in range(10)}
    heard = {k: (v if k[0] == 2 else []) for k, v in ref.items()}
    monkeypatch.setattr(dialogue, "recognize", lambda *_: heard)
    listen = dialogue.review(st, ref, 0, tmp_path, movie, 0, None, None, None)
    assert listen == [0, 7, 21, 28, 35, 42, 49, 56, 63]
    monkeypatch.setattr(offline_runtime, "ready", lambda _: False)
    result = postflight.review(st, movie, None, 70, None, tmp_path, None, listen=listen)
    assert result["listen"] == listen
    assert "private" not in (tmp_path / "picture-review.json").read_text()


def test_location_evidence_beats_single_ambiguous_line():
    s = {
        A: source(A, Line(0, 2, "Мы в Китае. Шанхай.")),
        B: source(B, Line(0, 2, "Мы заехали в Сеул"), Line(2, 3, "Сеул Сити")),
        C: source(C, Line(1, 2, "Это город Чеджо"), Line(3, 5, "Мы у отеля в Чеджу.")),
        D: source(D, Line(0, 2, "Мы сейчас в Сеуле"), Line(4, 6, "Мы приехали назад, на родную Москву")),
        E: source(E, Line(0, 2, "Завтра мы в Париже")),
    }
    assert [v[1] for v in screenplay.locations(s).values()] == ["Шанхай", "Сеул", "Чеджу", "Сеул"]
    st = plan(*[take(k, 0, 6) for k in s])
    script = screenplay.Script([], [], screenplay.locations(s), "", [], {})
    screenplay.apply(st, s, {"script": script})
    assert [(c.card, c.role) for c in st.clips] == [
        ("Шанхай", "place"),
        ("Сеул", "place"),
        ("Чеджу", "place"),
        ("Сеул", "return"),
        ("", ""),
    ]
    s[E].lines = [Line(1, 3, "Мой пароль, напоминаю, 12345678")]
    screenplay.flag_speech(st, s)
    assert st.clips[-1].speech_warning and "12345678" not in st.model_dump_json()


def test_write_and_apply_director_before_casting():
    s = {
        A: source(A, Line(5, 9, "Миша, если увидишь фонарик, возьми его.")),
        B: source(B, Line(2, 6, "Впереди дворец")),
        C: source(C, Line(9, 12, "Миша забыл фонарик!")),
        D: source(D, Line(1, 3, "Спасибо, друзья")),
    }
    moments = [
        montage.Moment(k, a, b, 1, int(v), "dialogue" if v else "", chapter=c)
        for k, a, b, v, c in [
            (A, 4, 10, 1, "01 · Вылет"),
            (B, 2, 6, 0, "02 · В пути"),
            (B, 15, 20, 0, "02 · В пути"),
            (C, 5, 16, 1, "03 · Вместе"),
            (D, 0, 6, 1, "04 · Финал"),
        ]
    ]
    notes = [direction.Note(m, "people" if m.voice else "city", s[m.key].text(m)) for m in moments]
    st = plan(
        *[
            take(
                m.key,
                m.start,
                m.end,
                "dialogue" if m.voice else "scenery",
                chapter=m.chapter if i != 2 else "",
            )
            for i, m in enumerate(moments)
        ]
    )
    report = {}

    def ask(prompt, page, schema):
        assert "фонарик" in prompt and "Финал" in prompt and page is None
        return '{"preview":2,"peak":3,"setup":1,"echo":1}'

    result = screenplay.write(ask, notes, moments, s, st.montage, "", report)
    assert result[0].anchor and result[3].anchor
    assert len(report["script"].links) == 1
    original = contracts.validate_plan(st, assets(*s), 50)
    screenplay.apply(st, s, report)
    assert st.script[0].cast == st.script[2].cast != 0 and st.script[2].purpose == "peak"
    assert st.clips[0].role == "teaser" and st.clips[0].asset_id == st.clips[2].asset_id
    assert report["memories"] == 1 and st.clips[3].cutaways[0].memory
    assert contracts.validate_plan(st, assets(*s), 50) == original
    assert "фонарик" not in st.model_dump_json() and "Миша" not in st.model_dump_json()
    assert len({(c.asset_id, c.start) for c in st.clips}) == 5


def test_linear_selects_same_context_and_preserves_people():
    s = {
        A: source(A, Line(0, 11, "Какое красивое море"), motion=0.12),
        B: source(B),
        C: source(C, Line(1, 4, "Расскажите анекдот")),
    }
    st = plan(take(A, 0, 12), take(C, 0, 18), title_style="off")
    st.montage.story_mode = "linear"
    report = {"script": screenplay.Script([], [], {}, "earlier", [], {B: [(7, "nature")]})}
    screenplay.apply(st, s, report)
    assert str(st.clips[0].cutaways[0].asset_id) == B
    assert not st.clips[1].cutaways
    assert not any(c.card for c in st.clips)
    assert contracts.validate_plan(st, assets(*s), 31) == 30
    assert not screenplay._hook(st.clips, report["script"], s)
    reel = outtakes.assemble(st, s, [outtakes.Find(B, 30, 35, 3, True)], 900)
    assert not reel.clips[0].card and reel.montage.story_mode == "linear"


def test_recheck_uses_source_outside_both_boundaries(tmp_path, monkeypatch):
    sound = tmp_path / "camera.wav"
    with wave.open(str(sound), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(bytes(45 * 32000))
    s = {
        A: source(
            A,
            Line(2, 3, "Где мы?"),
            Line(3, 7, "Сейчас в интересном месте"),
            Line(7, 8, "Это город Чеджу"),
            sound=sound,
        ),
        B: source(B),
    }
    st = plan(
        take(B, 0, 3, "scenery"),
        take(B, 5, 14, "scenery"),
        take(A, 3, 7),
        take(B, 15, 29, "music"),
        take(B, 30, 36, "music"),
    )
    report = {}

    def ask(prompt, _, schema):
        assert "Где мы" in prompt and "город Чеджу" in prompt
        return '{"before":1,"after":1}'

    continuity.review_edges(ask, st, s, report, lambda *_: None)

    def asr(folder, files, *, timed):
        assert timed and len(files) == 1
        with wave.open(str(files[0]), "rb") as reader:
            assert reader.getnframes() > 12 * 16000
        return [
            [
                {"text": "Где мы?", "offsets": {"from": 2000, "to": 3500}},
                {"text": "Это город Чеджу", "offsets": {"from": 6400, "to": 8350}},
            ]
        ]

    monkeypatch.setattr(dialogue, "_transcripts", asr)
    continuity.finish(st, s, report, tmp_path, tmp_path, lambda *_: None)
    assert report["heads"] == report["restored"] == report["edges_checked"] == 1
    assert st.clips[2].start <= 2 and st.clips[2].end >= 8.35
    assert contracts.validate_plan(st, assets(A, B), 40) == 36
    assert sound.exists()


def test_musical_release_and_title_animation(tmp_path):
    st = plan(take(A, 0, 2), take(B, 2, 5, "music"), take(A, 7, 9), take(B, 7, 20, "music"))
    path = tmp_path / "volume.pcm"
    mix_review.envelope(st, 22 * 48000, path, retry={2})
    vol = array("f")
    vol.frombytes(path.read_bytes())
    assert max(vol[200:500]) < 0.3 and vol[600] < 0.04 and vol[1600] == 1
    c = st.clips[0]
    c.card = "Сеул"
    c.role = "place"
    ass = tmp_path / "card.ass"
    assert not cards.draw(ass, c, 2, "off", 1)
    assert cards.draw(ass, c, 2, "atlas", 1)
    assert "МАРШРУТ" in ass.read_text(encoding="utf-8")
    c.role = "return"
    assert cards.draw(ass, c, 2, "atlas", 3)
    assert "ВОЗВРАЩЕНИЕ" in ass.read_text(encoding="utf-8")
    assert cards.draw(ass, c, 2, "quiet", 3)
    assert "ВОЗВРАЩЕНИЕ" not in ass.read_text(encoding="utf-8")
    c.role = "chapter"
    c.cutaways = [contracts.Cutaway(start=8, offset=0.2, seconds=1, memory=True)]
    assert cards.draw(ass, c, 2, "atlas", 0)
    assert "РАНЕЕ" in ass.read_text(encoding="utf-8")


def _fake_server(monkeypatch, fn):
    from contextlib import contextmanager

    @contextmanager
    def server(*a, **kw):
        yield fn

    monkeypatch.setattr(offline_runtime, "ready", lambda _: True)
    monkeypatch.setattr(offline_runtime, "local_server", server)


def test_review_does_not_spell_out_any_private_details(tmp_path, monkeypatch):
    st = plan(take(A, 0, 4, speech_warning=True), take(B, 0, 4), take(C, 0, 4))
    movie = tmp_path / "export.mp4"
    out = postflight._receipt(movie, 12, 3, [(1, "document"), (2, "document"), (7, "payment")], [], [])
    assert out["warnings"] == [dict(at=1, kind="document"), dict(at=7, kind="payment")]
    monkeypatch.setattr(offline_runtime, "ready", lambda _: False)
    summary = postflight.review(st, movie, None, 12, None, tmp_path, None)
    assert summary["frames"] == 0 and summary["warnings"] == [{"at": 0, "kind": "speech"}]
    assert "unavailable" in movie.with_name("mix-review.txt").read_text(encoding="ascii")

    def ask(prompt, file, schema):
        assert "Never output numbers" in prompt
        return '{"risk":"keypad","frame":3,"flaw":"dark","shot":2}'

    risks, votes = postflight._watch(ask, [1, 2], 5, lambda *_: None)
    assert risks == [(2, "keypad")] and votes == [(1, "dark")]


def test_critic_measures_before_and_after_without_retiming():
    st = plan(take(A, 0, 4), take(B, 0, 4), take(C, 0, 4), take(D, 0, 4, "recording"))
    dark = direction.Frame(0.1, 0.2, 3, 11)
    still = replace(dark, light=123, motion=0.012, clarity=0.66)
    shaking = replace(still, motion=0.7)
    frames = [dark] * 16 + [still] * 16 + [shaking] * 16 + [dark] * 16
    results = postflight._findings(st, frames, [(6, "static"), (10, "shake")])
    assert [entry[3] for entry in results] == ["dark", "static", "shake"]
    assert postflight._improved("dark", [dark] * 10, [still] * 10)
    assert not postflight._improved("dark", [dark] * 10, [still] * 4)
    assert postflight._improved("shake", [shaking] * 10, [still] * 10)
    assert not postflight._improved("static", [still] * 10, [shaking] * 10)
    assert postflight._improved("static", [still] * 10, [replace(still, motion=0.06)] * 10)
    st.montage.stabilize = True
    assert len(postflight._findings(st, frames, [(10, "shake")])) == 1


def test_review_rejects_artifacts_and_preserves_a_risky_frame(tmp_path, monkeypatch):
    movie = tmp_path / "master.mp4"
    st = plan(take(A, 0, 5), take(B, 0, 5), take(D, 0, 2, "recording"), take(C, 0, 5, speech_warning=True))

    def sample(_, duration, d):
        (d / "page00001.jpg").touch()
        return bytes([8, 20]) * 1152 * 68

    monkeypatch.setattr(postflight, "_sample", sample)
    monkeypatch.setattr(postflight, "_trial", lambda _: [direction.Frame(0, 0.1, 3, 10)] * 18)
    _fake_server(monkeypatch, lambda *_: '{"risk":"keypad","frame":2,"flaw":"none","shot":0}')
    calls = []
    summary = postflight.review(st, movie, None, 15, lambda i, *_: calls.append(i), tmp_path, None)
    assert calls == [1]
    assert len(summary["check"]) == 3 and not summary["repairs"]
    assert [v["kind"] for v in summary["warnings"]] == ["keypad", "speech"]
    assert not list(tmp_path.rglob("*.jpg"))


def test_boundaries_not_doubled_when_two_passes_restore_same_reply():
    st = plan(take(A, 0, 2), take(B, 2, 7), take(C, 1, 13, "scenery"), take(C, 14, 18))
    observations = {k: source(k) for k in (A, B, C)}
    report = {"edge_choices": {1: (1.5, 7)}, "adjacent_replies": {0: (A, B, 0.1)}}
    continuity.finish(st, observations, report)
    assert st.clips[1].start == 0.1 and report["heads"] == 0
    assert contracts.validate_plan(st, assets(A, B, C), 25) == 23


def test_late_setup_recovered_and_safe_labels(tmp_path, monkeypatch):
    s = {
        A: source(A, Line(5, 9, "Если увидишь суриката, улыбнись!")),
        B: source(B, Line(2, 6, "Какие чудесные горы")),
        C: source(C, Line(9, 12, "Вижу суриката!")),
        D: source(D, Line(1, 3, "Пора домой")),
    }
    moments = [montage.Moment(k, 15, 19, 1, 0, chapter=f"{i:02} · В пути") for i, k in enumerate(s)]
    notes = [direction.Note(m, "nature", "") for m in moments]
    st = plan(take(A, 1, 4))
    report = {}
    found = screenplay.write(
        lambda *_: '{"preview":2,"peak":2,"setup":1,"echo":0}', notes, moments, s, st.montage, "", report
    )
    assert len(found) == 6 and len([m for m in found if m.voice and m.highlight]) == 2
    assert sorted(m.key for m in found if m.anchor) == sorted((A, C))
    assert not screenplay._insert(st.clips[0], s, outtakes.occupied(st), B, 3)
    assert not screenplay._options(take(B, 0, 23), s[B], [(0, 23), (24, 28)])[1:]
    _fake_server(monkeypatch, lambda *_: '{"best":"B"}')
    monkeypatch.setattr(studio, "_board", lambda *a: tmp_path / "grid.jpg")
    monkeypatch.setattr(screenplay, "_label_board", lambda *a: tmp_path / "letters.jpg")
    st = plan(
        take(A, 23, 26, "scenery", role="place", card="Токио"), take(B, 3, 7, role="return", card="Осака")
    )
    reserve = plan(take(A, 32, 38))
    screenplay.establish(st, s, report, tmp_path, tmp_path, lambda *_: None, reserved=reserve)
    assert report["establishing"] == 1 and st.clips[0].start != 23 and st.clips[0].end <= 32
    assert st.clips[1].start == 3 and contracts.validate_plan(st, assets(*s), 8) == 7


@pytest.mark.integration
def test_actual_filter_graph_title_and_insert_keep_the_location_audio(tmp_path):
    red, green, *_ = media.sample_sources(tmp_path)
    c = take(
        A,
        0,
        4,
        card="Сеул",
        role="place",
        cutaways=[contracts.Cutaway(asset_id=B, start=0, offset=1, seconds=2, memory=True)],
    )
    plain = c.model_copy(update={"cutaways": [], "card": ""})
    tracks = []
    for i, cut in enumerate((plain, c)):
        target = tmp_path / f"{i}.mp4"
        pcm = tmp_path / f"{i}.pcm"
        film._part(
            red,
            target,
            pcm,
            cut,
            True,
            30,
            120,
            False,
            False,
            False,
            film._encoder(30),
            paths={A: red, B: green},
            title_style="atlas",
            place_number=1,
        )
        tracks.append(pcm.read_bytes())
        pixels = media.run(
            media.command()
            + [
                "-ss",
                "2",
                "-i",
                str(target),
                "-vf",
                "crop=120:120:540:285,scale=1:1,format=rgb24",
                "-frames:v",
                "1",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
        )
        assert (pixels[0] > pixels[1]) == (i == 0)
    assert tracks[0] == tracks[1]
    assert b"Dialogue" in (tmp_path / "card.ass").read_bytes()
    media.run(
        media.command()
        + ["-i", str(red), "-vf", "scale=768:288", "-frames:v", "1", str(tmp_path / "grid.jpg")]
    )
    assert screenplay._label_board(tmp_path / "grid.jpg", 6).stat().st_size > 100


@pytest.mark.integration
def test_fully_encoded_master_inspected_repaired_and_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "edit_mode", "on_device")
    _fake_server(monkeypatch, lambda *_: '{"risk":"none","frame":0,"flaw":"static","shot":2}')
    red, *_ = media.sample_sources(tmp_path)
    st = plan(take(A, 0, 4, "scenery", chapter="01 · В пути"))
    st.montage.full_review = False
    st.montage.mastered = False
    master, dur = film.render_film(st, {A: red}, assets(A), tmp_path, lambda *_: None)
    assert master.exists() and abs(dur - 4) < 0.05
    report = json.loads((tmp_path / "picture-review.json").read_bytes())
    assert report["repairs"] == [{"at": 0, "kind": "static"}] and not report["warnings"]
    assert report["frames"] == 4
    assert media.probe(master, export=True)["has_audio"]
