import json
import sys
import wave
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from vmerger import acoustic_worker as dsp
from vmerger import (
    acoustics,
    continuity,
    contracts,
    dialogue,
    media,
    mix_review,
    offline_runtime,
    outtakes,
    studio,
)
from vmerger.offline_ai import Line, Window


def pcm(path, seconds=5, rate=16000):
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        tone = np.arange(int(seconds * rate)) * 0.04
        file.writeframes((np.sin(tone) * 5000).astype("<i2").tobytes())


def test_full_review_keeps_the_same_reference_and_restores_music_between_scenes(tmp_path, monkeypatch):
    v = str(uuid4())
    plan = contracts.StoryPlan(
        title="One",
        summary="",
        montage=contracts.Montage(full_review=True, clean_voice=True),
        clips=[
            contracts.Clip(asset_id=v, start=0, end=2, focus="dialogue"),
            contracts.Clip(asset_id=v, start=2, end=5, focus="music"),
            contracts.Clip(asset_id=v, start=5, end=7, focus="recording"),
        ],
    )
    loc = tmp_path / "raw.pcm"
    trial = tmp_path / "denoised.pcm"
    samples = 48000 * 7
    loc.write_bytes(bytes(samples * 4))
    trial.write_bytes(b"\x01" * (samples * 4))
    a, b = list(dialogue.passages(plan))
    sentence = "мы наконец увидели море за этим огромным торговым центром сегодня".split()
    before = {a: sentence, b: sentence}
    after = {a: sentence[:-1], b: sentence[:-2]}
    monkeypatch.setattr(dialogue, "recognize", lambda src, *_: before if src == loc else after)
    monkeypatch.setattr(dialogue, "filter_ready", lambda _: True)
    monkeypatch.setattr(dialogue, "_enhance", lambda *_: (trial, {0, 2}))
    reference, count = dialogue.prepare(plan, loc, tmp_path, None)
    assert reference == before and count == 1
    assert loc.read_bytes() == b"\x01" * (2 * 48000 * 4) + bytes(5 * 48000 * 4)
    control = tmp_path / "levels"
    mix_review.envelope(plan, samples, control)
    levels = np.fromfile(control, dtype="<f4")
    assert levels[100] == pytest.approx(0.13) and levels[350] == 1 and levels[600] < 0.05
    mix_review.envelope(plan, samples, control, retry={0})
    levels = np.fromfile(control, dtype="<f4")
    assert levels[100] < 0.03 and levels[350] == 1
    assert levels[64] == levels[100]


def test_audio_worker_uses_mel_features_and_only_returns_evidence(tmp_path, monkeypatch, capsys):
    path = tmp_path / "speech.wav"
    pcm(path)
    mel = dsp.filterbank(np)
    assert mel.shape == (257, 80)
    events = np.zeros((10, 521), dtype="f")
    events[:, 0] = 0.9
    events[:3, 13] = [0.045, 0.28, 0.1]
    events[8, 6] = 0.58
    events[:2, 24] = 0.85
    events[3:5, 132] = 0.84
    seen = []

    def music(names, values):
        assert names == ["output_0"] and values["waveform"].ndim == 1
        return [events]

    def voice(names, values):
        assert names is None and values["x"].shape[2] == 80
        seen.append(values["x"])
        return [np.eye(3)[[len(seen) - 1]]]

    def session(model, sess_options, providers):
        assert sess_options.intra_op_num_threads <= 2 and providers == ["CPUExecutionProvider"]
        return SimpleNamespace(run=music if "yamnet" in model else voice)

    monkeypatch.setitem(
        sys.modules, "onnxruntime", SimpleNamespace(SessionOptions=SimpleNamespace, InferenceSession=session)
    )
    manifest = tmp_path / "inputs.json"
    manifest.write_text(
        json.dumps([[str(path), [[0, 1.3], [1.3, 1.5], [1.5, 2.7], [10, 12]]], [str(path), None]])
    )
    monkeypatch.setattr(sys, "argv", ["worker", str(tmp_path), str(manifest)])
    monkeypatch.setattr(sys, "path", list(sys.path))
    dsp.main()
    spoken, song = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert spoken == {"turns": [1.5], "reactions": [[0.96, "laugh", 0.28], [4.32, "cheer", 0.58]]}
    assert song["vocals"][:2] == [0.85, 0.756]
    assert len(seen) == 2 and np.isfinite(seen[0]).all()
    pcm(path, 0.15)
    assert dsp.analyze(np, None, None, mel, str(path), [])["reactions"] == []
    pcm(path, 0.15, 8000)
    with pytest.raises(ValueError):
        dsp.analyze(np, None, None, mel, str(path), [])


def test_analyzer_failure_and_cancellation(tmp_path, monkeypatch):
    assert not offline_runtime.large_ready(tmp_path, xl=True)
    for name in (
        "dsp/numpy/__init__.py",
        "dsp/onnxruntime/__init__.py",
        "yamnet.onnx",
        "campplus_zh_en.onnx",
    ):
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch()
    assert acoustics.available(tmp_path)
    monkeypatch.setattr(media, "run", lambda *a, **kw: b"")
    assert acoustics.classify(tmp_path, tmp_path, [("file", [])]) == []

    def cancel(*args, **kwargs):
        raise ValueError("Cancelled")

    monkeypatch.setattr(media, "run", cancel)
    with pytest.raises(ValueError, match="Cancelled"):
        acoustics.classify(tmp_path, tmp_path, [("file", [])])
    p = tmp_path / dialogue.DEEP_FILTER
    p.write_bytes(b"invalid")
    assert not dialogue.filter_ready(tmp_path)


def test_ending_rechecked_from_camera_audio_and_limited_by_next_shot(tmp_path, monkeypatch):
    wav = tmp_path / "camera.wav"
    pcm(wav, 14)
    v = str(uuid4())
    lines = [Line(1, 2, "Где мой билет?"), Line(2, 4, "В руке."), Line(4, 6, "Точно, вот же билет!")]
    w = Window(
        v, 0, 14, 14, tmp_path / "sheet", lines, sound=wav, levels=(-16,) * 140 + (-60,) * 8 + (-17,) * 132
    )
    src = studio.sources([w])
    plan = contracts.StoryPlan(
        title="Test",
        summary="",
        clips=[contracts.Clip(asset_id=v, start=7.1, end=10)],
        montage=contracts.Montage(),
    )
    pick = outtakes.Find(v, 1, 6, 1, True)
    overlap = replace(pick, a=5, b=8)
    view = replace(pick, a=10, b=14, spoken=False)
    rows = [
        {"offsets": {"to": 5800}, "text": ""},
        {"offsets": {"to": 6000}, "text": "Точно, вот же билет!"},
        {"offsets": {"to": 12000}, "text": "Следующая сцена"},
    ]

    def fake(args, **kw):
        file = kw["cwd"] / "extra000.wav"
        with wave.open(str(file)) as f:
            assert f.getnframes() == 160000
        file.with_suffix(".json").write_text(json.dumps({"transcription": rows}))

    monkeypatch.setattr(media, "run", fake)
    found = outtakes.recheck(plan, src, [pick, overlap, view], tmp_path, tmp_path)
    assert 7 <= found[0].b <= 7.1 and found[1:] == [overlap, view]
    rows[1]["offsets"]["to"] = 6440
    assert outtakes._ending(pick, src[v], rows, 0, 8).b == 6.44
    assert outtakes._ending(pick, src[v], rows, 0, 6) == pick
    assert outtakes._ending(replace(pick, a=5), src[v], rows, 0, 8) == replace(pick, a=5)
    assert outtakes._quiet(studio.Source([], [], (), 2), 0, 1, 5) == 1
    src[v].windows = [replace(w, sound=None)]
    assert outtakes.recheck(plan, src, [pick], tmp_path, tmp_path) == [pick]
    src[v].lines = [Line(1.3, 4.2, "А у меня есть билет!")]
    assert outtakes._ending(pick, src[v], [], 0, 9) == pick
    assert (
        outtakes._ending(pick, src[v], [{"offsets": {"to": 6350}, "text": "у меня есть билет!"}], 0, 8).b
        == 6.35
    )
    src[v].lines = [Line(0, 1, "да")]
    assert outtakes._ending(replace(pick, a=0), src[v], [], 0, 10).b == 6


def test_confirmed_reply_can_cross_recordings_but_not_unrelated_scenes(tmp_path):
    donor, a, b = [str(uuid4()) for _ in range(3)]

    def window(key, duration, lines):
        return Window(key, 0, duration, duration, tmp_path / "sheet", lines)

    sources = studio.sources(
        [
            window(donor, 25, []),
            window(a, 4, [Line(2, 4, "А где ключи от машины?")]),
            window(b, 6, [Line(0.4, 1.9, "В самой машине."), Line(2, 4, "А она закрыта!")]),
        ]
    )
    clips = [
        contracts.Clip(asset_id=donor, start=0, end=3, focus="scenery"),
        contracts.Clip(asset_id=donor, start=4, end=15, focus="scenery"),
        contracts.Clip(asset_id=a, start=0, end=4, focus="dialogue"),
        contracts.Clip(asset_id=b, start=1.4, end=4, focus="dialogue", chapter="new", dip=True),
    ]
    s = contracts.StoryPlan(
        title="Trip", summary="", clips=clips, montage=contracts.Montage(full_review=True)
    )

    def ask(prompt, sheet, schema):
        assert "ключи" in prompt and "закрыта" in prompt
        return '{"last":2}'

    assert not continuity.adjacent_replies(lambda *_: '{"last":0}', s, sources)
    report = {"adjacent_replies": continuity.adjacent_replies(ask, s, sources, lambda *_: None)}
    assert list(report["adjacent_replies"]) == [2]
    continuity.finish(s, sources, report)
    assert report["linked"] == 1 and s.clips[-1].start == pytest.approx(0.15)
    assert s.clips[-1].continuous and not s.clips[-1].dip
    assert sum(c.end - c.start for c in s.clips) == pytest.approx(20.6)
    sources[b].lines = [Line(2.8, 3.8, "Позже.")]
    assert not continuity.adjacent_replies(ask, s, sources)
    sources[a].lines = [Line(2, 4, "До завтра.")]
    assert not continuity.adjacent_replies(ask, s, sources)
    sources[a].lines = []
    assert not continuity.adjacent_replies(ask, s, sources)


def test_bonus_rejects_bad_endings_and_obeys_total_budget(tmp_path):
    k = str(uuid4())

    def source(lines):
        return studio.sources([Window(k, 0, 80, 80, tmp_path / "sheet", lines)])[k]

    for items in (
        [Line(0, 4, "Знаешь ты, куда он делся?")],
        [Line(1, 4, "Мой ответ это потому что")],
        [Line(1, 34, "Очень длинная строка для одной сценки")],
        [Line(0, 1, "Да")],
        [Line(0, 6, "Да нет")],
    ):
        assert not list(outtakes._exchanges(k, source(items), 0, 79, "", True))
    s = source(
        [
            Line(1, 3, "Вступление перед вопросом."),
            Line(3, 5, "А где автобус?"),
            Line(5, 9, "Так мы же в автобусе!"),
            Line(9, 12, "Теперь о другом."),
        ]
    )
    p = outtakes.Find(k, 0, 12, 1, True)
    result = list(outtakes.trim(lambda *_: '{"first":2,"last":3}', [p], {k: s}))
    assert result == [replace(p, a=3, b=9)]
    assert not list(outtakes.trim(lambda *_: '{"first":2,"last":2}', [p], {k: s}))
    assert not list(outtakes.trim(lambda *_: '{"first":1,"last":1}', [replace(p, a=20, b=40)], {k: s}))
    main = contracts.StoryPlan(
        title="Trip",
        summary="",
        clips=[contracts.Clip(asset_id=k, start=12, end=16)],
        montage=contracts.Montage(),
    )
    pool = [replace(p, a=i, b=i + 4, spoken=False) for i in [20, 30, 40, 50]]
    assert len(outtakes.assemble(main, {k: s}, pool, 60).clips) == 2
    assert outtakes.assemble(main, {k: s}, pool, 3) is None
    assert outtakes.assemble(main, {k: s}, [replace(p, b=90)], 60) is None
