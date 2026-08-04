"""eocortex NVR layer — Server (VMS) → NVR → Channel

Adds eocortex_nvrs (config metadata under a Server) and repoints
eocortex_channels.nvr_id from eocortex_servers → eocortex_nvrs. The channels table
is empty at this point, so it is dropped + recreated with the new FK.

Revision ID: 0010_eocortex_nvr_layer
Revises: 0009_eocortex_channels
Create Date: 2026-08-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0010_eocortex_nvr_layer"
down_revision = "0009_eocortex_channels"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── NVR table (under a Server) ──
    op.create_table(
        "eocortex_nvrs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("server_id", sa.Uuid(), sa.ForeignKey("eocortex_servers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("ip", sa.String(), nullable=True),
        sa.Column("port", sa.String(), nullable=True),
        sa.Column("username", sa.String(), nullable=True),
        sa.Column("password", sa.String(), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_eocortex_nvrs_server_id", "eocortex_nvrs", ["server_id"])

    # ── repoint channels.nvr_id → eocortex_nvrs (table is empty) ──
    op.drop_index("ix_eocortex_channels_nvr_id", table_name="eocortex_channels")
    op.drop_table("eocortex_channels")
    op.create_table(
        "eocortex_channels",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("nvr_id", sa.Uuid(), sa.ForeignKey("eocortex_nvrs.id", ondelete="CASCADE"), nullable=False),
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
    op.drop_index("ix_eocortex_nvrs_server_id", table_name="eocortex_nvrs")
    op.drop_table("eocortex_nvrs")
