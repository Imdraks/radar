from io import BytesIO
import json
from zipfile import ZipFile


CALENDAR = "/api/v1/agency/calendar"


def test_standalone_calendar_event_survives_reload_and_can_be_changed(client, headers, actors):
    owner = headers()
    created = client.post(CALENDAR, headers=owner, json={
        "title": "Réunion interne",
        "start": "2026-07-14T09:00:00",
    })
    assert created.status_code == 200, created.text
    event = created.json()
    assert event["project_id"] is None

    listed = client.get(CALENDAR, headers=owner, params={
        "start_date": "2026-07-14T00:00:00",
        "end_date": "2026-07-14T23:59:59",
    })
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()] == [event["id"]]
    assert client.get(CALENDAR, headers=headers(1)).json() == []

    url = f"{CALENDAR}/{event['id']}"
    assert client.get(url, headers=owner).json()["title"] == "Réunion interne"
    updated = client.put(url, headers=owner, json={"title": "Réunion déplacée"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["title"] == "Réunion déplacée"

    workspace_id = actors[1][0].id
    archive = client.get(
        "/api/v1/privacy/workspace-export", headers=owner, params={"workspace_id": workspace_id}
    )
    assert archive.status_code == 200
    with ZipFile(BytesIO(archive.content)) as exported:
        rows = json.loads(exported.read("data/calendar_events.json"))
    assert [(row["id"], row["workspace_id"], row["title"]) for row in rows] == [
        (event["id"], workspace_id, "Réunion déplacée"),
    ]

    assert client.delete(url, headers=owner).status_code == 200
    assert client.get(url, headers=owner).status_code == 404
