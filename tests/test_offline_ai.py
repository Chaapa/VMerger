import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from vmerger import ai_config, jobs, montage, pipeline
from vmerger import offline_ai as ai
from vmerger import offline_runtime as rt
from vmerger.config import settings
from vmerger.contracts import Montage


def choice(**changes):
    return ai.Pick(**{"kind": "joke", "first": 2, "last": 2, "peak": 2, "frame": 3, "score": 5, **changes})


def window(lines):
    return ai.Window(str(uuid4()), 0, 20, 20, Path("test.jpg"), lines)


def test_session_cache_keys_and_privacy(tmp_path, monkeypatch):
    assert "reuse_analysis" not in Montage().model_dump()
    options = Montage(reuse_analysis=True)
    for name in (rt.ASR, rt.WHISPER, rt.SERVER, rt.QWEN, rt.VISION):
        target = tmp_path / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(b"fixture")
    monkeypatch.setattr(settings(), "local_models_dir", tmp_path)
    cache = ai.SessionAnalysis()
    log, calls, words = {}, [], []

    def speech(folder, wave):
        words.append(wave.read_bytes())
        return [{"offsets": {"from": 0, "to": 1000}, "text": "Test words"}]

    def ask(*args):
        calls.append(True)
        return choice(kind="visual").model_dump_json()

    monkeypatch.setattr(rt, "transcribe", speech)
    wav = tmp_path / "voice.wav"
    for value in (b"audio1", b"audio1", b"audio2"):
        wav.write_bytes(value)
        lines = cache.transcribe(tmp_path, wav, "asset", 3, log)
        assert not wav.exists()
    assert words == [b"audio1", b"audio2"] and log["speech_hits"] == 1
    sheet = tmp_path / "sheet.jpg"
    sheet.write_bytes(b"one")
    w = ai.Window("asset", 0, 3, 3, sheet, list(lines))
    for brief in ("first", "first", "other"):
        cache.choose(ask, w, options, brief, log)
    sheet.write_bytes(b"two")
    cache.choose(ask, w, options, "other", log)
    (tmp_path / rt.QWEN).write_bytes(b"new model")
    cache.choose(ask, w, options, "other", log)
    assert len(calls) == 4 and log["pick_hits"] == 1
    assert "Test words" not in repr(cache.picks)
    cache.clear()
    assert not cache.picks and not cache.speech
    for n in range(3):
        cache.remember(cache.picks, n, 2, "hits", None, lambda: n)
    assert list(cache.picks) == [1, 2]


def test_dialogue_padded_without_other_conversation():
    w = window(
        [
            ai.Line(0, 1, "Question"),
            ai.Line(1.3, 2.4, "Punchline"),
            ai.Line(2.6, 4, "Reaction"),
            ai.Line(12, 13, "Next event"),
        ]
    )
    item = ai._moment(w, choice(first=1, last=4), "friends")
    assert item.start == 0 and item.end == 4.75 and item.highlight
    assert "Punchline" not in repr(item)
    assert ai._moment(w, choice(), "friends") == item
    focus = ai._moment(w, choice(first=1, last=4, peak=4, kind="dialogue"), "friends")
    assert focus.start == 11.68 and not focus.highlight
    assert ai._moment(w, choice(kind="skip"), "friends") is None
    visual = ai._moment(w, choice(kind="visual", frame=6), "cinematic")
    assert visual.end == 20 and visual.start > 0 and not visual.voice
    early = ai._moment(w, choice(kind="visual", frame=1), "highlights")
    assert early.start == 0 and early.end == 6


def test_keep_peak_and_limit_overlong_exchange():
    w = window([ai.Line(t, t + 2, str(t)) for t in range(0, 20, 2)])
    for peak in (1, 5, 10):
        item = ai._moment(w, choice(first=1, last=10, peak=peak), "highlights")
        assert item.start <= w.lines[peak - 1].start < w.lines[peak - 1].end <= item.end
        assert item.length < 9


def test_dialogue_budget_allows_one_standout_to_finish():
    items = [montage.Moment(str(uuid4()), 0, 14, 1.8, 1, "joke", True) for _ in range(3)]
    scenic = montage.Moment(str(uuid4()), 0, 14, 1, 0)
    story = montage.compose("test", Montage(target_seconds=38), items + [scenic])
    assert [c.focus for c in story.clips] == ["dialogue", "dialogue", "scenery"]
    assert sum(c.end - c.start for c in story.clips) == 38


def test_compare_real_lines_and_reject_unknown_reference():
    moments = [montage.Moment(str(uuid4()), 0, 10, 1, 1, "dialogue") for _ in range(7)]
    calls = []

    def ask(prompt, sheet, schema):
        assert sheet is None and "words" in prompt
        calls.append(schema["properties"]["best"]["enum"])
        return '{"best":2,"second":0}'

    entries = [(i, "words " + str(i)) for i in range(len(moments))]
    ai._compare_dialogue(ask, moments, entries, "", lambda *_: None)
    assert calls == [[0, 1, 2, 3, 4], [0, 1, 2, 3]]
    assert [i for i, m in enumerate(moments) if m.highlight] == [2, 3]
    assert montage.ranked(moments, montage.STYLES["friends"])[:2] == [2, 3]
    with pytest.raises(jobs.EditError, match="unknown"):
        ai._compare(lambda *_: '{"best":5,"second":0}', entries[:3], "")


def test_noise_and_credit_hallucinations():
    rows = [
        {"offsets": {"from": 0, "to": 9000}, "text": text}
        for text in [
            "Субтитры создавал Автор",
            "Субтитры сделал Автор",
            "Спасибо за субтитры переводчику",
            "Под шум",
            "Что тут вообще происходит?",
        ]
    ]
    assert [line.text for line in ai._lines(rows, 10)] == ["Что тут вообще происходит?"]


def test_recording_indicator_for_covered_lens_only():
    black = bytes(64 * 36)
    normal = bytes([38]) * (64 * 36)
    dark = ai._dark_frames(black * 5 + normal)
    assert dark == (True, True, True, True, True, False)
    w = ai.Window(str(uuid4()), 0, 6, 6, Path("sheet.jpg"), [ai.Line(0, 2, "A"), ai.Line(2, 5.7, "B")], dark)
    moment = ai._moment(w, choice(), "friends")
    assert moment.recording and not ai._moment(w, choice(), "cinematic").recording
    story = montage.compose("demo", Montage(target_seconds=10), [moment])
    assert story.clips[0].focus == "recording"
    assert not ai._moment(w, choice(kind="visual"), "friends").recording


def test_transcript_and_model_indices_are_bounded():
    def row(a, b, text):
        return {"offsets": {"from": a, "to": b}, "text": text}

    lines = ai._lines(
        [
            row(-20, 1000, " Hi "),
            row(1000, 2000, "hi"),
            row(2200, 2400, "..."),
            row(2400, 6000, "Bye"),
            row(6000, 7000, "Past"),
        ],
        4,
    )
    assert lines == [ai.Line(0, 1, "Hi"), ai.Line(2.4, 4, "Bye")]
    w = window(lines)
    results = iter([choice(first=3, last=3, peak=3).model_dump_json(), choice().model_dump_json()])

    def answer(prompt, sheet, schema):
        assert schema["properties"]["peak"]["enum"] == [1, 2]
        assert "Hi" in prompt and "Bye" in prompt and sheet == w.sheet
        return next(results)

    assert ai._choose(answer, w, "friends", "").peak == 2
    reversed_lines = choice(first=2, last=1, peak=1)
    repaired = ai._choose(lambda *_: reversed_lines.model_dump_json(), w, "friends", "")
    assert repaired.first == repaired.peak == repaired.last == 1
    for response in ("{}", '{"kind":"joke","command":"example"}', choice().model_dump_json()):
        with pytest.raises(jobs.EditError, match="invalid scene"):
            ai._choose(lambda *a: response, window([]), "friends", "")


def test_device_has_no_fallback(monkeypatch, tmp_path):
    cfg = settings()
    monkeypatch.setattr(cfg, "edit_mode", "on_device")
    monkeypatch.setattr(cfg, "local_models_dir", tmp_path)
    monkeypatch.setattr(ai_config, "load_routing", lambda: pytest.fail("loaded remote routes"))
    assert not ai_config.public_status()["ai_available"]
    assert not rt.ready(tmp_path)
    with pytest.raises(jobs.EditError, match="Install"):
        ai.analyze({}, tmp_path, Montage(), "", progress=None, download=None)
    with pytest.raises(ValueError, match="disabled"):
        ai_config.allow_routes(None)
    with pytest.raises(jobs.EditError, match="disabled"):
        pipeline.process({"kind": "apply_message"}, lambda *a: pytest.fail("used provider"))
    monkeypatch.setattr(cfg, "edit_mode", "local_edit")
    with pytest.raises(jobs.EditError, match="Whisper"):
        pipeline.process({"kind": "build_project", "input": {"on_device": True, "local_montage": True}})


def test_whisper_isolation_and_cleanup(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "private")
    monkeypatch.setenv("LLAMA_ARG_HOST", "untrusted")
    wave = tmp_path / "voice.wav"
    result = wave.with_suffix(".json")

    def cli(args, env):
        assert args[args.index("-l") + 1] == "ru"
        assert not {"LLAMA_ARG_HOST", "GEMINI_API_KEY"} & env.keys()
        assert env["HF_HUB_OFFLINE"] == "1"
        result.write_text('{"transcription": []}')

    monkeypatch.setattr(rt.media, "run", cli)
    wave.touch()
    assert rt.transcribe(tmp_path, wave) == []
    assert not wave.exists() and not result.exists()
    wave.touch()
    monkeypatch.setattr(rt.media, "run", lambda *a, **kw: None)
    with pytest.raises(jobs.EditError, match="Whisper"):
        rt.transcribe(tmp_path, wave)
    assert not wave.exists()


def test_runtime_uses_private_child_and_stops_after_error(monkeypatch, tmp_path):
    state = {}
    sheet = tmp_path / "frames.jpg"
    sheet.write_bytes(b"jpeg")

    def start(args, **kw):
        assert args[args.index("--host") + 1] == "127.0.0.1"
        assert "--offline" in args and "--no-webui" in args and "--no-agent" in args
        key = args[args.index("--api-key-file") + 1]
        state.update(token=key.read_text(), key=key)
        return SimpleNamespace(
            pid=42,
            poll=lambda: None,
            kill=lambda: state.update(killed=True),
            wait=lambda: state.update(waited=True),
        )

    def listening(kind):
        return [SimpleNamespace(status="LISTEN", laddr=SimpleNamespace(ip="127.0.0.1", port=41234))]

    monkeypatch.setattr(rt.subprocess, "Popen", start)
    monkeypatch.setattr(rt.psutil, "Process", lambda pid: SimpleNamespace(net_connections=listening))
    client = httpx.Client

    def handler(request):
        assert request.url.host == "127.0.0.1" and request.url.port == 41234
        if request.url.path == "/health":
            return httpx.Response(200)
        assert not state["key"].exists()
        assert request.headers["authorization"] == "Bearer " + state["token"]
        assert b"data:image/jpeg;base64," in request.content
        if state.get("asked"):
            return httpx.Response(500, text="private speech")
        state["asked"] = True
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    def local_client(**kw):
        assert kw["trust_env"] is False
        return client(transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(rt.httpx, "Client", local_client)
    with pytest.raises(jobs.EditError, match="Local Qwen failed") as err:
        with rt.local_server(tmp_path, tmp_path) as ask:
            assert ask("test", sheet, {}) == "{}"
            ask("test", sheet, {})
    assert "private" not in str(err.value)
    assert state["killed"] and state["waited"] and not state["key"].exists()


@pytest.mark.integration
def test_device_job_claim_export_and_no_remote_routes(client, project, videos, monkeypatch):
    cfg = settings()
    monkeypatch.setattr(cfg, "edit_mode", "on_device")
    monkeypatch.setattr(rt, "ready", lambda p: True)

    def unexpected(*a, **kw):
        pytest.fail("Used a provider or the signal selector")

    monkeypatch.setattr(ai_config, "load_routing", unexpected)
    monkeypatch.setattr(pipeline, "_local_signals", unexpected)
    base = f"/api/projects/{project['id']}"
    files, wav = videos
    track = client.post(base + "/assets?name=korean.wav&license_note=PRIVATE_NOTE", content=wav.read_bytes())
    assert track.status_code == 201
    for f in files:
        assert client.post(base + "/assets?name=" + f.name, content=f.read_bytes()).status_code == 201
    calls = []

    def transcribe(folder, wave):
        assert wave.stat().st_size > 10000
        calls.append("whisper")
        return [{"offsets": {"from": 0, "to": 1700}, "text": "PRIVATE_TEST_SPEECH"}]

    @contextmanager
    def serve(folder, root):
        assert calls == ["whisper"]

        def ask(prompt, sheet, schema):
            calls.append("qwen")
            assert "test brief" in prompt
            assert sheet.read_bytes().startswith(b"\xff\xd8")
            speech = "PRIVATE_TEST_SPEECH" in prompt
            assert schema["properties"]["first"]["enum"] == [int(speech)]
            return choice(
                kind="joke" if speech else "visual", first=int(speech), last=int(speech), peak=int(speech)
            ).model_dump_json()

        yield ask

    monkeypatch.setattr(rt, "transcribe", transcribe)
    monkeypatch.setattr(rt, "local_server", serve)
    status = client.get("/api/config").json()
    assert status["ai_available"] and not status["planning_available"] and not status["analysis_available"]
    body = {
        "text": "test brief",
        "request_id": str(uuid4()),
        "on_device": True,
        "montage": {
            "target_seconds": 8,
            "full_hd": False,
            "phone_copy": False,
            "tracks": None,
            "music_style": "korean",
        },
    }
    assert client.post(base + "/messages", json={**body, "local_montage": True}).status_code == 422
    assert client.post(base + "/messages", json={**body, "montage": None}).status_code == 422
    with monkeypatch.context() as missing:
        missing.setattr(rt, "large_ready", lambda _, **kw: False)
        for size in ("4b", "8b"):
            larger = {**body, "montage": {**body["montage"], "model": size}}
            assert client.post(base + "/messages", json=larger).status_code == 409
    assert client.post(base + "/messages", json=body).status_code == 202
    assert client.post(base + "/messages", json=body).status_code == 202
    assert (
        client.post(base + "/messages", json={**body, "on_device": False, "local_montage": True}).status_code
        == 409
    )
    for other in ("cloud_ai", "local_ai", "local_edit"):
        monkeypatch.setattr(cfg, "edit_mode", other)
        assert jobs.claim() is None
        assert client.post(base + "/messages", json=body).status_code == 409
    monkeypatch.setattr(cfg, "edit_mode", "on_device")
    for kind in ("build_project", "render_version"):
        job = jobs.claim(("render",))
        assert job["kind"] == kind
        pipeline.process(job, unexpected)
    snap = client.get(base).json()
    assert calls == ["whisper", "qwen", "qwen"]
    assert not snap["ai_calls"] and "PRIVATE_TEST_SPEECH" not in json.dumps(snap)
    assert snap["edit_versions"][0]["constraints"]["source"] == "on_device"
    plan = snap["edit_versions"][0]["plan"]
    assert plan["montage"]["tracks"] == [track.json()["id"]]
    assert plan["clips"][0]["cue"] == 1 and plan["clips"][0]["chapter"]
    assert "PRIVATE_NOTE" not in json.dumps(plan)
    assert snap["renders"][0]["status"] == "ready"
