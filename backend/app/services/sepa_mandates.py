"""SEPA Core one-off mandate documents. This service only prepares evidence."""

import re
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Flowable, HRFlowable, Image, KeepTogether, Paragraph, SimpleDocTemplate,
    Spacer, Table, TableStyle,
)

from app.core.encryption import format_iban


def uses_sepa_mandate(terms: str | None) -> bool:
    return (terms or "").strip().casefold() in {
        "mandat de prélèvement", "mandat de prélèvement sepa",
    }


def valid_iban(iban: str) -> bool:
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", iban):
        return False
    if iban.startswith("FR") and len(iban) != 27:
        return False
    digits = "".join(c if c.isdigit() else str(ord(c) - 55) for c in iban[4:] + iban[:4])
    return int(digits) % 97 == 1


def mandate_authorization(creditor: str) -> str:
    return (
        f"En signant ce formulaire de mandat, vous autorisez (A) {creditor} à envoyer "
        "des instructions à votre banque pour débiter votre compte, et (B) votre banque "
        f"à débiter votre compte conformément aux instructions de {creditor}. "
        "Vous bénéficiez du droit d’être remboursé par votre banque selon les conditions "
        "décrites dans la convention que vous avez passée avec elle. "
        "Une demande de remboursement doit être présentée dans les 8 semaines suivant "
        "la date de débit de votre compte pour un prélèvement autorisé."
    )


class PaperField(Flowable):
    """Printable PDF text field with an empty value for the recipient to fill in."""

    def __init__(self, field_name: str, label: str, max_length: int):
        super().__init__()
        self.field_name = field_name
        self.label = label
        self.max_length = max_length

    def wrap(self, available_width, available_height):
        self.width = available_width
        self.height = 23
        return self.width, self.height

    def draw(self):
        self.canv.acroForm.textfield(
            name=self.field_name, tooltip=self.label, value="", x=0, y=0,
            width=self.width, height=self.height, relative=True,
            borderColor=colors.HexColor("#B7B7B7"), fillColor=colors.white,
            textColor=colors.black, borderStyle="solid", borderWidth=0.7,
            forceBorder=True, annotationFlags="print", fontName="Helvetica",
            fontSize=10, maxlen=self.max_length,
        )


def render_mandate(mandate, details=None, *, signed_at=None, signer_name=None, signature=None) -> bytes:
    out = BytesIO()
    doc = SimpleDocTemplate(
        out, pagesize=A4, invariant=True, title="Mandat de prélèvement SEPA",
        leftMargin=17 * mm, rightMargin=17 * mm, topMargin=16 * mm, bottomMargin=15 * mm,
    )
    grey = colors.HexColor("#494949")
    border = colors.HexColor("#D7D7D7")
    title = ParagraphStyle("MandateTitle", fontName="Helvetica-Bold", fontSize=22, leading=27)
    heading = ParagraphStyle("MandateHeading", fontName="Helvetica-Bold", fontSize=12, leading=16, spaceAfter=4)
    text = ParagraphStyle("MandateText", fontSize=10, leading=14)
    label = ParagraphStyle("MandateLabel", parent=text, fontSize=9, leading=12, textColor=grey)

    def paragraph(value, style=text):
        return Paragraph(escape(value).replace("\n", "<br/>"), style)

    def section(value):
        return [
            Spacer(1, 11), HRFlowable(width="100%", color=border, thickness=0.6, spaceAfter=8),
            paragraph(value, heading),
        ]

    def field(name, field_label, max_length, value=None):
        return [
            paragraph(field_label, label),
            Spacer(1, 3),
            PaperField(name, field_label, max_length) if value is None else paragraph(value),
            Spacer(1, 7),
        ]

    def field_pair(left, right, fraction=0.5):
        table = Table([[left, right]], colWidths=[doc.width * fraction, doc.width * (1 - fraction)])
        table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (0, 0), 0),
            ("RIGHTPADDING", (1, 0), (1, 0), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        return table

    creditor = mandate.parties["creditor"]
    debtor = mandate.parties["debtor"]

    def party_lines(party):
        return "\n".join(filter(None, (party["name"], *party["address"])))

    parties = Table([[
        [paragraph("Créancier", heading), paragraph(party_lines(creditor))],
        [paragraph("Client facturé", heading), paragraph(party_lines(debtor))],
    ]], colWidths=[doc.width / 2] * 2)
    parties.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F4F4F4")),
        ("LINEBEFORE", (1, 0), (1, -1), 0.6, colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))

    story = [
        paragraph("Mandat de prélèvement SEPA", title),
        paragraph("Prélèvement ponctuel · SEPA Core"),
        Spacer(1, 9),
        paragraph(f"Référence unique du mandat (RUM) : {mandate.reference}"),
        paragraph(f"Identifiant du créancier SEPA (ICS) : {mandate.creditor_identifier}"),
        paragraph(f"Facture associée : {mandate.parties['invoice_reference']}", label),
        Spacer(1, 10),
        parties,
        *section("Compte à débiter"),
        *field("holder", "Titulaire du compte à débiter", 160, details.holder_name if details else None),
        *field(
            "holder_address", "Adresse du titulaire (si différente de celle du client facturé)", 240,
            (details.holder_address or "Identique à celle du client facturé") if details else None,
        ),
        field_pair(
            field("iban", "IBAN", 42, format_iban(details.iban) if details else None),
            field("bic", "BIC, si demandé", 11, (details.bic or "—") if details else None),
            fraction=0.67,
        ),
        *section("Autorisation de prélèvement"),
        paragraph(mandate_authorization(creditor["name"])),
        Spacer(1, 5),
        paragraph("Votre banque peut vous remettre un document détaillant vos droits relatifs à ce mandat.", label),
    ]

    signing = section("Date, lieu et signature")
    if details is None:
        signing.append(field_pair(
            field("date_place", "Date et lieu", 150),
            field("signer", "Nom du signataire", 160),
        ))
    else:
        signing += [paragraph(f"Lieu : {details.place}")]
        if signed_at is not None:
            signing += [
                paragraph(f"Date de signature : {signed_at:%d/%m/%Y à %H:%M} UTC"),
                paragraph(f"Signataire déclaré : {signer_name}"),
            ]
    signing += [Spacer(1, 6), paragraph("Signature du débiteur ou de son représentant", label)]
    if signature is not None:
        image = Image(signature)
        factor = min(75 * mm / image.imageWidth, 23 * mm / image.imageHeight)
        image.drawWidth = image.imageWidth * factor
        image.drawHeight = image.imageHeight * factor
        image.hAlign = "LEFT"
        signing.append(image)
    else:
        box = Table([[""]], colWidths=[doc.width], rowHeights=[22 * mm])
        box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, border)]))
        signing.append(box)
    doc.build(story + [KeepTogether(signing)])
    return out.getvalue()
