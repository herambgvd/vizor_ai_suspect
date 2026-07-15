"""suspect cameras — add per-camera ROI (region-of-interest polygons).

Detections whose foot point falls outside every ROI are not indexed; empty = whole
frame. Idempotent: guards on column existence.
"""

from alembic import op
import sqlalchemy as sa

revision = "0005_suspect_roi"
down_revision = "0004_suspect_domain"
branch_labels = None
depends_on = None


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if "roi" not in _cols("sus_cameras"):
        op.add_column(
            "sus_cameras",
            sa.Column("roi", sa.JSON(), nullable=False, server_default="[]"),
        )
        op.alter_column("sus_cameras", "roi", server_default=None)


def downgrade() -> None:
    if "roi" in _cols("sus_cameras"):
        op.drop_column("sus_cameras", "roi")
