"""API workflow on the database actually built by Alembic, not metadata.create_all.
Called only by the isolated migration harness; API providers are not invoked.
"""

from datetime import date, timedelta
from io import BytesIO
import json
from unittest.mock import patch
from zipfile import ZipFile
from sqlalchemy import text
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient


def run(engine):
    if not engine.url.database.startswith("radar_migration_"):
        raise RuntimeError("Migrated API check requires a migration-harness database")
    from app.main import app
    from app.db import get_db
    from app.db.session import create_database_engine
    from app.db.models.user import User, Role
    from app.db.models.workspace import Workspace
    from app.db.models.agency import Client
    from app.db.models.billing import BillingClient
    from app.core.security import get_password_hash

    with Session(engine) as db:
        user = User(
            email="migrated-api@example.com",
            full_name="TEST migration operator",
            role=Role.ADMIN,
            is_active=True,
            is_whitelisted=True,
            hashed_password=get_password_hash("Disposable-Migration-123!"),
        )
        db.add(user)
        db.flush()
        ws = Workspace(
            name="TEST migration agency",
            owner_user_id=user.id,
            plan="business",
            max_seats=3,
            legal_name="TEST issuer",
            forme_juridique="EI",
            legal_address="1 test street",
            legal_city="Paris",
            legal_postal_code="75001",
            legal_country="France",
            siret="12345678901234",
            tva_franchise=False,
            vat_number="FR12345678901",
        )
        db.add(ws)
        db.flush()
        workspace_id = ws.id
        customer = BillingClient(
            workspace_id=ws.id,
            name="TEST customer",
            address_line1="2 test street",
            city="Paris",
            postal_code="75002",
            country="France",
            siret="12345678901234",
        )
        db.add(customer)
        crm_client = Client(workspace_id=ws.id, name="TEST pipeline customer")
        db.add(crm_client)
        db.flush()
        customer_id = customer.id
        crm_client_id = crm_client.id
        db.commit()

    api_engine = create_database_engine(engine.url)

    def database():
        with Session(api_engine) as db:
            yield db

    original = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = database
    try:
        with api_engine.connect() as connection:
            assert connection.scalar(text("SHOW statement_timeout")) == "30s"
            connection.rollback()
            assert connection.scalar(text("SHOW statement_timeout")) == "30s"

        with patch(
            "app.api.agency_projects.create_project_drive_structure_task",
            lambda **kwargs: None,
        ), TestClient(app) as client:
            login = client.post(
                "/api/v1/auth/login",
                json={
                    "email": "migrated-api@example.com",
                    "password": "Disposable-Migration-123!",
                },
            )
            assert login.status_code == 200, login.text
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            for path in ("/api/v1/dossiers", "/api/v1/dossiers/"):
                dossiers = client.get(path, headers=headers, follow_redirects=False)
                assert dossiers.status_code == 200, dossiers.text
                assert dossiers.json() == []

            deal = client.post(
                "/api/v1/agency/deals",
                headers=headers,
                json={
                    "client_id": crm_client_id,
                    "title": "TEST pipeline deal",
                    "value": 105.75,
                    "source": "Referral",
                    "notes": "Initial follow-up",
                },
            )
            assert deal.status_code == 200, deal.text
            deal_path = f"/api/v1/agency/deals/{deal.json()['id']}"
            detail = client.get(deal_path, headers=headers)
            assert detail.status_code == 200
            assert detail.json()["source"] == "Referral"
            assert detail.json()["notes"] == "Initial follow-up"
            updated = client.put(
                deal_path,
                headers=headers,
                json={"status": "contacted", "value": None, "notes": None},
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["status"] == "contacted"
            assert updated.json()["value"] is None
            assert updated.json()["notes"] is None
            assert updated.json()["source"] == "Referral"

            project = client.post(
                "/api/v1/agency/projects",
                headers=headers,
                json={"name": "TEST actual migrated project"},
            )
            assert project.status_code == 200, project.text
            assert (
                client.get(
                    f"/api/v1/agency/projects/{project.json()['id']}/detail",
                    headers=headers,
                ).status_code
                == 200
            )
            calendar = "/api/v1/agency/calendar"
            for project_id in (None, project.json()["id"]):
                created = client.post(
                    calendar,
                    headers=headers,
                    json={
                        "title": "TEST migrated calendar event",
                        "start": "2027-06-01T09:00:00",
                        "project_id": project_id,
                    },
                )
                assert created.status_code == 200, created.text
                calendar_id = created.json()["id"]
                events = client.get(calendar, headers=headers)
                assert events.status_code == 200
                assert [(event["id"], event["project_id"]) for event in events.json()] == [
                    (calendar_id, project_id),
                ]
                if project_id is None:
                    exported = client.get(
                        "/api/v1/privacy/workspace-export",
                        headers=headers,
                        params={"workspace_id": workspace_id},
                    )
                    assert exported.status_code == 200
                    assert exported.headers["content-type"] == "application/zip"
                    with ZipFile(BytesIO(exported.content)) as archive:
                        rows = json.loads(archive.read("data/calendar_events.json"))
                    assert [row["id"] for row in rows] == [calendar_id]
                assert client.delete(f"{calendar}/{calendar_id}", headers=headers).status_code == 200

            event = client.post(
                "/api/v1/events",
                headers=headers,
                json={
                    "name": "TEST migrated event",
                    "starts_at": "2027-06-01T12:00:00",
                    "ends_at": "2027-06-01T23:00:00",
                    "forecast_budget": "1000",
                },
            )
            assert event.status_code == 201, event.text
            invoice = client.post(
                "/api/v1/billing/invoices",
                headers=headers,
                json={
                    "title": "TEST migrated invoice",
                    "due_date": (date.today() + timedelta(days=30)).isoformat(),
                    "legal_details": {
                        "service_date": date.today().isoformat(),
                        "customer_type": "professional",
                        "early_payment_terms": "Aucun escompte convenu",
                        "late_payment_basis": "ecb_plus_10",
                    },
                    "client_id": customer_id,
                    "items": [
                        {"description": "Service", "quantity": "1", "unit_price": "100"}
                    ],
                },
            )
            assert invoice.status_code == 200, invoice.text
            path = f"/api/v1/billing/invoices/{invoice.json()['id']}"
            assert client.post(path + "/send", headers=headers).status_code == 200
            assert (
                client.patch(
                    path, headers=headers, json={"status": "DRAFT"}
                ).status_code
                == 409
            )
            paid = client.post(
                path + "/payment",
                headers=headers,
                json={"amount_paid": "120", "expected_amount_paid": "0"},
            )
            assert paid.status_code == 200, paid.text
            assert client.get(path + "/pdf", headers=headers).status_code == 200
            print(
                "PASS migrated API: real login, pipeline, project/detail, calendar and workspace export, "
                "event, invoice issue/payment/PDF, forbidden transition",
                flush=True,
            )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
        api_engine.dispose()
