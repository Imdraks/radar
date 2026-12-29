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
