"""Rights remain available independently of the workspace subscription."""

from datetime import datetime, timezone
import logging
from typing import Literal, Optional
from dateutil.relativedelta import relativedelta
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, UUID4
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.api.deps import (
    get_db,
    get_current_user,
    get_current_platform_admin,
    resolve_workspace_id,
)
from app.api.subscription import is_workspace_admin
from app.db.models.privacy import PrivacyRequest
from app.db.models.workspace import Workspace

logger = logging.getLogger(__name__)

class PrivateJSONResponse(JSONResponse):
    def __init__(
        self,
        content,
        status_code: int = 200,
        headers=None,
        media_type=None,
        background=None,
    ):
        private_headers = {
            **(headers or {}),
            "Cache-Control": "no-store",
            "Vary": "Authorization",
        }
        super().__init__(
            content,
            status_code=status_code,
            headers=private_headers,
            media_type=media_type,
            background=background,
        )


router = APIRouter(
    prefix="/privacy", tags=["Privacy"], default_response_class=PrivateJSONResponse
)


PersonalRight = Literal["access", "rectification", "erasure", "portability", "objection", "restriction"]


class RightsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: PersonalRight | Literal["cancellation", "switching"]
    scope: Literal["personal", "workspace"] = "personal"
    details: str = Field(default="", max_length=3000)


class ResponseInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal["in_progress", "answered", "refused"]
    response: str = Field(min_length=10, max_length=5000)
    reference: str = Field(min_length=3, max_length=150)


class PublicRightsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: EmailStr = Field(max_length=254)
    kind: PersonalRight
    details: str = Field(default="", max_length=3000)
    privacy_notice_version: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def serialize(row):
    return {
        k: getattr(row, k)
        for k in (
            "id",
            "workspace_id",
            "kind",
            "scope",
            "status",
            "details",
            "created_at",
            "response_due_at",
            "updated_at",
            "response",
        )
    }


def request_page(query, response: Response, offset: int, limit: int):
    rows = query.offset(offset).limit(limit + 1).all()
    response.headers["X-Radar-Has-More"] = "true" if len(rows) > limit else "false"
    return rows[:limit]


def record_request(
    db: Session,
    submission_key: Optional[UUID4],
    *,
    kind: str,
    scope: str,
    details: str,
    user_id: Optional[int] = None,
    workspace_id: Optional[int] = None,
    requester_email: Optional[str] = None,
    notice_version: Optional[str] = None,
):
    submitted = {
        "kind": kind,
        "scope": scope,
        "details": details,
        "user_id": user_id,
        "workspace_id": workspace_id,
        "requester_email": requester_email,
    }
    now = datetime.utcnow()
    received = {"event": "received", "at": now.isoformat(), "by": user_id}
    if notice_version is not None:
        received["privacy_notice_version"] = notice_version
    # A replay can return only the request recorded for this requester, scope and payload.
    create = (
        insert(PrivacyRequest)
        .values(
            **submitted,
            submission_key=submission_key,
            response_due_at=now + relativedelta(months=1),
            created_at=now,
            updated_at=now,
            audit_log=[received],
        )
        .on_conflict_do_nothing(constraint="uq_privacy_requests_submission_key")
        .returning(PrivacyRequest)
    )
    try:
        row = db.execute(create).scalar_one_or_none()
        if row is None:
            row = db.query(PrivacyRequest).filter_by(
                submission_key=submission_key, **submitted
            ).one_or_none()
            if row is None or (row.audit_log or [{}])[0].get("privacy_notice_version") != notice_version:
                raise HTTPException(409, "Cette référence d’envoi correspond à d’autres informations.")
        data = serialize(row)
        db.commit()
        return data
    except SQLAlchemyError:
        db.rollback()
        logger.warning("Privacy request could not be stored")
        raise HTTPException(503, "Le service de demandes de droits est temporairement indisponible.") from None


@router.post("/public-requests", status_code=201)
def submit_public_request(
    data: PublicRightsInput,
    db: Session = Depends(get_db),
    submission_key: Optional[UUID4] = Header(None, alias="Idempotency-Key"),
):
    row = record_request(
        db,
        submission_key,
        kind=data.kind,
        scope="personal",
        details=data.details,
        requester_email=data.email,
        notice_version=data.privacy_notice_version,
    )
    return {"id": row["id"]}


@router.post("/requests", status_code=201)
def submit_request(
    data: RightsInput,
    workspace_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    submission_key: Optional[UUID4] = Header(None, alias="Idempotency-Key"),
):
    workspace = None
    workspace_request = data.scope == "workspace" or data.kind in {"switching", "cancellation"}
    if workspace_request:
        if workspace_id is not None:
            selected = resolve_workspace_id(db, user, workspace_id)
            workspace = db.query(Workspace).filter_by(id=selected).one()
        if not workspace or not is_workspace_admin(db, user, workspace):
            raise HTTPException(
                403,
                "L’administrateur de cet espace doit demander sa résiliation ou sa réversibilité",
            )
    return record_request(
        db,
        submission_key,
        user_id=user.id,
        workspace_id=workspace.id if workspace else None,
        kind=data.kind,
        scope="workspace" if workspace_request else "personal",
        details=data.details,
    )


@router.get("/requests")
def my_requests(
    response: Response,
    offset: int = Query(0, ge=0, le=2_147_483_647),
    limit: int = Query(100, ge=1, le=100),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    query = (
        db.query(PrivacyRequest)
        .filter_by(user_id=user.id)
        .order_by(PrivacyRequest.created_at.desc(), PrivacyRequest.id.desc())
    )
    return [serialize(row) for row in request_page(query, response, offset, limit)]


@router.get("/account-export")
def account_export(db: Session = Depends(get_db), user=Depends(get_current_user)):
    # Explicit allowlist: no token, password hash, 2FA seed, invite or other member data.
    data = {
        "format": "radar-account-v1",
        "generated_at": datetime.utcnow().isoformat(),
        "scope": "account_identity_and_own_requests",
        "account": {
            k: getattr(user, k) for k in ("id", "email", "full_name", "created_at", "profile_avatar_url")
        },
        "requests": [
            serialize(row)
            for row in db.query(PrivacyRequest)
            .filter_by(user_id=user.id)
            .order_by(PrivacyRequest.id)
            .all()
        ],
        "coverage_note": "Cet export partiel ne remplace pas une réponse complète à une demande d’accès ni un export complet de workspace. Les données de projet et des tiers nécessitent une vérification de périmètre.",
    }
    from fastapi.encoders import jsonable_encoder

    return JSONResponse(
        jsonable_encoder(data),
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="radar-account.json"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/admin/requests")
def admin_requests(
    response: Response,
    status: Optional[Literal["received", "in_progress", "answered", "refused"]] = None,
    case_number: Optional[int] = Query(None, ge=1, le=2_147_483_647),
    offset: int = Query(0, ge=0, le=2_147_483_647),
    limit: int = Query(200, ge=1, le=200),
    db: Session = Depends(get_db),
    admin=Depends(get_current_platform_admin),
):
    query = db.query(PrivacyRequest)
    if case_number is not None:
        query = query.filter_by(id=case_number)
    if status:
        query = query.filter_by(status=status)
    elif case_number is None:
        query = query.filter(PrivacyRequest.status.in_(["received", "in_progress"]))
    query = query.order_by(PrivacyRequest.response_due_at, PrivacyRequest.id)
    return [
        {
            **serialize(row), "user_id": row.user_id,
            "requester_email": row.requester_email, "audit_log": row.audit_log,
        }
        for row in request_page(query, response, offset, limit)
    ]


@router.post("/admin/requests/{request_id}/respond")
def respond(
    request_id: int,
    data: ResponseInput,
    db: Session = Depends(get_db),
    admin=Depends(get_current_platform_admin),
):
    row = db.query(PrivacyRequest).filter_by(id=request_id).with_for_update().first()
    if not row:
        raise HTTPException(404, "Demande introuvable")
    if row.status in {"answered", "refused"}:
        raise HTTPException(409, "Une réponse finale est déjà enregistrée")
    now = datetime.utcnow()
    row.status = data.status
    row.response = data.response
    row.updated_at = now
    row.audit_log = [
        *(row.audit_log or []),
        {
            "event": data.status,
            "by": admin.id,
            "at": now.isoformat(),
            "reference": data.reference,
        },
    ]
    db.commit()
    db.refresh(row)
    return serialize(row)


@router.get("/workspace-export")
def workspace_export(workspace_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.api.legal_contracts import require_workspace_admin
    from app.services.workspace_export import archive
    from fastapi.responses import Response
    workspace = require_workspace_admin(db, user, workspace_id)
    data, manifest = archive(db, workspace.id)
    return Response(data, media_type="application/zip", headers={
        "Cache-Control": "no-store", "Vary": "Authorization",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'attachment; filename="radar-workspace-{workspace.id}.zip"',
        "X-Export-Format": manifest['format'],
    })


@router.get("/retention-inventory")
def retention_inventory(workspace_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.api.legal_contracts import require_workspace_admin
    from app.services.workspace_export import ownership_scopes
    from app.db.base import Base
    from sqlalchemy import select, literal, func, union_all
    workspace = require_workspace_admin(db, user, workspace_id)
    scopes = ownership_scopes(workspace.id)
    categories = {
        "projects": ("Projets", "created_at"),
        "billing_clients": ("Contacts de facturation", "created_at"),
        "invoices": ("Factures", "created_at"),
        "quotes": ("Devis", "created_at"),
        "billing_signatures": ("Signatures sur place", "signed_at"),
        "invoice_sepa_mandates": ("Mandats SEPA", "created_at"),
        "discovery_artists": ("Artistes", "created_at"),
        "artist_snapshots": ("Observations artistiques", "snapshot_date"),
        "workspace_members": ("Membres", "created_at"),
        "legal_acceptances": ("Preuves contractuelles", "accepted_at"),
        "clients": ("Clients du CRM", "created_at"),
        "deals": ("Dossiers CRM", "created_at"),
        "lead_items": ("Leads", "created_at"),
        "opportunities": ("Opportunités enregistrées", "created_at"),
        "calendar_events": ("Événements agenda", "created_at"),
        "artist_events": ("Événements artistes", "created_at"),
        "agency_tasks": ("Tâches", "created_at"),
        "deliverables": ("Livrables", "created_at"),
        "assets": ("Ressources de projet", "created_at"),
        "documents": ("Documents collectés", "fetched_at"),
        "contacts": ("Contacts collectés", "first_seen_at"),
        "discovery_snapshots": ("Observations Discovery", "fetched_at"),
        "workspace_invites": ("Invitations", "created_at"),
    }
    queries = []
    for name, (_, date_name) in categories.items():
        table = Base.metadata.tables[name]
        date_col = table.c[date_name]
        oldest = func.min(date_col)
        if date_col.type.timezone:
            oldest = func.timezone("UTC", oldest)
        queries.append(
            select(literal(name), func.count(), oldest).select_from(table).where(scopes[name])
        )
    rows = db.execute(union_all(*queries)).all()
    datasets = {}
    for name, count, oldest in rows:
        # Older PostgreSQL schemas can return an offset for the union.
        if oldest is not None and oldest.tzinfo is not None:
            oldest = oldest.astimezone(timezone.utc).replace(tzinfo=None)
        datasets[name] = {
            "dataset": name,
            "label": categories[name][0],
            "count": count,
            "oldest_record_at": oldest,
        }
    return {
        "workspace_id": workspace.id,
        "automatic_erasure_enabled": False,
        "policy_status": "Les durées et exceptions doivent être définies dans la version contractuelle publiée ; aucune durée n’est inventée ici.",
        "datasets": [datasets[name] for name in categories],
        "notice": "Un enregistrement ancien n’est pas automatiquement effaçable. Examiner finalité, fin de contrat, obligations légales, litiges et sauvegardes avant toute action.",
    }
