"""Prepare and sign per-invoice SEPA mandates without initiating payment."""

import base64
import hashlib
import re
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.api.billing_signatures import NO_STORE, decode_signature
from app.api.deps import can_write_workspace, get_current_user, get_current_workspace, get_db
from app.core.encryption import decrypt_iban, format_iban
from app.core.iban import normalize_iban, valid_iban
from app.db.models.billing import BillingClient, BillingSignature, Invoice, InvoiceSepaMandate
from app.db.models.user import User
from app.db.models.workspace import Workspace
from app.services.invoice_lifecycle import PAYABLE, audit, compact_registration_number, locked_invoice
from app.services.sepa_mandates import mandate_authorization, render_mandate, uses_sepa_mandate

def require_mandate_access(
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_current_workspace),
    user: User = Depends(get_current_user),
):
    if not can_write_workspace(db, user, workspace):
        raise HTTPException(403, "Le mandat est réservé aux membres autorisés à gérer les documents.")


router = APIRouter(
    prefix="/invoices/{invoice_id}/sepa-mandate",
    dependencies=[Depends(require_mandate_access)],
)
BIC_PATTERN = re.compile(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?")


class MandateDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    holder_name: str = Field(min_length=2, max_length=160)
    holder_address: str = Field(default="", max_length=240)
    iban: str = Field(min_length=15, max_length=60)
    bic: str = Field(default="", max_length=20)
    place: str = Field(min_length=2, max_length=120)

    @field_validator("iban")
    @classmethod
    def validate_iban(cls, value: str) -> str:
        iban = normalize_iban(value)
        if not valid_iban(iban):
            raise ValueError("IBAN invalide.")
        return iban

    @field_validator("bic")
    @classmethod
    def normalize_bic(cls, value: str) -> str:
        bic = re.sub(r"\s+", "", value).upper()
        if bic and not BIC_PATTERN.fullmatch(bic):
            raise ValueError("BIC invalide.")
        return bic


class MandateSignature(MandateDetails):
    signer_name: str = Field(min_length=2, max_length=160)
    consent: Literal[True]
    document_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    signature_png: str = Field(min_length=32, max_length=150000)


def invoice_for_mandate(db: Session, workspace_id: int, invoice_id: int, *, lock=False) -> Invoice:
    if lock:
        invoice = locked_invoice(db, invoice_id, workspace_id)
    else:
        invoice = db.query(Invoice).filter_by(id=invoice_id, workspace_id=workspace_id).first()
    if not invoice:
        raise HTTPException(404, "Facture non trouvée.")
    if not uses_sepa_mandate(invoice.terms):
        raise HTTPException(409, "Cette facture ne prévoit pas de mandat SEPA.")
    return invoice


def find_mandate(db: Session, invoice: Invoice) -> InvoiceSepaMandate | None:
    return db.query(InvoiceSepaMandate).filter_by(
        workspace_id=invoice.workspace_id, invoice_id=invoice.id,
    ).first()


def creditor_identifier(invoice: Invoice, workspace: Workspace) -> str | None:
    issuer = (invoice.issued_snapshot or {}).get("emitter") or {}
    if (
        issuer.get("legal_name") == workspace.legal_name
        and compact_registration_number(issuer.get("siret")) == compact_registration_number(workspace.siret)
    ):
        return workspace.sepa_creditor_identifier
    return issuer.get("sepa_creditor_identifier")


def blocked_reason(db: Session, invoice: Invoice, workspace: Workspace, mandate: InvoiceSepaMandate | None):
    if mandate and mandate.signed_at:
        return None
    if not invoice.issued_at or not invoice.issued_snapshot:
        return "invoice_not_issued"
    if invoice.status not in PAYABLE or invoice.credited_at:
        return "invoice_closed"
    if invoice.onsite_signature_enabled and (
        not invoice.onsite_signed_at
        or not db.query(BillingSignature.id).filter_by(
            invoice_id=invoice.id, workspace_id=invoice.workspace_id,
        ).scalar()
    ):
        return "invoice_not_signed"
    if not mandate and not creditor_identifier(invoice, workspace):
        return "missing_creditor_identifier"
    return None


BLOCKED_MESSAGES = {
    "invoice_not_issued": "Émettez la facture avant de préparer le mandat.",
    "invoice_closed": "Cette facture est close. Le mandat ne peut plus être préparé ou signé.",
    "invoice_not_signed": "Faites d’abord signer la facture. La signature sur place est activée pour ce document.",
    "missing_creditor_identifier": "Renseignez l’identifiant créancier SEPA de l’émetteur dans les paramètres de facturation.",
}


def ensure_ready(db: Session, invoice: Invoice, workspace: Workspace, mandate=None):
    reason = blocked_reason(db, invoice, workspace, mandate)
    if reason:
        raise HTTPException(409, BLOCKED_MESSAGES[reason])


def mandate_metadata(mandate, reason=None, *, bank_details=None):
    data = {
        "reference": mandate.reference if mandate else None,
        "signed_at": mandate.signed_at.isoformat() if mandate and mandate.signed_at else None,
        "debtor_name": mandate.parties["debtor"]["name"] if mandate else None,
        "blocked_reason": reason,
    }
    if bank_details:
        data["bank_details"] = bank_details
    return JSONResponse(data, headers=NO_STORE)


@router.get("")
def status(
    invoice_id: int,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_current_workspace),
):
    invoice = invoice_for_mandate(db, workspace.id, invoice_id)
    mandate = find_mandate(db, invoice)
    return mandate_metadata(mandate, blocked_reason(db, invoice, workspace, mandate))


def mandate_parties(invoice: Invoice) -> dict:
    issuer = invoice.issued_snapshot["emitter"]
    client = invoice.issued_snapshot["client"]
    return {
        "invoice_reference": invoice.reference,
        "creditor": {
            "name": issuer["legal_name"],
            "address": [
                issuer["legal_address"],
                f'{issuer["legal_postal_code"]} {issuer["legal_city"]}',
                issuer["legal_country"],
            ],
        },
        "debtor": {
            "name": client["company_name"] or client["name"],
            "address": [
                client["address_line1"], client.get("address_line2"),
                f'{client["postal_code"]} {client["city"]}',
                client["country"],
            ],
        },
    }


def saved_bank_details(db: Session, invoice: Invoice) -> dict:
    record = db.query(BillingClient.iban_encrypted, BillingClient.bic).filter_by(
        id=invoice.client_id, workspace_id=invoice.workspace_id,
    ).one_or_none()
    if record is None:
        return {"iban_issue": "missing"}
    iban = normalize_iban(decrypt_iban(record.iban_encrypted))
    bic = re.sub(r"\s+", "", record.bic or "").upper()
    details = {}
    if valid_iban(iban):
        details["iban"] = format_iban(iban)
    elif not record.iban_encrypted:
        details["iban_issue"] = "missing"
    elif not iban:
        details["iban_issue"] = "unreadable"
    else:
        details["iban_issue"] = "invalid"
    if BIC_PATTERN.fullmatch(bic):
        details["bic"] = bic
    return details


@router.post("/prepare")
def prepare(
    invoice_id: int,
    prefill_bank_details: bool = False,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_current_workspace),
):
    invoice = invoice_for_mandate(db, workspace.id, invoice_id, lock=True)
    mandate = find_mandate(db, invoice)
    ensure_ready(db, invoice, workspace, mandate)
    if mandate is None:
        mandate = InvoiceSepaMandate(
            invoice_id=invoice.id, workspace_id=workspace.id,
            reference="RUM" + uuid4().hex.upper(),
            creditor_identifier=creditor_identifier(invoice, workspace),
            parties=mandate_parties(invoice),
        )
        db.add(mandate)
        db.commit()
    bank_details = saved_bank_details(db, invoice) if prefill_bank_details and not mandate.signed_at else None
    return mandate_metadata(mandate, bank_details=bank_details)


def unsigned_mandate(db, invoice, workspace):
    mandate = find_mandate(db, invoice)
    ensure_ready(db, invoice, workspace, mandate)
    if not mandate:
        raise HTTPException(409, "Préparez le mandat avant de le signer.")
    if mandate.signed_at:
        raise HTTPException(409, "Ce mandat est déjà signé.")
    return mandate


@router.post("/preview")
def preview(
    invoice_id: int, data: MandateDetails,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_current_workspace),
):
    invoice = invoice_for_mandate(db, workspace.id, invoice_id)
    mandate = unsigned_mandate(db, invoice, workspace)
    pdf = render_mandate(mandate, data)
    return JSONResponse({
        "reference": mandate.reference,
        "attestation": mandate_authorization(mandate.parties["creditor"]["name"]),
        "document_sha256": hashlib.sha256(pdf).hexdigest(),
        "pdf_base64": base64.b64encode(pdf).decode("ascii"),
    }, headers=NO_STORE)


@router.post("/sign", status_code=201)
def sign(
    invoice_id: int, data: MandateSignature,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_current_workspace),
    user: User = Depends(get_current_user),
):
    invoice = invoice_for_mandate(db, workspace.id, invoice_id, lock=True)
    mandate = unsigned_mandate(db, invoice, workspace)
    digest = hashlib.sha256(render_mandate(mandate, data)).hexdigest()
    if digest != data.document_sha256:
        raise HTTPException(409, "Le mandat a changé. Vérifiez le nouveau PDF avant de signer.")
    signature = decode_signature(data.signature_png)
    mandate.signed_at = datetime.now(timezone.utc)
    mandate.recorded_by = user.id
    mandate.document_sha256 = digest
    mandate.signed_pdf = render_mandate(
        mandate, data, signed_at=mandate.signed_at,
        signer_name=data.signer_name, signature=signature,
    )
    audit(invoice, "sepa_mandate_signed", user.id, {"reference": mandate.reference})
    db.commit()
    return JSONResponse(
        {"reference": mandate.reference, "signed_at": mandate.signed_at.isoformat()},
        status_code=201, headers=NO_STORE,
    )


@router.get("/pdf")
def download(
    invoice_id: int,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_current_workspace),
):
    invoice = invoice_for_mandate(db, workspace.id, invoice_id)
    mandate = find_mandate(db, invoice)
    if not mandate:
        raise HTTPException(404, "Aucun mandat préparé pour cette facture.")
    ensure_ready(db, invoice, workspace, mandate)
    suffix = "-signe" if mandate.signed_at else "-a-completer"
    pdf = mandate.signed_pdf if mandate.signed_at else render_mandate(mandate)
    return Response(pdf, media_type="application/pdf", headers={
        **NO_STORE,
        "Content-Disposition": f'attachment; filename="mandat-sepa-{mandate.reference}{suffix}.pdf"',
    })
