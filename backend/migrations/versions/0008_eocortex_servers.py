"""eocortex servers — per-server connector config + runtime status

Revision ID: 0008_eocortex_servers
Revises: 0007_frs_events
Create Date: 2026-08-03
"""

from alembic import op

revision = "0008_eocortex_servers"
down_revision = "0007_frs_events"
branch_labels = None
depends_on = None


def _metadata():
    from edge.db.base import Base
    import app.frs_events.models  # noqa: F401 — registers eocortex_servers + frs_events

    return Base.metadata


def upgrade() -> None:
    _metadata().create_all(op.get_bind())


def downgrade() -> None:
    op.drop_table("eocortex_servers")
