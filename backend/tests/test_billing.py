from decimal import Decimal

import pytest

from app.db.models.billing import BillingClient


def ready_to_issue(db, workspace, invoice_id):
    from app.db.models.billing import Invoice

    workspace.legal_name = "TEST — Agency"
    workspace.forme_juridique = "EI"
    workspace.legal_address = "1 rue de test"
    workspace.legal_city = "Paris"
    workspace.legal_postal_code = "75001"
    workspace.legal_country = "France"
    workspace.siret = "12345678901234"
    workspace.tva_franchise = False
    workspace.vat_number = "FR12345678901"
    client = BillingClient(
        workspace_id=workspace.id,
        name="TEST customer",
        address_line1="2 rue de test",
        city="Paris",
        postal_code="75002",
        country="France",
        siret="12345678901234",
    )
    db.add(client)
    db.flush()
    invoice = db.get(Invoice, invoice_id)
    invoice.client_id = client.id
    from datetime import date, timedelta

    invoice.due_date = date.today() + timedelta(days=30)
    invoice.legal_details = {
        "service_date": date.today().isoformat(),
        "customer_type": "professional",
        "early_payment_terms": "Aucun escompte convenu",
        "late_payment_basis": "ecb_plus_10",
    }
    db.commit()
    return client


def test_quote_invoice_payment_lifecycle_and_tenant_isolation(
    client, db_session, actors, headers
):
    for ws in actors[1]:
        ws.plan = "business"
    db_session.commit()

    def quote_for(index):
        response = client.post(
            "/api/v1/billing/quotes",
            headers=headers(index),
            json={
                "title": "Production service",
                "items": [
                    {
                        "description": "Day of production",
                        "quantity": "2",
                        "unit_price": "100",
                    }
                ],
            },
        )
        assert response.status_code == 200, response.text
        assert Decimal(response.json()["total"]) == Decimal("240")
        return response.json()

    quote = quote_for(0)
    other = quote_for(1)
    assert quote["reference"] == other["reference"]  # Tenant numbering is independent.
    assert (
        client.get(
            f"/api/v1/billing/quotes/{quote['id']}", headers=headers(1)
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/billing/quotes/{quote['id']}/accept", headers=headers()
        ).status_code
        == 200
    )
    converted = client.post(
        f"/api/v1/billing/quotes/{quote['id']}/convert", headers=headers(), json={}
    )
    assert converted.status_code == 200, converted.text
    invoice = converted.json()
    assert Decimal(invoice["total"]) == Decimal("240")
    duplicate = client.post(
        f"/api/v1/billing/quotes/{quote['id']}/convert", headers=headers(), json={}
    )
    assert duplicate.status_code == 400
    assert (
        client.post(
            f"/api/v1/billing/invoices/{invoice['id']}/payment",
            headers=headers(1),
            json={"amount_paid": "240"},
        ).status_code
        == 404
    )
    ready_to_issue(db_session, actors[1][0], invoice["id"])
    assert (
        client.post(
            f"/api/v1/billing/invoices/{invoice['id']}/send", headers=headers()
        ).status_code
        == 200
    )
    paid = client.post(
        f"/api/v1/billing/invoices/{invoice['id']}/payment",
        headers=headers(),
        json={"amount_paid": "240"},
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"].lower() == "paid"
    assert (
        client.delete(
            f"/api/v1/billing/invoices/{invoice['id']}", headers=headers()
        ).status_code
        == 400
    )


def test_platform_user_management_is_not_an_agency_permission(client, actors, headers):
    assert client.get("/api/v1/users", headers=headers()).status_code == 403


@pytest.mark.parametrize("document_type", ["quotes", "invoices"])
def test_document_details_and_lines_are_saved_together(
    client, db_session, actors, headers, document_type
):
    for workspace in actors[1]:
        workspace.plan = "business"
    db_session.commit()
    collection = f"/api/v1/billing/{document_type}"
    draft = {
        "title": "Original",
        "tax_rate": "0",
        "items": [
            {"description": "Original line", "quantity": "1", "unit_price": "10"},
            {"description": "Line to remove", "quantity": "1", "unit_price": "20"},
        ],
    }

    def create_document(index=0):
        response = client.post(collection, headers=headers(index), json=draft)
        assert response.status_code == 200, response.text
        return response.json()

    original = create_document()
    foreign = create_document(1)
    url = f"{collection}/{original['id']}"
    existing_id = original["items"][0]["id"]
    fields = {
        "title": "Updated together",
        "expected_updated_at": original["updated_at"],
        "items": [
            {"id": existing_id, "description": "Revised line", "quantity": "1.25", "unit_price": "2.02"},
            {"description": "New line", "quantity": "2", "unit_price": "20"},
        ],
    }
    for invalid_id in (foreign["items"][0]["id"], existing_id):
        invalid = {**fields, "items": [fields["items"][0], {**fields["items"][1], "id": invalid_id}]}
        response = client.patch(url, headers=headers(), json=invalid)
        assert response.status_code == 422, response.text
        unchanged = client.get(url, headers=headers()).json()
        assert unchanged["title"] == original["title"]
        assert unchanged["updated_at"] == original["updated_at"]
        assert unchanged["items"] == original["items"]

    saved = client.patch(url, headers=headers(), json=fields)
    assert saved.status_code == 200, saved.text
    persisted = client.get(url, headers=headers()).json()
    assert persisted["title"] == "Updated together"
    assert persisted["updated_at"] != original["updated_at"]
    items = sorted(persisted["items"], key=lambda item: item["position"])
    assert [item["description"] for item in items] == ["Revised line", "New line"]
    assert items[0]["id"] == existing_id
    assert items[1]["id"] != original["items"][1]["id"]
    assert Decimal(items[0]["line_total"]) == Decimal("2.53")
    assert Decimal(persisted["total"]) == Decimal("42.53")

    stale = client.patch(url, headers=headers(), json=fields)
    assert stale.status_code == 409, stale.text
    assert client.get(url, headers=headers()).json() == persisted

    if document_type == "invoices":
        ready_to_issue(db_session, actors[1][0], original["id"])
        actors[1][0].tva_franchise = True
        db_session.commit()
        send = client.post(f"{url}/send", headers=headers())
        assert send.status_code == 200, send.text
        response = client.patch(url, headers=headers(), json={"items": []})
        assert response.status_code == 409, response.text
    else:
        accept = client.post(f"{url}/accept", headers=headers())
        assert accept.status_code == 200, accept.text
        converted = client.post(f"{url}/convert", headers=headers(), json={})
        assert converted.status_code == 200, converted.text
        assert converted.json()["total"] == persisted["total"]
        response = client.patch(url, headers=headers(), json={"items": []})
        assert response.status_code == 400, response.text
        response = client.delete(f"{url}/items/{existing_id}", headers=headers())
        assert response.status_code == 400, response.text
