"""frs events — Eocortex face-recognition events (card grid + investigate)

Revision ID: 0007_frs_events
Revises: 0006_settings_table
Create Date: 2026-08-03

Creates ``frs_events`` — one row per face-recognition event received from the
Eocortex gateway (crop key, person/identity, camera, time, demographics, embedding
bookkeeping). create_all(checkfirst) so only this new table is created.
"""

from alembic import op

revision = "0007_frs_events"
down_revision = "0006_settings_table"
branch_labels = None
depends_on = None


def _metadata():
    from edge.db.base import Base
    import app.frs_events.models  # noqa: F401 — registers frs_events

    return Base.metadata


def upgrade() -> None:
    _metadata().create_all(op.get_bind())


def downgrade() -> None:
    op.drop_table("frs_events")
