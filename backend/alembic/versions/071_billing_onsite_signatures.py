"""Store on-site attestations for workspace billing documents."""

import sqlalchemy as sa
from alembic import op

revision = "071_billing_onsite_signatures"
down_revision = "070_calendar_workspace_scope"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("quotes", "invoices"):
        op.add_column(
            table, sa.Column("onsite_signature_enabled", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        op.add_column(table, sa.Column("onsite_signed_at", sa.DateTime(timezone=True)))
    op.create_table(
        "billing_signatures",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("quote_id", sa.Integer(), sa.ForeignKey("quotes.id", ondelete="CASCADE"), unique=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), unique=True),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("signer_name", sa.String(160), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attestation", sa.Text(), nullable=False),
        sa.Column("document_sha256", sa.String(64), nullable=False),
        sa.Column("signed_pdf", sa.LargeBinary(), nullable=False),
        sa.CheckConstraint("(quote_id IS NULL) <> (invoice_id IS NULL)", name="ck_billing_signatures_one_document"),
    )
    op.create_index("ix_billing_signatures_workspace_id", "billing_signatures", ["workspace_id"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM billing_signatures LIMIT 1")).scalar():
        raise RuntimeError("Les attestations de signature doivent être conservées.")
    op.drop_table("billing_signatures")
    for table in ("quotes", "invoices"):
        op.drop_column(table, "onsite_signed_at")
        op.drop_column(table, "onsite_signature_enabled")
