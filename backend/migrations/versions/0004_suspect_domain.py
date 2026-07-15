"""suspect-search domain — cameras + detections

Revision ID: 0004_suspect_domain
Revises: 0003_email_templates
Create Date: 2026-07-07

Creates the suspect-search domain tables: ``sus_cameras`` (RTSP sources indexed for
search) and ``sus_detections`` (deduped person/bag/suitcase sightings with appearance
attributes + colour features). Uses metadata.create_all(checkfirst) so only the new
tables are created (the edge base tables already exist).
"""

from alembic import op

revision = "0004_suspect_domain"
down_revision = "0003_email_templates"
branch_labels = None
depends_on = None


def _metadata():
    # Import inside the function so the models register on Base.metadata at run time.
    from edge.db.base import Base
    import app.domain.models  # noqa: F401 — registers sus_cameras + sus_detections

    return Base.metadata


def upgrade() -> None:
    # checkfirst=True (create_all default) → creates only the not-yet-present tables.
    _metadata().create_all(op.get_bind())


def downgrade() -> None:
    op.drop_table("sus_detections")
    op.drop_table("sus_cameras")
