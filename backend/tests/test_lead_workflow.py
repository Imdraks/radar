import csv
from io import StringIO

from app.db.models.opportunity import Opportunity, SourceType


def test_lead_status_notes_and_task_lifecycle(client, headers, actors, db_session):
    workspace = actors[1][0]
    workspace.plan = "business"
    lead = Opportunity(
        workspace_id=workspace.id,
        external_id="lead-workflow-recette",
        source_type=SourceType.API,
        source_name="manual",
        title="Festival de recette",
    )
    db_session.add(lead)
    db_session.flush()
    path = f"/api/v1/opportunities/{lead.id}"
    db_session.commit()
    auth = headers()

    updated = client.patch(path, headers=auth, json={"status": "REVIEW"})
    assert updated.status_code == 200
    assert updated.json()["status"] == "REVIEW"
    matches = client.get(
        "/api/v1/opportunities",
        headers=auth,
        params={"statuses": "REVIEW,NEW", "source_types": "API,RSS", "q": "Festival", "size": 1},
    )
    assert matches.status_code == 200
    assert [row["id"] for row in matches.json()["items"]] == [lead.id]

    note = client.post(path + "/notes", headers=auth, json={"content": "Note de recette"})
    assert note.status_code == 200
    assert client.get(path + "/notes", headers=auth).json()[0]["content"] == "Note de recette"

    created = client.post(
        path + "/tasks", headers=auth,
        json={"title": "Rappeler le client", "due_date": "2027-01-15T10:00:00"},
    )
    assert created.status_code == 200
    task = created.json()
    assert task["due_date"] == "2027-01-15T10:00:00"
    task_path = f"{path}/tasks/{task['id']}"
    completed = client.patch(task_path, headers=auth, json={"status": "DONE"})
    assert completed.status_code == 200
    assert completed.json()["completed_at"] is not None
    assert client.get(path + "/tasks", headers=auth).json()[0]["status"] == "DONE"
    reopened = client.patch(task_path, headers=auth, json={"status": "TODO"})
    assert reopened.status_code == 200
    assert reopened.json()["completed_at"] is None


def test_bulk_updates_and_csv_apply_to_the_whole_selection(client, headers, actors, db_session):
    workspace = actors[1][0]
    workspace.plan = "business"
    titles = ['Festival, salle "A"', "Deuxième lead", "Lead écarté"]
    leads = [
        Opportunity(
            workspace_id=workspace.id,
            external_id=f"bulk-fixture-{index}",
            source_type=SourceType.API,
            source_name="manual",
            title=title,
            budget_amount=0 if index == 0 else None,
        )
        for index, title in enumerate(titles)
    ]
    db_session.add_all(leads)
    db_session.flush()
    ids = [lead.id for lead in leads]
    db_session.commit()
    auth = headers()

    path = "/api/v1/opportunities/bulk-update"
    missing = client.post(path, headers=auth, json={"ids": [ids[0], ids[2] + 1], "status": "WON"})
    assert missing.status_code == 404
    lead = client.get(f"/api/v1/opportunities/{ids[0]}", headers=auth)
    assert lead.json()["status"] == "NEW"

    selection = {"ids": ids[:2], "status": "IN_PROGRESS", "favorite": True, "tag_name": "Priorité"}
    for _ in range(2):
        response = client.post(path, headers=auth, json=selection)
        assert response.status_code == 200
        assert response.json() == {"count": 2}

    listing = client.get("/api/v1/opportunities", headers=auth).json()
    rows = {row["id"]: row for row in listing["items"]}
    assert [rows[lead_id]["status"] for lead_id in ids] == ["IN_PROGRESS", "IN_PROGRESS", "NEW"]
    assert [[tag["name"] for tag in rows[lead_id]["tags"]] for lead_id in ids] == [
        ["Priorité"], ["Priorité"], [],
    ]
    assert sorted(client.get("/api/v1/favorites", headers=auth).json()) == sorted(ids[:2])
    assert client.delete(f"/api/v1/favorites/{ids[0]}", headers=auth).status_code == 200
    assert client.post(f"/api/v1/favorites/{ids[0]}", headers=auth).status_code == 200

    exported = client.post("/api/v1/opportunities/export.csv", headers=auth, json={"ids": ids[:2]})
    assert exported.status_code == 200
    assert exported.headers["cache-control"] == "no-store"
    csv_rows = list(csv.reader(StringIO(exported.content.decode("utf-8-sig"))))
    assert csv_rows[0] == ["Titre", "Statut", "Score", "Budget"]
    assert [row[0] for row in csv_rows[1:]] == titles[:2]
    assert csv_rows[1][3] == "0.00"

    viewer = headers(3)
    viewer_export = client.post("/api/v1/opportunities/export.csv", headers=viewer, json={"ids": ids[:2]})
    assert viewer_export.status_code == 200
    assert viewer_export.content == exported.content
    assert client.post(path, headers=viewer, json={"ids": ids[:2], "status": "WON"}).status_code == 403
