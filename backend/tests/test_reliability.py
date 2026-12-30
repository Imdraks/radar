from unittest.mock import patch
import pytest
from app.db.models.discovery import DiscoveryArtist, DiscoveryEnrichmentJob


def test_foreign_collaborator_cannot_be_assigned(client, db_session, actors, headers, monkeypatch):
    monkeypatch.setattr('app.api.agency_projects.create_project_drive_structure_task', lambda **kwargs: None)
    created = client.post('/api/v1/agency/projects', headers=headers(), json={'name':'Agency project'})
    assert created.status_code == 200
    response = client.post(f"/api/v1/agency/projects/{created.json()['id']}/tasks", headers=headers(), json={'title':'Task','assignee_id':actors[0][1].id})
    assert response.status_code == 422


def test_unavailable_event_source_is_an_error_not_a_demo(client, db_session, actors, headers):
    actors[1][0].plan = 'premium'; db_session.commit()
    with patch('app.db.models.artist_event.ArtistEvent.to_map_dict', side_effect=RuntimeError('provider data unavailable')):
        # No collected event exists: the response is explicitly empty, never generated.
        response = client.get('/api/v1/map/artist-events', headers=headers())
    assert response.status_code == 200, response.text
    assert response.json()['events'] == []
    assert response.json()['source'] == 'no_collected_events'


def test_transient_pipeline_failure_is_queued_for_bounded_retry(db_session, actors, monkeypatch):
    from app.workers.discovery_pipeline import run_enrichment_pipeline
    workspace = actors[1][0]
    artist = DiscoveryArtist(workspace_id=workspace.id, canonical_name='Artist', normalized_name='artist')
    db_session.add(artist); db_session.flush()
    job = DiscoveryEnrichmentJob(workspace_id=workspace.id, input_type='NAME',input_value='Artist', status='QUEUED')
    db_session.add(job); db_session.commit()
    monkeypatch.setattr('app.workers.discovery_pipeline.get_db', lambda: db_session)
    monkeypatch.setattr(db_session,'close',lambda: None)
    monkeypatch.setattr('app.workers.discovery_pipeline.step_match', lambda *args: artist.id)
    def timeout(*args): raise TimeoutError('provider timeout')
    monkeypatch.setattr('app.workers.discovery_pipeline.step_viberate', timeout)
    with pytest.raises(TimeoutError):
        run_enrichment_pipeline.run(str(job.id))
    db_session.refresh(job)
    assert job.status == 'QUEUED'
    assert job.error_code == 'TIMEOUT'
    assert run_enrichment_pipeline.max_retries == 3


def test_missing_observations_do_not_create_a_booking_fee():
    from app.workers.discovery_pipeline import estimate_fees
    assert estimate_fees(0,0,0) == (None,None)


def test_expired_subscription_does_not_authorize_paid_api(client, db_session, actors, headers):
    from datetime import datetime,timedelta
    workspace = actors[1][0]
    workspace.plan = 'business'
    workspace.plan_expires_at = datetime.utcnow()-timedelta(days=1)
    db_session.commit()
    assert client.get('/api/v1/billing/quotes', headers=headers()).status_code == 403
    assert 'invoices' not in client.get('/api/v1/subscription/current', headers=headers()).json()['available_features']


def test_legacy_project_without_direct_workspace_id_remains_accessible(client, db_session, actors, headers):
    from app.db.models.agency import Project,Client
    customer = Client(workspace_id=actors[1][0].id,name='Historical customer')
    db_session.add(customer);db_session.flush()
    project = Project(client_id=customer.id,name='Historical project',workspace_id=None)
    db_session.add(project);db_session.commit()
    response = client.get(f'/api/v1/agency/projects/{project.id}/detail',headers=headers())
    assert response.status_code == 200,response.text
    assert client.get(f'/api/v1/agency/projects/{project.id}/detail',headers=headers(1)).status_code == 404


def test_client_deletion_preserves_linked_projects_and_deals(
    client, db_session, actors, headers
):
    from app.db.models.agency import Client, Deal, DealStatus, Project, ProjectStatus

    workspace = actors[1][0]
    workspace.plan = "business"
    project_client = Client(workspace_id=workspace.id, name="Client du projet archivé")
    deal_client = Client(workspace_id=workspace.id, name="Client du deal clos")
    unused_client = Client(workspace_id=workspace.id, name="Client sans relation")
    db_session.add_all([project_client, deal_client, unused_client])
    db_session.flush()
    project = Project(
        name="Historique projet", client_id=project_client.id,
        workspace_id=None, status=ProjectStatus.ARCHIVED,
    )
    deal = Deal(
        title="Historique commercial", client_id=deal_client.id, status=DealStatus.LOST,
    )
    db_session.add_all([project, deal])
    db_session.commit()
    authorization = headers()

    for customer, relation in [(project_client, project), (deal_client, deal)]:
        response = client.delete(f"/api/v1/agency/clients/{customer.id}", headers=authorization)
        assert response.status_code == 409, response.text
        db_session.refresh(relation)
        assert relation.client_id == customer.id
        preserved = client.get(f"/api/v1/agency/clients/{customer.id}", headers=authorization)
        assert preserved.status_code == 200

    response = client.delete(f"/api/v1/agency/clients/{unused_client.id}", headers=authorization)
    assert response.status_code == 200
    assert client.get(f"/api/v1/agency/clients/{unused_client.id}", headers=authorization).status_code == 404


def test_crm_directory_search_and_totals_cover_the_entire_workspace(
    client, db_session, actors, headers
):
    from app.db.models.agency import Client, Deal, DealStatus, Project, ProjectStatus

    workspace, other_workspace = actors[1]
    workspace.plan = "business"
    customers = [Client(workspace_id=workspace.id, name=f"Client {index:02}") for index in range(51)]
    customers[0].contacts = [{"email": "contactxdernier@example.com"}]
    customers[50].contacts = [{"name": None, "email": "contact_dernier@example.com"}]
    other_customer = Client(
        workspace_id=other_workspace.id,
        name="Client d’un autre espace",
        contacts=[{"email": "contact_dernier@example.com"}],
    )
    db_session.add_all([*customers, other_customer])
    db_session.flush()
    db_session.add_all([
        Project(name="Actif", client_id=customers[50].id, workspace_id=workspace.id),
        Project(name="Archivé", client_id=customers[0].id, status=ProjectStatus.ARCHIVED),
        Deal(title="Gagné", client_id=customers[50].id, status=DealStatus.WON, value=1250.50),
        Deal(title="Perdu", client_id=customers[0].id, status=DealStatus.LOST, value=9999),
        Deal(title="En cours", client_id=customers[50].id, value=40),
        Deal(title="Hors espace", client_id=other_customer.id, status=DealStatus.WON, value=9000),
    ])
    db_session.commit()
    authorization = headers(3)
    path = "/api/v1/agency/clients"

    legacy = client.get(path, headers=authorization, params={"limit": 50})
    assert legacy.status_code == 200 and len(legacy.json()) == 50

    first = client.post(path + "/search", headers=authorization, json={"limit": 50})
    assert first.status_code == 200
    assert first.headers["Cache-Control"] == "no-store"
    assert first.json()["has_more"] is True
    assert [row["id"] for row in first.json()["items"]] == [customer.id for customer in customers[:50]]
    last = client.post(path + "/search", headers=authorization, json={"skip": 50})
    assert last.json()["has_more"] is False
    assert [row["id"] for row in last.json()["items"]] == [customers[50].id]

    search = client.post(path + "/search", headers=authorization, json={"search": "CONTACT_DERNIER"})
    assert search.status_code == 200, search.text
    assert [(row["id"], row["total_value"]) for row in search.json()["items"]] == [(customers[50].id, 1250.50)]
    assert client.post(
        path + "/search", headers=authorization, params={"workspace_id": other_workspace.id}, json={}
    ).status_code == 403

    summary = client.get(path + "/summary", headers=authorization)
    assert summary.status_code == 200, summary.text
    assert summary.headers["Cache-Control"] == "no-store"
    assert summary.json() == {
        "client_count": 51, "active_projects_count": 1,
        "active_deals_count": 1, "total_value": 1250.50,
    }


def test_project_directory_search_and_production_respect_workspace(
    client, db_session, actors, headers
):
    from app.db.models.agency import Client, Deliverable, DeliverableStatus, Project, ProjectStatus

    workspace, other_workspace = actors[1]
    legacy_client = Client(workspace_id=workspace.id, name="Client_nord")
    current_client = Client(workspace_id=workspace.id, name="ClientXnord")
    foreign_client = Client(workspace_id=other_workspace.id, name="Client_nord")
    db_session.add_all([legacy_client, current_client, foreign_client])
    db_session.flush()
    legacy = Project(name="Projet historique", client_id=legacy_client.id, status=ProjectStatus.ARCHIVED)
    db_session.add(legacy)
    db_session.flush()
    projects = [
        Project(name=f"Nouveau projet {index:02}", client_id=current_client.id, workspace_id=workspace.id)
        for index in range(50)
    ]
    foreign = Project(name="Projet historique", client_id=foreign_client.id, workspace_id=other_workspace.id)
    db_session.add_all([*projects, foreign])
    db_session.flush()
    db_session.add_all([
        Deliverable(name="Livrable en attente", project_id=legacy.id),
        Deliverable(name="Livrable approuvé", project_id=legacy.id, status=DeliverableStatus.APPROVED),
        Deliverable(name="Autre projet", project_id=projects[0].id),
        Deliverable(name="Autre espace", project_id=foreign.id),
    ])
    db_session.commit()
    authorization = headers(3)
    path = "/api/v1/agency/projects"

    first = client.post(path + "/search", headers=authorization, json={"limit": 50})
    assert first.status_code == 200, first.text
    assert first.headers["Cache-Control"] == "no-store"
    assert first.json()["total"] == 51
    assert [row["id"] for row in first.json()["items"]] == [project.id for project in reversed(projects)]

    last = client.post(path + "/search", headers=authorization, json={"skip": 50})
    assert last.status_code == 200, last.text
    [item] = last.json()["items"]
    assert (item["id"], item["deliverables_count"], item["progress_percent"]) == (legacy.id, 2, 50)

    for term in ("CLIENT_NORD", "HISTORIQUE"):
        matching = client.post(path + "/search", headers=authorization, json={"search": term})
        assert matching.status_code == 200, matching.text
        assert matching.json() == {"total": 1, "items": [item]}
        assert client.post(
            path + "/search", headers=authorization, json={"search": term, "status": "active"}
        ).json() == {"total": 0, "items": []}

    assert client.post(
        path + "/search", headers=authorization, params={"workspace_id": other_workspace.id}, json={}
    ).status_code == 403
    assert client.get(f"{path}/{foreign.id}", headers=authorization).status_code == 404
    board = client.get("/api/v1/agency/production", headers=authorization, params={"project_id": legacy.id})
    assert board.status_code == 200, board.text
    assert board.json()["total_items"] == 2
    assert {row["name"] for column in board.json()["columns"] for row in column["items"]} == {
        "Livrable en attente", "Livrable approuvé",
    }


def test_calendar_deadline_range_is_scoped_and_paginates_equal_dates(client, db_session, actors, headers):
    from datetime import datetime
    from app.db.models.opportunity import Opportunity, SourceType

    workspace, other_workspace = actors[1]
    workspace.plan = "business"
    first = datetime(2026, 3, 1)
    last = datetime(2026, 3, 31, 23, 59, 59, 999999)
    examples = [
        (workspace, first, "Échéance Alpha"),
        (workspace, first, "Échéance Bêta"),
        (workspace, first, "Échéance Gamma"),
        (workspace, last, "Échéance finale"),
        (workspace, datetime(2026, 2, 28, 23, 59), "Avant la période"),
        (workspace, datetime(2026, 4, 1), "Après la période"),
        (other_workspace, first, "Autre espace"),
    ]
    db_session.add_all([
        Opportunity(
            workspace_id=space.id, title=title, external_id=f"calendar-deadline-{index}",
            source_type=SourceType.API, source_name="test", deadline_at=deadline,
        )
        for index, (space, deadline, title) in enumerate(examples)
    ])
    db_session.commit()
    filters = {
        "workspace_id": workspace.id, "deadline_after": first.isoformat(),
        "deadline_before": last.isoformat(), "sort_by": "deadline_at", "sort_order": "asc", "size": 2,
    }

    for page, titles in [
        (1, ["Échéance Alpha", "Échéance Bêta"]),
        (2, ["Échéance Gamma", "Échéance finale"]),
    ]:
        response = client.get("/api/v1/opportunities", headers=headers(3), params={**filters, "page": page})
        assert response.status_code == 200, response.text
        result = response.json()
        assert (result["total"], result["pages"]) == (4, 2)
        assert [item["title"] for item in result["items"]] == titles


def test_capture_preserves_selected_multiword_mentions(client, actors, headers):
    workspace = actors[1][0]
    path = f"/api/v1/inbox?workspace_id={workspace.id}"
    text = 'Écrire à contact@example.com @"Client \\"Nord\\"" #"Projet Été" #interne type:task'
    saved = client.post(path, headers=headers(), json={"text": text})
    assert saved.status_code == 201, saved.text
    data = saved.json()
    assert data["mentioned_client"] == 'Client "Nord"'
    assert data["mentioned_project"] == "Projet Été"
    assert data["tags"] == ["Projet Été", "interne"]
    assert data["type"] == "task"
    assert data["text"] == text

    plain = client.post(path, headers=headers(), json={"text": "Écrire à contact@example.com @Client #projet"})
    assert plain.status_code == 201
    assert plain.json()["mentioned_client"] == "Client"
    assert plain.json()["mentioned_project"] == "projet"


def test_seat_limit_is_enforced_when_adding_a_member(client, db_session, actors, headers):
    workspace = actors[1][0]
    workspace.max_seats=2  # Owner and existing viewer already fill the contract.
    db_session.commit()
    response = client.post(f'/api/v1/workspaces/{workspace.id}/members',headers=headers(),json={'user_email':actors[0][1].email})
    assert response.status_code == 409,response.text
