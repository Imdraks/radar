"""On-site acknowledgements for a specific rendered billing document."""

import base64
import binascii
import hashlib
from datetime import datetime, timezone
from io import BytesIO
from typing import Literal
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageChops, UnidentifiedImageError
from pydantic import BaseModel, Field
from pypdf import PdfWriter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image as PdfImage, Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy.orm import Session

from app.api.billing import (
    add_audit_log,
    locked_quote,
    render_invoice_pdf,
    render_quote_pdf,
    require_signature_client,
)
from app.api.deps import can_write_workspace, get_current_user, get_current_workspace_id, get_db
from app.db.models.billing import BillingSignature, Invoice, InvoiceStatus, Quote, QuoteStatus
from app.db.models.user import User
from app.db.models.workspace import Workspace
from app.services.invoice_lifecycle import audit, locked_invoice

router = APIRouter()

DocumentKind = Literal["quotes", "invoices"]
ATTESTATIONS = {
    "quotes": "Je déclare avoir lu ce devis et j’accepte son contenu et ses conditions.",
    "invoices": "Je déclare avoir lu cette facture et j’en approuve le contenu.",
}
NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


class OnsiteSignatureIn(BaseModel):
    signer_name: str = Field(min_length=2, max_length=160)
    consent: Literal[True]
    attestation: str = Field(max_length=300)
    document_version: str = Field(min_length=19, max_length=40)
    document_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    signature_png: str = Field(min_length=32, max_length=150000)


def decode_signature(value: str) -> BytesIO:
    try:
        raw = base64.b64decode(value, validate=True)
        with Image.open(BytesIO(raw), formats=("PNG",)) as image:
            if image.width > 1200 or image.height > 600:
                raise ValueError("Signature image too large")
            rgba = image.convert("RGBA")
            white = Image.new("RGBA", rgba.size, "white")
            ink = Image.alpha_composite(white, rgba).convert("L")
            difference = ImageChops.invert(ink).point(lambda pixel: 255 if pixel >= 40 else 0)
            box = difference.getbbox()
            if box is None or max(box[2] - box[0], box[3] - box[1]) < 20:
                raise ValueError("Signature is blank or a single touch")
            cleaned = BytesIO()
            ink.save(cleaned, format="PNG")
            cleaned.seek(0)
            return cleaned
    except (binascii.Error, ValueError, UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, "Tracez une signature lisible dans le cadre prévu.") from None


def render_review_pdf(db: Session, document: Quote | Invoice, workspace_id: int) -> bytes:
    if not document.onsite_signature_enabled:
        raise HTTPException(409, "La signature sur place est désactivée pour ce document.")
    if document.onsite_signed_at:
        raise HTTPException(409, "Ce document est déjà signé.")
    if isinstance(document, Quote):
        if document.status not in {QuoteStatus.DRAFT, QuoteStatus.SENT, QuoteStatus.ACCEPTED}:
            raise HTTPException(409, "Ce devis n’est plus disponible pour signature.")
    elif not document.issued_at or document.status == InvoiceStatus.CANCELLED or document.credited_at:
        raise HTTPException(409, "La facture doit être émise et en cours de validité.")
    require_signature_client(db, workspace_id, document.client_id)
    if not document.items or document.total <= 0:
        raise HTTPException(422, "Complétez les lignes et le montant du document avant la signature.")
    workspace = db.get(Workspace, workspace_id)
    if isinstance(document, Quote):
        return render_quote_pdf(document, workspace, invariant=True)
    return render_invoice_pdf(document, workspace, invariant=True)


def signed_copy(
    original: bytes, reference: str, proof: BillingSignature, signature_image: BytesIO
) -> bytes:
    styles = getSampleStyleSheet()
    receipt = BytesIO()
    picture = PdfImage(signature_image)
    scale = min(145 * mm / picture.imageWidth, 62 * mm / picture.imageHeight)
    picture.drawWidth = picture.imageWidth * scale
    picture.drawHeight = picture.imageHeight * scale
    picture.hAlign = "LEFT"
    SimpleDocTemplate(receipt).build([
        Paragraph("Attestation de signature sur place", styles["Title"]),
        Paragraph(f"Document : {escape(reference)}", styles["Normal"]),
        Paragraph(f"Signataire déclaré : {escape(proof.signer_name)}", styles["Normal"]),
        Paragraph(f"Date UTC : {proof.signed_at.isoformat(timespec='seconds')}", styles["Normal"]),
        Spacer(1, 5 * mm),
        Paragraph(escape(proof.attestation), styles["BodyText"]),
        picture,
        Spacer(1, 4 * mm),
        Paragraph(f"SHA-256 du PDF présenté : {proof.document_sha256}", styles["Normal"]),
    ])
    with PdfWriter() as writer:
        writer.append(BytesIO(original))
        writer.append(BytesIO(receipt.getvalue()))
        writer.add_attachment("original-presente.pdf", original)
        output = BytesIO()
        writer.write(output)
        return output.getvalue()


@router.get("/{kind}/{document_id}/onsite-signature/preview")
def preview(
    kind: DocumentKind,
    document_id: int,
    db: Session = Depends(get_db),
    workspace_id: int = Depends(get_current_workspace_id),
    user: User = Depends(get_current_user),
):
    if not can_write_workspace(db, user, db.get(Workspace, workspace_id)):
        raise HTTPException(403, "Le recueil de la signature est réservé aux membres autorisés.")
    model = Quote if kind == "quotes" else Invoice
    document = db.query(model).filter_by(id=document_id, workspace_id=workspace_id).first()
    if document is None:
        raise HTTPException(404, "Document non trouvé.")
    original = render_review_pdf(db, document, workspace_id)
    if len(original) > 4 * 1024 * 1024:
        raise HTTPException(413, "Le PDF est trop volumineux pour la signature sur place.")
    return JSONResponse({
        "reference": document.reference,
        "attestation": ATTESTATIONS[kind],
        "document_version": document.updated_at.isoformat(),
        "document_sha256": hashlib.sha256(original).hexdigest(),
        "pdf_base64": base64.b64encode(original).decode("ascii"),
    }, headers=NO_STORE)


@router.post("/{kind}/{document_id}/onsite-signature", status_code=201)
def sign(
    kind: DocumentKind,
    document_id: int,
    data: OnsiteSignatureIn,
    db: Session = Depends(get_db),
    workspace_id: int = Depends(get_current_workspace_id),
    user: User = Depends(get_current_user),
):
    signer_name = " ".join(data.signer_name.split())
    if len(signer_name) < 2:
        raise HTTPException(422, "Saisissez le nom du signataire.")
    signature_image = decode_signature(data.signature_png)
    document = (locked_quote if kind == "quotes" else locked_invoice)(db, document_id, workspace_id)
    original = render_review_pdf(db, document, workspace_id)
    digest = hashlib.sha256(original).hexdigest()
    if (
        document.updated_at.isoformat() != data.document_version
        or digest != data.document_sha256
        or ATTESTATIONS[kind] != data.attestation
    ):
        raise HTTPException(409, "Le document a changé. Ouvrez le nouveau PDF avant de faire signer.")

    proof = BillingSignature(
        workspace_id=workspace_id,
        quote_id=document_id if kind == "quotes" else None,
        invoice_id=document_id if kind == "invoices" else None,
        signer_name=signer_name,
        recorded_by=user.id,
        signed_at=datetime.now(timezone.utc),
        attestation=ATTESTATIONS[kind],
        document_sha256=digest,
    )
    proof.signed_pdf = signed_copy(original, document.reference, proof, signature_image)
    db.add(proof)
    document.onsite_signed_at = proof.signed_at
    if isinstance(document, Quote):
        document.status = QuoteStatus.ACCEPTED
        add_audit_log(document, "onsite_signed", user.id)
    else:
        audit(document, "onsite_signed", user.id)
    db.commit()
    return {"signed_at": document.onsite_signed_at}


@router.get("/{kind}/{document_id}/onsite-signature/pdf")
def download(
    kind: DocumentKind,
    document_id: int,
    db: Session = Depends(get_db),
    workspace_id: int = Depends(get_current_workspace_id),
):
    field = "quote_id" if kind == "quotes" else "invoice_id"
    proof = db.query(BillingSignature).filter_by(workspace_id=workspace_id, **{field: document_id}).first()
    if proof is None:
        raise HTTPException(404, "Aucun exemplaire signé pour ce document.")
    return Response(proof.signed_pdf, media_type="application/pdf", headers={
        **NO_STORE,
        "Content-Disposition": f'attachment; filename="{kind}-{document_id}-signe.pdf"',
    })
