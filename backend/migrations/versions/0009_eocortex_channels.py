"""eocortex NVR/channel restructure

NVR (eocortex_servers): rename host→ip, login→username; add `extra` JSON;
drop channel_id + gvd_vms_urid (they move to per-channel rows). New
eocortex_channels table (one row per VMS channel → gvd_vms_urid mapping).

Revision ID: 0009_eocortex_channels
Revises: 0008_eocortex_servers
Create Date: 2026-08-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0009_eocortex_channels"
down_revision = "0008_eocortex_servers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── NVR: rename + reshape columns (empty/low-volume table; renames preserve data) ──
    op.alter_column("eocortex_servers", "host", new_column_name="ip")
    op.alter_column("eocortex_servers", "login", new_column_name="username")
    op.add_column("eocortex_servers", sa.Column("extra", sa.JSON(), nullable=False, server_default="{}"))
    op.drop_column("eocortex_servers", "channel_id")
    op.drop_column("eocortex_servers", "gvd_vms_urid")

    # ── Channels table ──
    op.create_table(
        "eocortex_channels",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("nvr_id", sa.Uuid(), sa.ForeignKey("eocortex_servers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel_name", sa.String(), nullable=False),
        sa.Column("gvd_vms_urid", sa.String(), nullable=True),
        sa.Column("channel_id", sa.String(), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_eocortex_channels_nvr_id", "eocortex_channels", ["nvr_id"])


def downgrade() -> None:
    op.drop_index("ix_eocortex_channels_nvr_id", table_name="eocortex_channels")
    op.drop_table("eocortex_channels")
    op.add_column("eocortex_servers", sa.Column("gvd_vms_urid", sa.String(), nullable=True))
    op.add_column("eocortex_servers", sa.Column("channel_id", sa.String(), nullable=True))
    op.drop_column("eocortex_servers", "extra")
    op.alter_column("eocortex_servers", "username", new_column_name="login")
    op.alter_column("eocortex_servers", "ip", new_column_name="host")
