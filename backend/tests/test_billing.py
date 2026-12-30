import base64
import hashlib
import json
import time
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader
from redis.exceptions import RedisError
from sqlalchemy import text

from app.core.encryption import decrypt_iban, encrypt_iban
from app.db.models.agency import Client as CRMClient
from app.db.models.billing import BillingClient, Invoice, Quote


def test_client_iban_validation_preserves_existing_details(client, db_session, actors, headers):
    workspace = actors[1][0]
    workspace.plan = "business"
    db_session.commit()
    auth = headers()
    path = "/api/v1/agency/clients"
    invalid = "FR761234567890"
    rejected = client.post(path, headers=auth, json={"name": "Client de test", "iban": invalid})
    assert rejected.status_code == 422 and rejected.json()["detail"]["field"] == "iban"
    assert invalid not in rejected.text
    assert db_session.query(CRMClient).filter_by(workspace_id=workspace.id).count() == 0
    assert db_session.query(BillingClient).filter_by(workspace_id=workspace.id).count() == 0

    created = client.post(path, headers=auth, json={"name": "Client de test", "iban": "fr14 2004 1010 0505\u00a00001 3m02 606"})
    assert created.status_code == 200, created.text
    crm_id = created.json()["id"]
    billing = db_session.query(BillingClient).filter_by(crm_client_id=crm_id, workspace_id=workspace.id).one()
    encrypted = billing.iban_encrypted
    assert decrypt_iban(encrypted) == "FR1420041010050500013M02606"

    customer_path = f"{path}/{crm_id}"
    wrong_check_digits = "FR1520041010050500013M02606"
    rejected = client.put(customer_path, headers=auth, json={"name": "Nom modifié", "iban": wrong_check_digits})
    assert rejected.status_code == 422 and wrong_check_digits not in rejected.text
    assert db_session.get(CRMClient, crm_id).name == "Client de test"
    stored = client.put(customer_path, headers=auth, json={"name": "Nom modifié", "iban": None})
    assert stored.status_code == 200, stored.text
    db_session.refresh(billing)
    assert billing.iban_encrypted == encrypted

    billing_path = f"/api/v1/billing/clients/{billing.id}/iban"
    assert client.put(billing_path, headers=auth, json={"iban": invalid}).status_code == 422
    db_session.refresh(billing)
    assert billing.iban_encrypted == encrypted
    stored = client.put(billing_path, headers=auth, json={"iban": "de89 3704 0044 0532 0130 00"})
    assert stored.status_code == 200, stored.text
    db_session.refresh(billing)
    assert decrypt_iban(billing.iban_encrypted) == "DE89370400440532013000"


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


@pytest.mark.parametrize("source", ["formatted", "linked", "other_workspace", "invalid", "issuer_missing"])
def test_invoice_issuance_uses_the_customer_registration_number(
    client, db_session, actors, headers, source
):
    workspace, other_workspace = actors[1]
    workspace.plan = "business"
    db_session.commit()
    created = client.post(
        "/api/v1/billing/invoices",
        headers=headers(),
        json={"title": "Production", "items": [{"description": "Captation", "quantity": 1, "unit_price": 100}]},
    )
    assert created.status_code == 200
    invoice_id = created.json()["id"]
    customer = ready_to_issue(db_session, workspace, invoice_id)
    if source in {"formatted", "issuer_missing"}:
        workspace.siret = "123 456 789 01234"
        customer.siret = "987\u00a0654 321"
        if source == "issuer_missing":
            workspace.legal_name = None
    else:
        crm = CRMClient(
            name="TEST CRM customer",
            workspace_id=other_workspace.id if source == "other_workspace" else workspace.id,
            siret="987 654 321",
        )
        db_session.add(crm)
        db_session.flush()
        customer.crm_client_id = crm.id
        customer.siret = "invalide" if source == "invalid" else None
    db_session.commit()

    sent = client.post(f"/api/v1/billing/invoices/{invoice_id}/send", headers=headers())
    invoice = db_session.get(Invoice, invoice_id)
    if source in {"other_workspace", "invalid", "issuer_missing"}:
        assert sent.status_code == 422
        detail = sent.json()["detail"]
        if source == "issuer_missing":
            assert detail == "Émission impossible : compléter nom légal de l’émetteur"
        else:
            assert "SIREN ou SIRET du client professionnel" in detail
        assert invoice.issued_snapshot is None
    else:
        assert sent.status_code == 200, sent.text
        assert invoice.issued_snapshot["client"]["siret"] == "987654321"
        assert invoice.issued_snapshot["emitter"]["siret"] == "12345678901234"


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


@pytest.mark.parametrize("invoice_signature", [False, True])
def test_sepa_mandate_preserves_optional_invoice_signature_and_pdf(
    client, db_session, actors, headers, invoice_signature
):
    workspace, other_workspace = actors[1]
    workspace.plan = other_workspace.plan = "business"
    db_session.commit()
    auth = headers()
    created = client.post(
        "/api/v1/billing/invoices", headers=auth,
        json={
            "title": "Production de recette",
            "terms": "Mandat de prélèvement",
            "items": [{"description": "Captation", "quantity": 1, "unit_price": 100}],
        },
    )
    assert created.status_code == 200 and not created.json()["onsite_signature_enabled"]
    invoice_id = created.json()["id"]
    customer = ready_to_issue(db_session, workspace, invoice_id)
    customer.iban_encrypted = encrypt_iban("DE89370400440532013000")
    customer.bic = "deutdeff"
    invoice = db_session.get(Invoice, invoice_id)
    invoice.onsite_signature_enabled = invoice_signature
    workspace.sepa_creditor_identifier = None
    db_session.commit()
    url = f"/api/v1/billing/invoices/{invoice_id}"
    mandate = url + "/sepa-mandate"
    assert client.get(mandate, headers=auth).json()["blocked_reason"] == "invoice_not_issued"
    assert client.post(mandate + "/prepare", headers=auth).status_code == 409
    assert client.post(url + "/send", headers=auth).status_code == 200

    image = Image.new("RGB", (200, 80), "white")
    ImageDraw.Draw(image).line([(10, 52), (41, 12), (57, 55), (92, 24), (175, 42)], fill="black", width=5)
    stream = BytesIO()
    image.save(stream, format="PNG")
    trace = base64.b64encode(stream.getvalue()).decode()

    if invoice_signature:
        assert client.get(mandate, headers=auth).json()["blocked_reason"] == "invoice_not_signed"
        assert client.post(mandate + "/prepare", headers=auth).status_code == 409
        signature = url + "/onsite-signature"
        preview = client.get(signature + "/preview", headers=auth).json()
        signed = client.post(signature, headers=auth, json={
            "signer_name": "Camille de Recette",
            "consent": True,
            "attestation": preview["attestation"],
            "document_version": preview["document_version"],
            "document_sha256": preview["document_sha256"],
            "signature_png": trace,
        })
        assert signed.status_code == 201, signed.text

    assert client.get(mandate, headers=auth).json()["blocked_reason"] == "missing_creditor_identifier"
    config = client.patch(f"/api/v1/workspaces/{workspace.id}", headers=auth, json={
        "sepa_creditor_identifier": "FR12 ZZZ 123456",
    })
    assert config.status_code == 200, config.text
    assert config.json()["sepa_creditor_identifier"] == "FR12ZZZ123456"
    prepared = client.post(mandate + "/prepare", headers=auth)
    assert prepared.status_code == 200, prepared.text
    reference = prepared.json()["reference"]
    assert len(reference) == 35
    assert "bank_details" not in prepared.json()
    assert "bank_details" not in client.get(mandate, headers=auth).json()
    assert client.post(mandate + "/prepare", headers=auth).json()["reference"] == reference
    prefilled = client.post(mandate + "/prepare?prefill_bank_details=true", headers=auth)
    assert prefilled.status_code == 200 and prefilled.headers["cache-control"] == "no-store"
    assert prefilled.json()["bank_details"] == {"iban": "DE89 3704 0044 0532 0130 00", "bic": "DEUTDEFF"}
    for saved_iban, issue in (
        (None, "missing"),
        (encrypt_iban("FR761234567890"), "invalid"),
        ("not-a-readable-iban", "unreadable"),
    ):
        customer.iban_encrypted = saved_iban
        db_session.commit()
        prefilled = client.post(mandate + "/prepare?prefill_bank_details=true", headers=auth)
        assert prefilled.status_code == 200 and prefilled.headers["cache-control"] == "no-store"
        assert prefilled.json()["bank_details"] == {"iban_issue": issue, "bic": "DEUTDEFF"}
    assert "bank_details" not in client.get(mandate, headers=auth).json()
    assert client.post(mandate + "/prepare?prefill_bank_details=true", headers=headers(1)).status_code == 404
    assert client.post(mandate + "/prepare?prefill_bank_details=true", headers=headers(3)).status_code == 403
    assert client.get(mandate + "/pdf", headers=headers(1)).status_code == 404
    assert client.get(mandate + "/pdf", headers=headers(3)).status_code == 403

    download = client.get(mandate + "/pdf", headers=auth)
    assert download.status_code == 200 and download.headers["cache-control"] == "no-store"
    paper = PdfReader(BytesIO(download.content))
    assert len(paper.pages) == 1
    assert {"holder", "iban", "bic", "date_place", "signer"} <= set(paper.get_fields() or {})
    assert not paper.get_fields()["iban"]["/V"]
    assert reference in "".join(page.extract_text() for page in paper.pages)
    assert "a-completer.pdf" in download.headers["content-disposition"]

    bank = {"holder_name": "TEST customer", "iban": "DE89 3704 0044 0532 0130 00", "place": "Paris"}
    assert client.post(mandate + "/preview", headers=auth, json={**bank, "iban": "DE11 3704 0044 0532 0130 00"}).status_code == 422
    review = client.post(mandate + "/preview", headers=auth, json=bank)
    assert review.status_code == 200, review.text
    proof = {
        **bank, "signer_name": "Camille de Recette", "consent": True,
        "signature_png": trace, "document_sha256": review.json()["document_sha256"],
    }
    assert client.post(mandate + "/sign", headers=auth, json={**proof, "place": "Lyon"}).status_code == 409
    signed = client.post(mandate + "/sign", headers=auth, json=proof)
    assert signed.status_code == 201, signed.text
    assert signed.json()["reference"] == reference
    assert "bank_details" not in client.post(mandate + "/prepare?prefill_bank_details=true", headers=auth).json()
    assert client.post(mandate + "/sign", headers=auth, json=proof).status_code == 409
    archive = client.get(mandate + "/pdf", headers=auth)
    assert archive.status_code == 200 and "signe.pdf" in archive.headers["content-disposition"]
    final = PdfReader(BytesIO(archive.content))
    assert len(final.pages) == 1
    content = "\n".join(page.extract_text() for page in final.pages)
    assert "DE89 3704 0044 0532 0130 00" in content
    assert "Camille de Recette" in content and "Prélèvement ponctuel" in content
    assert not final.get_fields()
    raw = db_session.execute(
        text("SELECT signed_pdf FROM invoice_sepa_mandates WHERE invoice_id = :id"), {"id": invoice_id},
    ).scalar_one()
    assert bytes(raw).startswith(b"radar-blob:v1:")
    assert client.get(url, headers=auth).json()["onsite_signature_enabled"] is invoice_signature
    export = client.get(f"/api/v1/privacy/workspace-export?workspace_id={workspace.id}", headers=auth)
    assert export.status_code == 200, export.text[:200]
    with ZipFile(BytesIO(export.content)) as files:
        signed_file = next(name for name in files.namelist() if name.startswith("documents/mandat-sepa-"))
        assert files.read(signed_file) == archive.content


@pytest.mark.parametrize("kind", ["quotes", "invoices"])
def test_onsite_signature_preserves_reviewed_pdf_and_enforces_document_status(
    client, db_session, actors, headers, kind, monkeypatch
):
    workspace, other_workspace = actors[1]
    workspace.plan = other_workspace.plan = "business"
    customer = BillingClient(workspace_id=workspace.id, name="Client de recette", country="France")
    db_session.add(customer)
    db_session.commit()
    collection = f"/api/v1/billing/{kind}"
    draft = {
        "title": "Prestation de recette",
        "client_id": customer.id,
        "items": [{"description": "Captation", "quantity": "1", "unit_price": "100"}],
    }
    ordinary = client.post(collection, headers=headers(), json=draft)
    assert ordinary.status_code == 200 and not ordinary.json()["onsite_signature_enabled"]
    off = client.get(
        f"{collection}/{ordinary.json()['id']}/onsite-signature/preview", headers=headers()
    )
    assert off.status_code == 409

    created = client.post(collection, headers=headers(), json={**draft, "onsite_signature_enabled": True})
    assert created.status_code == 200, created.text
    document = created.json()
    url = f"{collection}/{document['id']}"
    signing = url + "/onsite-signature"
    assert client.get(signing + "/preview", headers=headers(1)).status_code == 404
    assert client.get(signing + "/preview", headers=headers(3)).status_code == 403
    if kind == "invoices":
        assert client.get(signing + "/preview", headers=headers()).status_code == 409
        ready_to_issue(db_session, workspace, document["id"])
        issued = client.post(url + "/send", headers=headers())
        assert issued.status_code == 200, issued.text

    offered = client.get(signing + "/preview", headers=headers())
    assert offered.status_code == 200, offered.text
    review = offered.json()
    original = base64.b64decode(review["pdf_base64"])
    assert hashlib.sha256(original).hexdigest() == review["document_sha256"]
    hand = Image.new("RGB", (200, 80), "white")
    def png(image):
        stream = BytesIO()
        image.save(stream, format="PNG")
        return base64.b64encode(stream.getvalue()).decode()

    payload = {
        "signer_name": "Camille de Recette",
        "attestation": review["attestation"],
        "document_sha256": review["document_sha256"],
        "document_version": review["document_version"],
        "consent": True,
        "signature_png": png(hand),
    }
    assert client.post(signing, headers=headers(), json=payload).status_code == 422
    ImageDraw.Draw(hand).line([(10, 52), (41, 12), (57, 55), (92, 24), (175, 42)], fill="black", width=5)
    payload["signature_png"] = png(hand)
    assert client.post(signing, headers=headers(3), json=payload).status_code == 403
    assert client.post(signing, headers=headers(), json={**payload, "consent": False}).status_code == 422
    if kind == "quotes":
        edited = client.patch(url, headers=headers(), json={"title": "Prestation révisée"})
        assert edited.status_code == 200, edited.text
        assert client.post(signing, headers=headers(), json=payload).status_code == 409
        review = client.get(signing + "/preview", headers=headers()).json()
        payload["document_sha256"] = review["document_sha256"]
        payload["document_version"] = review["document_version"]
        original = base64.b64decode(review["pdf_base64"])

        alternate = client.post(collection, headers=headers(), json={**draft, "onsite_signature_enabled": True})
        alternate_url = f"{collection}/{alternate.json()['id']}"
        assert client.post(alternate_url + "/accept", headers=headers()).status_code == 200
        assert client.get(alternate_url + "/onsite-signature/preview", headers=headers()).status_code == 200

    signed = client.post(signing, headers=headers(), json=payload)
    assert signed.status_code == 201, signed.text
    assert client.post(signing, headers=headers(), json=payload).status_code == 409
    assert client.get(signing + "/pdf", headers=headers(1)).status_code == 404
    final = client.get(signing + "/pdf", headers=headers())
    assert final.status_code == 200 and final.headers["cache-control"] == "no-store"
    copy = PdfReader(BytesIO(final.content))
    assert copy.attachments["original-presente.pdf"] == [original]
    assert "Camille de Recette" in copy.pages[-1].extract_text()
    assert payload["document_sha256"] in copy.pages[-1].extract_text()

    standard_pdf = client.get(url + "/pdf", headers=headers())
    assert standard_pdf.status_code == 200
    assert standard_pdf.content == final.content
    assert standard_pdf.headers["cache-control"] == "no-store"
    assert standard_pdf.headers["content-disposition"].endswith("-signe.pdf")

    state = client.get(url, headers=headers()).json()
    assert state["onsite_signed_at"]
    if kind == "quotes":
        assert state["status"] == "ACCEPTED"
        assert client.patch(url, headers=headers(), json={"title": "Autre version"}).status_code == 409
        assert client.delete(url, headers=headers()).status_code == 409
        converted = client.post(url + "/convert", headers=headers(), json={})
        assert converted.status_code == 200 and converted.json()["onsite_signature_enabled"]
        assert converted.json()["onsite_signed_at"] is None
    else:
        assert state["status"] == "SENT"
        assert Decimal(state["amount_paid"]) == 0
        paid = client.post(url + "/payment", headers=headers(), json={"amount_paid": "40"})
        assert paid.status_code == 200, paid.text
        assert paid.json()["status"] == "PARTIAL"
    assert client.get(url + "/pdf", headers=headers()).content == final.content

    def unavailable_cache(key, *, strict=False):
        raise RedisError("synthetic outage")

    monkeypatch.setattr("app.api.billing.cache_get", unavailable_cache)
    assert client.post(url + "/pdf/drive", headers=headers()).status_code == 503
    monkeypatch.setattr("app.api.billing.cache_get", lambda key, *, strict=False: None)
    monkeypatch.setattr("app.services.google_workspace.cache_get", lambda key, *, strict=False: None)
    offline = client.post(url + "/pdf/drive", headers=headers())
    assert offline.status_code == 409
    assert "Connectez Google Drive" in offline.json()["detail"]

    tokens = {
        "access_token": "fixture-drive-only-token",
        "expires_at": time.time() + 3600,
        "email": "drive@example.invalid",
    }

    def drive_tokens(key, *, strict=False):
        assert key == f"google_workspace_tokens:{actors[0][0].id}"
        return tokens

    monkeypatch.setattr("app.services.google_workspace.cache_get", drive_tokens)
    monkeypatch.setattr("app.api.billing.cache_get", drive_tokens)
    document_row = db_session.get(Quote if kind == "quotes" else Invoice, document["id"])
    document_row.drive_pdf_id = "billing-previous-unsigned"
    db_session.commit()
    upload_methods = []
    sent_pdfs = []
    upload_fails = False

    def fake_drive(request):
        path = request.url.path
        if request.method == "GET" and path == "/drive/v3/files":
            return httpx.Response(200, json={"files": [{"id": "billing-drive-folder"}]})
        if request.method == "GET" and path == "/drive/v3/files/billing-previous-unsigned":
            return httpx.Response(200, json={"id": "billing-previous-unsigned"})
        if request.method == "GET" and path == "/drive/v3/files/billing-drive-pdf":
            return httpx.Response(200, json={"id": "billing-drive-pdf",
                                            "appProperties": {"radarOnsiteSignature": "true"}})
        if request.method in {"POST", "PATCH"} and path.startswith("/upload/drive/v3/files"):
            assert request.headers["authorization"] == "Bearer fixture-drive-only-token"
            assert request.url.params["uploadType"] == "resumable"
            metadata = json.loads(request.content)
            assert metadata["name"].endswith("-signe.pdf")
            if request.method == "POST":
                assert metadata["parents"] == ["billing-drive-folder"]
                assert metadata["appProperties"] == {"radarOnsiteSignature": "true"}
            else:
                assert path.endswith("/billing-drive-pdf")
                assert "parents" not in metadata
            upload_methods.append(request.method)
            return httpx.Response(200, headers={
                "Location": "https://www.googleapis.com/upload/drive/v3/files?upload_id=test"
            })
        if request.method == "PUT" and request.url.params.get("upload_id") == "test":
            sent_pdfs.append(request.content)
            if upload_fails:
                return httpx.Response(503)
            return httpx.Response(200, json={
                "id": "billing-drive-pdf",
                "webViewLink": "https://drive.google.com/file/d/billing-drive-pdf/view",
            })
        raise AssertionError(f"Unexpected provider action: {request.method} {path}")

    async_client = httpx.AsyncClient
    monkeypatch.setattr("app.services.google_workspace.httpx.AsyncClient", lambda **kwargs:
                        async_client(transport=httpx.MockTransport(fake_drive), **kwargs))

    uploaded = client.post(url + "/pdf/drive", headers=headers())
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["drive_file_id"] == "billing-drive-pdf"
    upload_fails = True
    replacement = client.post(url + "/pdf/drive", headers=headers())
    assert replacement.status_code == 502
    assert client.get(url, headers=headers()).json()["drive_pdf_id"] == "billing-drive-pdf"
    upload_fails = False
    replacement = client.post(url + "/pdf/drive", headers=headers())
    assert replacement.status_code == 200, replacement.text
    assert upload_methods == ["POST", "PATCH", "PATCH"]
    assert sent_pdfs == [final.content, final.content, final.content]

    archive = client.get(f"/api/v1/privacy/workspace-export?workspace_id={workspace.id}", headers=headers())
    assert archive.status_code == 200, archive.text if archive.status_code != 200 else None
    with ZipFile(BytesIO(archive.content)) as bundle:
        evidence = json.loads(bundle.read("data/billing_signatures.json"))
        assert len(evidence) == 1
        assert bundle.read(evidence[0]["signed_pdf_path"]) == final.content
    stored = db_session.execute(text("SELECT signed_pdf FROM billing_signatures")).scalar_one()
    assert bytes(stored).startswith(b"radar-blob:v1:")
