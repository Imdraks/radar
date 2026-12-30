"""Store one-off SEPA mandates after signature of an invoice."""

import sqlalchemy as sa
from alembic import op

revision = "072_sepa_mandates"
down_revision = "071_billing_onsite_signatures"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("workspaces", sa.Column("sepa_creditor_identifier", sa.String(35)))
    op.create_table(
        "invoice_sepa_mandates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reference", sa.String(35), nullable=False, unique=True),
        sa.Column("creditor_identifier", sa.String(35), nullable=False),
        sa.Column("parties", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True)),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("document_sha256", sa.String(64)),
        sa.Column("signed_pdf", sa.LargeBinary()),
        sa.CheckConstraint(
            "(signed_at IS NULL AND signed_pdf IS NULL AND document_sha256 IS NULL) OR "
            "(signed_at IS NOT NULL AND signed_pdf IS NOT NULL AND document_sha256 IS NOT NULL)",
            name="ck_sepa_mandate_signature_complete",
        ),
    )
    op.create_index("ix_invoice_sepa_mandates_workspace_id", "invoice_sepa_mandates", ["workspace_id"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM invoice_sepa_mandates LIMIT 1")).scalar():
        raise RuntimeError("Les mandats créés doivent être conservés.")
    op.drop_table("invoice_sepa_mandates")
    op.drop_column("workspaces", "sepa_creditor_identifier")
