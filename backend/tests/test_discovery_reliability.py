from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from kombu.exceptions import OperationalError

from app.db.models.discovery import (
    DiscoveryArtist,
    DiscoveryCandidate,
    DiscoveryComputedMetrics,
    DiscoveryEnrichmentJob,
    DiscoverySnapshot,
)
from app.workers.discovery_pipeline import run_enrichment_pipeline


@pytest.mark.parametrize("published", [None, 0, 124_673])
def test_discovery_only_presents_an_observed_zero(
    client, actors, headers, db_session, published
):
    workspace = actors[1][0]
    workspace.plan = "premium"
    artist = DiscoveryArtist(
        workspace_id=workspace.id, canonical_name="Artist", normalized_name="artist"
    )
    db_session.add(artist)
    db_session.flush()
    payload = (
        {}
        if published is None
        else {
            "monthly_listeners": published,
            "monthly_listeners_source": "spotify_public",
        }
    )
    db_session.add_all(
        [
            DiscoveryComputedMetrics(
                artist_id=artist.id, monthly_listeners=published or 0, score=4
            ),
            DiscoverySnapshot(
                artist_id=artist.id,
                source="SPOTIFY",
                status="PARTIAL" if published is None else "OK",
                parser_version="v5.1-public-links",
                raw_payload=payload,
                ttl_expires_at=datetime.utcnow() + timedelta(hours=12),
            ),
            DiscoveryCandidate(
                artist_id=artist.id,
                workspace_id=workspace.id,
                candidate_type="RECOMMENDED",
                rank_score=4,
                ttl_expires_at=datetime.utcnow() + timedelta(hours=12),
            ),
        ]
    )
    db_session.commit()
    auth = headers()
    detail = client.get(f"/api/v1/discovery/artist/{artist.id}", headers=auth)
    assert detail.status_code == 200, detail.text
    assert detail.json()["monthly_listeners"] == published
    assert ("monthly_listeners" in detail.json()["missing_data"]) == (published is None)
    for path in ["/api/v1/discovery/artists", "/api/v1/discovery/feed/RECOMMENDED"]:
        response = client.get(path, headers=auth)
        assert response.status_code == 200, response.text
        cards = response.json()
        cards = cards["artists"] if isinstance(cards, dict) else cards
        assert cards[0]["monthly_listeners"] == published
    if published in (None, 0):
        filtered = client.get(
            "/api/v1/discovery/feed/RECOMMENDED?listeners_max=0", headers=auth
        )
        assert bool(filtered.json()["artists"]) == (published == 0)


@pytest.mark.parametrize("refresh", [False, True])
def test_queue_failure_is_visible_and_retry_publishes_once(
    client, actors, headers, db_session, monkeypatch, refresh
):
    workspace = actors[1][0]
    workspace.plan = "premium"
    if refresh:
        artist = DiscoveryArtist(
            workspace_id=workspace.id, canonical_name="Artist", normalized_name="artist"
        )
        db_session.add(artist)
        db_session.flush()
        route = f"/api/v1/discovery/artist/{artist.id}/refresh"
        kwargs = {}
    else:
        route = "/api/v1/discovery/search"
        kwargs = {"json": {"query": "Artist", "input_type": "NAME"}}
    db_session.commit()
    auth = headers()
    attempts = []

    def enqueue(job_id):
        attempts.append(job_id)
        if len(attempts) == 1:
            raise OperationalError("private broker detail")
        return SimpleNamespace(id=str(uuid4()))

    monkeypatch.setattr(run_enrichment_pipeline, "delay", enqueue)
    failed = client.post(route, headers=auth, **kwargs)
    assert failed.status_code == 503
    assert "private broker detail" not in failed.text
    assert len(attempts) == 1
    old = db_session.query(DiscoveryEnrichmentJob).filter_by(id=attempts[0]).one()
    assert (
        old.status == "FAILED"
        and old.error_code == "QUEUE_UNAVAILABLE"
        and old.completed_at
    )
    # A message that reached the worker despite the publication error cannot revive the failed job.
    monkeypatch.setattr("app.workers.discovery_pipeline.get_db", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)
    assert run_enrichment_pipeline.run(attempts[0])["status"] == "FAILED"
    retry = client.post(route, headers=auth, **kwargs)
    assert retry.status_code == 200 and retry.json()["id"] == attempts[1]
    duplicate = client.post(route, headers=auth, **kwargs)
    assert duplicate.json()["id"] == retry.json()["id"] and len(attempts) == 2
    new = db_session.query(DiscoveryEnrichmentJob).filter_by(id=attempts[1]).one()
    assert new.status == "QUEUED" and new.celery_task_id


def test_retry_retires_old_unpublished_jobs_only_in_current_workspace(
    client, actors, headers, db_session
):
    workspace, other_workspace = actors[1]
    workspace.plan = "premium"
    stale = datetime.utcnow() - timedelta(hours=1)
    orphaned = DiscoveryEnrichmentJob(
        workspace_id=workspace.id,
        input_type="NAME",
        input_value="Artist",
        updated_at=stale,
    )
    separate = DiscoveryEnrichmentJob(
        workspace_id=other_workspace.id,
        input_type="NAME",
        input_value="Artist",
        updated_at=stale,
    )
    already_published = DiscoveryEnrichmentJob(
        workspace_id=workspace.id,
        input_type="NAME",
        input_value="Another artist",
        updated_at=stale,
        celery_task_id=str(uuid4()),
    )
    db_session.add_all([orphaned, separate, already_published])
    db_session.commit()
    auth = headers()
    response = client.post(
        "/api/v1/discovery/search", headers=auth, json={"query": "Artist"}
    )
    assert response.status_code == 200 and response.json()["id"] != str(orphaned.id)
    for row in [orphaned, separate, already_published]:
        db_session.refresh(row)
    assert orphaned.status == "FAILED" and orphaned.error_code == "QUEUE_NOT_STARTED"
    assert separate.status == "QUEUED" and already_published.status == "QUEUED"
    queue = client.get("/api/v1/discovery/queue", headers=auth)
    assert queue.status_code == 200 and queue.json()["pending"] == 2
    assert any(item["error_code"] == "QUEUE_NOT_STARTED" for item in queue.json()["jobs"])
    existing = client.post(
        "/api/v1/discovery/search", headers=auth, json={"query": "Another artist"}
    )
    assert existing.json()["id"] == str(already_published.id)
