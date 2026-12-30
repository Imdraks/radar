from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.db.models.privacy import PrivacyRequest


def test_rights_are_authenticated_not_subscription_gated_and_do_not_delete(
    client, actors, headers, db_session
):
    assert (
        client.post("/api/v1/privacy/requests", json={"kind": "erasure"}).status_code
        == 401
    )
    result = client.post(
        "/api/v1/privacy/requests", headers=headers(3), json={"kind": "erasure"}
    )
    assert result.status_code == 201, result.text
    assert result.json()["status"] == "received"
    db_session.refresh(actors[0][3])
    assert actors[0][3].is_active is True
    assert (
        client.get("/api/v1/privacy/requests", headers=headers(3)).headers[
            "cache-control"
        ]
        == "no-store"
    )
    assert client.get("/api/v1/privacy/requests", headers=headers()).json() == []
    assert (
        client.post(
            "/api/v1/privacy/requests",
            headers=headers(),
            json={"kind": "access", "status": "answered", "user_id": actors[0][1].id},
        ).status_code
        == 422
    )


def test_rights_history_can_reach_older_own_requests(client, headers, actors, db_session):
    user, other = actors[0][:2]
    timestamp = datetime(2026, 11, 17)
    rows = [
        PrivacyRequest(
            user_id=user.id, kind="access", scope="personal", details=str(index),
            status="answered", created_at=timestamp, response_due_at=timestamp,
        )
        for index in range(101)
    ]
    db_session.add_all(rows)
    db_session.add(
        PrivacyRequest(
            user_id=other.id, kind="access", scope="personal", details="Another account",
            created_at=timestamp, response_due_at=timestamp,
        )
    )
    db_session.commit()

    path = "/api/v1/privacy/requests"
    first = client.get(path, headers=headers())
    assert first.status_code == 200
    assert first.headers["X-Radar-Has-More"] == "true"
    assert [item["id"] for item in first.json()] == [row.id for row in rows[1:]][::-1]

    last = client.get(path, params={"offset": 100}, headers=headers())
    assert last.headers["X-Radar-Has-More"] == "false"
    assert last.headers["Cache-Control"] == "no-store"
    assert [item["id"] for item in last.json()] == [rows[0].id]


def test_authenticated_retry_recovers_only_the_same_request(
    client, headers, actors, db_session
):
    path = "/api/v1/privacy/requests"
    payload = {"kind": "access", "details": "Demande de recette à reprendre"}
    email = "requester@example.com"
    actors[0][0].email = email
    db_session.commit()
    key = str(uuid4())
    owner_headers = {**headers(), "Idempotency-Key": key}
    first = client.post(path, headers=owner_headers, json=payload)
    assert first.status_code == 201

    retry = client.post(path, headers=owner_headers, json=payload)
    assert retry.status_code == 201
    assert retry.json() == first.json()
    assert retry.headers["Cache-Control"] == "no-store"
    case = db_session.get(PrivacyRequest, first.json()["id"])
    assert len(case.audit_log) == 1
    assert db_session.query(PrivacyRequest).count() == 1

    conflicting_cases = [
        (path, owner_headers, {**payload, "details": "Demande différente"}),
        (path, {**headers(1), "Idempotency-Key": key}, payload),
        (
            f"{path}?workspace_id={actors[1][0].id}",
            owner_headers, {**payload, "scope": "workspace"},
        ),
        (
            "/api/v1/privacy/public-requests", {"Idempotency-Key": key},
            {**payload, "email": email},
        ),
    ]
    for conflicting_path, request_headers, body in conflicting_cases:
        rejected = client.post(conflicting_path, headers=request_headers, json=body)
        assert rejected.status_code == 409
        assert set(rejected.json()) == {"detail"}
    assert db_session.query(PrivacyRequest).count() == 1


def test_personal_request_does_not_keep_workspace_context(client, headers, actors):
    response = client.post(
        "/api/v1/privacy/requests",
        headers=headers(3),
        params={"workspace_id": actors[1][0].id},
        json={"kind": "rectification", "scope": "personal"},
    )
    assert response.status_code == 201
    assert response.json()["workspace_id"] is None


def test_operator_queue_paginates_and_keeps_terminal_records_searchable(
    client, headers, actors, db_session
):
    timestamp = datetime(2026, 10, 17)
    pending = [
        PrivacyRequest(
            user_id=actors[0][0].id, kind="access", scope="personal", details=str(index),
            status="received" if index % 2 else "in_progress", response_due_at=timestamp,
        )
        for index in range(201)
    ]
    closed = PrivacyRequest(
        kind="access", scope="personal", details="Closed", status="answered",
        response_due_at=timestamp,
    )
    db_session.add_all([*pending, closed])
    db_session.commit()
    path = "/api/v1/privacy/admin/requests"

    first = client.get(path, headers=headers(2))
    assert first.status_code == 200
    assert first.headers["X-Radar-Has-More"] == "true"
    assert [item["id"] for item in first.json()] == [row.id for row in pending[:200]]

    remainder = client.get(path, params={"offset": 200}, headers=headers(2))
    assert remainder.headers["X-Radar-Has-More"] == "false"
    assert [item["id"] for item in remainder.json()] == [pending[-1].id]

    archive = client.get(path, params={"status": "answered", "limit": 1}, headers=headers(2))
    assert [item["id"] for item in archive.json()] == [closed.id]
    assert archive.headers["X-Radar-Has-More"] == "false"
    assert client.get(path, params={"offset": 200}, headers=headers()).status_code == 403


def test_visitor_rights_request_joins_operator_queue_without_account(client, headers, db_session):
    address = "visitor@example.com"
    payload = {
        "email": address, "kind": "objection", "details": "Demande fictive",
        "privacy_notice_version": "2026-12-29",
    }
    intake_path = "/api/v1/privacy/public-requests"
    operator_path = "/api/v1/privacy/admin/requests"
    assert client.post(intake_path, json={**payload, "user_id": 1}).status_code == 422
    assert client.post(intake_path, json={**payload, "kind": "cancellation"}).status_code == 422
    assert client.post(intake_path, json={**payload, "email": "invalid"}).status_code == 422

    receipt = client.post(intake_path, json=payload)
    assert receipt.status_code == 201
    assert receipt.headers["Cache-Control"] == "no-store"
    assert set(receipt.json()) == {"id"}
    case_number = receipt.json()["id"]
    row = db_session.get(PrivacyRequest, case_number)
    assert row.user_id is None and row.workspace_id is None and row.scope == "personal"
    assert row.requester_email == address
    assert row.audit_log[0]["privacy_notice_version"] == payload["privacy_notice_version"]
    assert row.response is None and row.status == "received"

    assert client.get(intake_path).status_code == 405
    assert client.get("/api/v1/privacy/requests", headers=headers()).json() == []
    assert address not in client.get("/api/v1/privacy/account-export", headers=headers()).text
    assert client.get(operator_path, params={"case_number": case_number}, headers=headers()).status_code == 403
    pending = client.get(operator_path, headers=headers(2)).json()
    assert [(item["id"], item["requester_email"]) for item in pending] == [(case_number, address)]

    closed = client.post(
        f"{operator_path}/{case_number}/respond",
        json={"status": "answered", "response": "Réponse fictive tracée", "reference": "TEST-EXT"},
        headers=headers(2),
    )
    assert closed.status_code == 200 and address not in closed.text
    assert client.get(operator_path, headers=headers(2)).json() == []
    archive = client.get(operator_path, params={"case_number": case_number}, headers=headers(2))
    assert archive.json()[0]["id"] == case_number and archive.json()[0]["status"] == "answered"


def test_visitor_receipt_requires_a_committed_request(client, db_session, monkeypatch):
    def failed_commit(_session):
        raise SQLAlchemyError("Synthetic persistence failure")

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", failed_commit)
        response = client.post(
            "/api/v1/privacy/public-requests",
            json={"email": "visitor@example.com", "kind": "access"},
        )
    assert response.status_code == 503
    assert "visitor@example.com" not in response.text
    assert set(response.json()) == {"detail"}
    assert db_session.query(PrivacyRequest).count() == 0


def test_visitor_retry_recovers_original_receipt(client, db_session):
    path = "/api/v1/privacy/public-requests"
    payload = {
        "email": "visitor@example.com", "kind": "access", "details": "Demande fictive",
        "privacy_notice_version": "2026-12-29",
    }
    key = {"Idempotency-Key": str(uuid4())}
    first = client.post(path, headers=key, json=payload)
    assert first.status_code == 201
    case = db_session.get(PrivacyRequest, first.json()["id"])
    first_deadline = case.response_due_at

    retry = client.post(path, headers=key, json=payload)
    assert retry.status_code == 201 and retry.json() == first.json()
    assert retry.headers["Cache-Control"] == "no-store"
    assert db_session.query(PrivacyRequest).count() == 1
    db_session.refresh(case)
    assert case.response_due_at == first_deadline and len(case.audit_log) == 1

    for changed in (
        {"email": "other@example.com"}, {"kind": "objection"}, {"details": "Autre demande"},
        {"privacy_notice_version": "2027-01-01"},
    ):
        conflict = client.post(path, headers=key, json={**payload, **changed})
        assert conflict.status_code == 409 and set(conflict.json()) == {"detail"}
    assert db_session.query(PrivacyRequest).count() == 1

    distinct = client.post(path, headers={"Idempotency-Key": str(uuid4())}, json=payload)
    assert distinct.status_code == 201 and distinct.json()["id"] != case.id
    assert db_session.query(PrivacyRequest).count() == 2


def test_concurrent_public_retries_create_one_case(engine):
    from app.api.privacy import PublicRightsInput, submit_public_request

    key = uuid4()
    simultaneous = Barrier(2, timeout=15)
    data = PublicRightsInput(email="parallel@example.com", kind="access")

    def submit():
        with Session(engine) as db:
            simultaneous.wait()
            return submit_public_request(data, db, submission_key=key)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(submit)
            retry = pool.submit(submit)
            assert first.result() == retry.result()
        with Session(engine) as db:
            assert db.query(PrivacyRequest).filter_by(submission_key=key).count() == 1
    finally:
        with Session(engine) as db:
            db.query(PrivacyRequest).filter_by(submission_key=key).delete()
            db.commit()


def test_workspace_rights_require_membership_and_administration(
    client, actors, headers
):
    other = actors[1][1].id
    own = actors[1][0].id
    for kind in ["access", "switching", "cancellation"]:
        assert (
            client.post(
                f"/api/v1/privacy/requests?workspace_id={other}",
                headers=headers(),
                json={"kind": kind, "scope": "workspace"},
            ).status_code
            == 403
        )
    assert (
        client.post(
            f"/api/v1/privacy/requests?workspace_id={own}",
            headers=headers(3),
            json={"kind": "switching", "scope": "workspace"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/privacy/requests?workspace_id={own}",
            headers=headers(),
            json={"kind": "switching", "scope": "workspace"},
        ).status_code
        == 201
    )


def test_response_uses_calendar_month_and_leap_year(
    client, headers, actors, monkeypatch
):
    import app.api.privacy as module

    class FrozenDate(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(2028, 1, 31, 12, 0, 0)

    monkeypatch.setattr(module, "datetime", FrozenDate)
    result = client.post(
        "/api/v1/privacy/requests", headers=headers(), json={"kind": "access"}
    )
    assert result.status_code == 201, result.text
    assert result.json()["response_due_at"] == "2028-02-29T12:00:00"
    assert result.json()["created_at"] == "2028-01-31T12:00:00"


def test_only_platform_operator_can_answer_and_response_is_traceable(
    client, headers, actors, db_session
):
    result = client.post(
        "/api/v1/privacy/requests",
        headers=headers(),
        json={"kind": "rectification", "details": "TEST — corriger mon nom"},
    )
    request_id = result.json()["id"]
    assert (
        client.get("/api/v1/privacy/admin/requests", headers=headers()).status_code
        == 403
    )
    payload = {
        "status": "answered",
        "response": "TEST — réponse de recette disponible dans le compte",
        "reference": "TEST-case-123",
    }
    assert (
        client.post(
            f"/api/v1/privacy/admin/requests/{request_id}/respond",
            headers=headers(),
            json=payload,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/privacy/admin/requests/{request_id}/respond",
            headers=headers(2),
            json=payload,
        ).status_code
        == 200
    )
    row = db_session.get(PrivacyRequest, request_id)
    db_session.refresh(row)
    assert row.audit_log[-1]["by"] == actors[0][2].id
    assert row.audit_log[-1]["reference"] == "TEST-case-123"
    assert (
        client.get("/api/v1/privacy/requests", headers=headers()).json()[0]["response"]
        == payload["response"]
    )
    assert client.get("/api/v1/privacy/requests", headers=headers(1)).json() == []
    assert (
        client.post(
            f"/api/v1/privacy/admin/requests/{request_id}/respond",
            headers=headers(2),
            json=payload,
        ).status_code
        == 409
    )
    assert client.get("/api/v1/privacy/admin/requests", headers=headers(2)).json() == []


def test_partial_account_export_excludes_credentials_and_other_people(
    client, headers, actors, db_session
):
    actors[0][0].two_factor_secret = "TEST-private-2fa"
    actors[0][0].hashed_password = "TEST-private-hash"
    db_session.commit()
    client.post(
        "/api/v1/privacy/requests",
        headers=headers(),
        json={"kind": "access", "details": "my-private-case"},
    )
    client.post(
        "/api/v1/privacy/requests",
        headers=headers(1),
        json={"kind": "access", "details": "foreign-private-case"},
    )
    response = client.get("/api/v1/privacy/account-export", headers=headers())
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["scope"] == "account_identity_and_own_requests"
    for secret in [
        "TEST-private-2fa",
        "TEST-private-hash",
        "foreign-private-case",
        actors[0][1].email,
        "hashed_password",
        "two_factor_secret",
        "access_token",
    ]:
        assert secret not in response.text
    assert "my-private-case" in response.text
    assert response.json()["coverage_note"]


def test_contact_information_version_and_minimization(client, db_session, caplog):
    from app.db.models.contact_inquiry import ContactInquiry

    body = {
        "name": "TEST contact",
        "email": "test-contact@example.com",
        "message": "Demande de démonstration professionnelle",
    }
    assert client.post("/api/v1/contact", json=body).status_code == 422
    body["privacy_notice_version"] = "2026-11-13"
    assert (
        client.post("/api/v1/contact", json={**body, "phone": "x" * 41}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/contact", json={**body, "name": "TEST\r\nInjected"}
        ).status_code
        == 422
    )
    result = client.post("/api/v1/contact", json=body)
    assert result.status_code == 200, result.text
    row = db_session.query(ContactInquiry).one()
    assert row.privacy_notice_version == "2026-11-13" and row.message == body["message"]
    assert row.status == "new" and row.acknowledgement_status == "not_requested"
    assert row.email not in caplog.text
