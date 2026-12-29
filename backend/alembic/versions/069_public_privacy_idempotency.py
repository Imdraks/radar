"""Keep a public privacy request stable across transport retries."""

from alembic import op
import sqlalchemy as sa

revision = "069_public_privacy_idempotency"
down_revision = "068_public_privacy_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "privacy_requests", sa.Column("submission_key", sa.Uuid(), nullable=True)
    )
    op.create_unique_constraint(
        "uq_privacy_requests_submission_key", "privacy_requests", ["submission_key"]
    )


def downgrade():
    op.drop_constraint(
        "uq_privacy_requests_submission_key", "privacy_requests", type_="unique"
    )
    op.drop_column("privacy_requests", "submission_key")
