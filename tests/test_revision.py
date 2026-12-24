"""Scripted contract tests for scoped chat changes. No model quality is inferred."""

from uuid import UUID, uuid4

import pytest

from vmerger import jobs, pipeline, worker
from vmerger.config import settings
from vmerger.contracts import MusicChoice, ProjectPlan, Review, StoryPlan
from vmerger.db import connect


@pytest.mark.integration
def test_chat_rooftop_missing_rejection_and_one_correction(client, monkeypatch):
    cfg = settings()
    monkeypatch.setattr(cfg, "edit_mode", "local_edit")
    project = client.post("/api/sample").json()
    a, b, c, d = project["settings"]["sample"]
    base = "/api/projects/" + project["id"]
    clips = [{"asset_id": key, "start": 0, "end": seconds} for key, seconds in [(a, 2), (b, 3), (c, 3)]]
    clips[-1]["effect"] = "fade"
    body = {"request_id": str(uuid4()), "plan": {"title": "Before", "summary": "", "clips": clips}}
    current = client.post(base + "/cuts", json=body).json()
    assert worker.run_once()
    monkeypatch.setattr(cfg, "edit_mode", "cloud_ai")
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-without-transport")
    monkeypatch.setattr(cfg, "ai_correction", True)
    with connect() as db:
        db.execute("UPDATE assets SET status='ready' WHERE project_id=%s", (project["id"],))

    def request():
        response = client.post(
            base + "/messages",
            json={
                "text": "Оставь первые пять секунд как есть, замени финальный кадр на вид с крыши и убери эффект в конце",
                "story_id": current["story_id"],
                "context_version_id": current["version_id"],
                "request_id": str(uuid4()),
            },
        )
        assert response.status_code == 202, response.text
        return jobs.claim()

    job = request()
    with pytest.raises(jobs.EditError, match="No rooftop") as missing:
        pipeline.process(job, lambda _: object())
    jobs.fail(job, missing.value)
    # This annotation tests the validator only. The actual generated clip is yellow.
    with connect() as db:
        db.execute(
            """INSERT INTO segments(project_id,asset_id,start_us,end_us,description,
            search_text,analysis_fingerprint) VALUES (%s,%s,0,4000000,'Fixture rooftop','test','test')""",
            (project["id"], d),
        )

    class Scripted:
        attempts = 0
        correct = False

        def call(self, role, prompt, schema):
            proposal = StoryPlan.model_validate(body["plan"])
            if role == "director":
                return ProjectPlan(stories=[proposal])
            if role == "music":
                return MusicChoice(rationale="No music")
            if role == "editor":
                self.attempts += 1
                if self.attempts == 2:
                    assert "allowed_sources" in prompt and "issues" in prompt and "Оставь" not in prompt
                    if self.correct:
                        proposal.clips[-1] = proposal.clips[-1].model_copy(
                            update={"asset_id": UUID(d), "effect": "none"}
                        )
                return proposal
            return Review(approved=True, issues=[])

    bad = Scripted()
    job = request()
    with pytest.raises(jobs.EditError, match="rejected") as rejected:
        pipeline.process(job, lambda _: bad)
    jobs.fail(job, rejected.value)
    assert bad.attempts == 2
    snapshot = client.get(base).json()
    assert len(snapshot["edit_versions"]) == 1
    assert snapshot["stories"][0]["current_version_id"] == current["version_id"]
    fixed = Scripted()
    fixed.correct = True
    pipeline.process(request(), lambda _: fixed)
    assert fixed.attempts == 2
    assert worker.run_once()
    snapshot = client.get(base).json()
    assert len(snapshot["renders"]) == 2
    version = snapshot["edit_versions"][-1]
    assert version["plan"]["clips"][-1]["asset_id"] == d
    assert version["plan"]["clips"][-1]["effect"] == "none"
    assert version["constraints"] == {"source": "ai", "protect_seconds": 5}
    assert version["id"] == snapshot["stories"][0]["current_version_id"]
