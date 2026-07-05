"""suspect domain — cameras, search results, jobs, settings.

Revision ID: 0004_suspect_domain
Revises: 0003_email_templates
"""

from __future__ import annotations

from alembic import op

revision = "0004_suspect_domain"
down_revision = "0003_email_templates"
branch_labels = None
depends_on = None


def _metadata():
    from edge.db.base import Base
    import app.domain.models  # noqa: F401 — registers suspect tables on Base.metadata
    return Base.metadata


def upgrade() -> None:
    # checkfirst so only the new suspect_* tables are created (edge tables already exist).
    _metadata().create_all(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    from sqlalchemy import text
    for t in ("suspect_results", "suspect_jobs", "suspect_settings", "suspect_cameras"):
        op.execute(text(f"DROP TABLE IF EXISTS {t} CASCADE"))
