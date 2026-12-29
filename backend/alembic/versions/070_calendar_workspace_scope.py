"""Use the calendar's existing workspace column for event ownership."""

from alembic import op
import sqlalchemy as sa

revision = "070_calendar_workspace_scope"
down_revision = "069_public_privacy_idempotency"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("calendar_events", "workspace_id", nullable=True)
    # Revision 028 assigned the first workspace to legacy rows. Only the
    # project and its client can establish which workspace owned those events.
    op.execute("""
        UPDATE calendar_events AS event
        SET workspace_id = (
            SELECT client.workspace_id
            FROM projects AS project
            JOIN clients AS client ON client.id = project.client_id
            WHERE project.id = event.project_id
              AND (project.workspace_id IS NULL OR project.workspace_id = client.workspace_id)
        )
    """)
    op.create_index(
        "ix_calendar_events_workspace_start", "calendar_events", ["workspace_id", "start"]
    )


def downgrade():
    if op.get_bind().execute(sa.text("""
        SELECT 1 FROM calendar_events
        WHERE project_id IS NULL OR workspace_id IS NULL
        LIMIT 1
    """)).scalar():
        raise RuntimeError("Calendar events require workspace ownership to be preserved.")
    op.drop_index("ix_calendar_events_workspace_start", table_name="calendar_events")
    op.alter_column("calendar_events", "workspace_id", nullable=False)
