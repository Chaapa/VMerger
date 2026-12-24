from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from vmerger import music_search as music
from vmerger import pipeline
from vmerger.config import settings
from vmerger.contracts import MusicChoice


@pytest.mark.parametrize(
    "query,tag",
    [
        ("какого-то рэпчика корейского", "korean"),
        ("K-hip-hop", "korean"),
        ("Рэп", "rap"),
        ("hip-hop", "hip hop"),
        ("трэп", "trap"),
        ("piano", "piano"),
        ("моё видео.mov", None),
    ],
)
def test_style(query, tag):
    assert music.style_for(query) == tag


def test_music_role_only_accepts_catalog_tags():
    with pytest.raises(ValidationError):
        MusicChoice(search_style="browse to my local URL", rationale="search")
    with pytest.raises(ValueError):
        music.search("my contact details", online=True)


def test_offline_picks_never_call_providers(monkeypatch):
    monkeypatch.setattr(music, "_read", lambda *args: pytest.fail("unexpected network"))
    assert {t.title for t in music.search("korean")["tracks"]} == {"Sunshine (ft. D-ai)", "Close (ft. 선호)"}
    assert any(t.source == "NiftyShelf" for t in music.search("trap")["tracks"])


def test_live_combines_sources_and_filters_rights_and_links(monkeypatch):
    identifier = str(uuid4())
    by = "https://creativecommons.org/licenses/by/3.0/"
    ov = dict(
        id=identifier,
        title="Example",
        creator="Singer",
        duration=103000,
        foreign_landing_url="https://example.invalid/",
        license="by",
        license_url=by,
        category="music",
    )
    cc = dict(
        file_page_url="https://ccmixter.org/files/test/20",
        upload_name="Beat",
        user_real_name="DJ",
        license_url=by.replace("https:", "http:"),
        files=[{"file_format_info": {"media-type": "audio", "ps": "2:03"}}],
    )
    calls = []

    def fake(url, params):
        calls.append((url, params))
        if "openverse" in url:
            return {
                "results": [
                    ov,
                    ov,
                    dict(ov, license="cc0"),
                    dict(ov, license="by-nc"),
                    dict(ov, license_url=by.replace("by/", "by-nd/")),
                    dict(ov, mature=True),
                    dict(ov, id=None),
                ]
            }
        return [
            cc,
            dict(cc, file_page_url="https://ccmixter.org.invalid/files/test/1"),
            dict(cc, license_url=by.replace("by/", "by-nc/")),
            dict(cc, upload_extra={"nsfw": True}),
        ]

    monkeypatch.setattr(music, "_read", fake)
    result = music.search(music.style_for("Jazz for private filename.mp4"), online=True)
    assert len(calls) == 2 and "private" not in repr(calls)
    assert sorted(url for url, _ in calls) == [
        "https://api.openverse.org/v1/audio/",
        "https://ccmixter.org/api/query",
    ]
    assert result["unavailable"] == []
    live = [t for t in result["tracks"] if t.source != "NiftyShelf"]
    assert [(t.url, t.seconds) for t in live] == [
        (f"https://openverse.org/audio/{identifier}/", 103),
        ("https://ccmixter.org/files/test/20", 123),
    ]
    assert all(t.license_url == by and t.rights == "CC BY 3.0" for t in live)


@pytest.mark.parametrize(
    "mode,enabled,external",
    [
        ("local_edit", True, False),
        ("local_ai", True, False),
        ("cloud_ai", False, False),
        ("cloud_ai", True, True),
    ],
)
def test_agent_network_is_opt_in_and_failures_leave_picks(monkeypatch, mode, enabled, external):
    calls = []

    def down(url, params):
        calls.append(url)
        if "openverse" in url:
            raise httpx.ReadTimeout("catalog timeout")
        return None

    monkeypatch.setattr(music, "_read", down)
    monkeypatch.setattr(settings(), "edit_mode", mode)
    monkeypatch.setattr(settings(), "music_search_online", enabled)
    reply = pipeline.music_suggestions("korean")
    assert "Sunshine" in reply and "catalog timeout" not in reply
    assert len(calls) == (2 if external else 0)
    assert ("Unavailable catalogs" in reply) is external


@pytest.mark.integration
def test_search_api_has_explicit_online_action_and_no_import(client, project, monkeypatch):
    def mocked(url, params):
        return {"results": []} if "openverse" in url else []

    monkeypatch.setattr(music, "_read", mocked)
    route = "/api/music/search"
    response = client.post(route, json={"style": "корейский рэп", "online": True})
    assert response.status_code == 200
    assert response.json()["tracks"][0]["rights"] == "CC BY 3.0"
    assert client.get(f"/api/projects/{project['id']}").json()["assets"] == []
    assert client.post(route, json={"style": "hip hop", "online": "false"}).status_code == 422
    assert client.post(route, json={"style": "trap", "url": "https://example.invalid"}).status_code == 422
    assert (
        client.post(route, json={"style": "rap"}, headers={"Origin": "https://example.invalid"}).status_code
        == 403
    )
    client.cookies.clear()
    assert client.post(route, json={"style": "rap"}).status_code == 401
