"""Store a reply address for rights requests submitted without an account."""

from alembic import op
import sqlalchemy as sa

revision = "068_public_privacy_requests"
down_revision = "067_browser_key_binding"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "privacy_requests", sa.Column("requester_email", sa.String(length=254), nullable=True)
    )


def downgrade():
    existing = op.get_bind().execute(
        sa.text("SELECT 1 FROM privacy_requests WHERE requester_email IS NOT NULL LIMIT 1")
    ).first()
    if existing:
        raise RuntimeError("Les demandes de droits déposées sans compte doivent être conservées.")
    op.drop_column("privacy_requests", "requester_email")
