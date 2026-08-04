"""FRS Events ORM model — one row per face-recognition event from Eocortex."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from edge.db.base import Base


class FrsEvent(Base):
    __tablename__ = "frs_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # Gateway's event id — unique so re-delivery is idempotent (no duplicate rows).
    event_id: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    person_id: Mapped[str | None] = mapped_column(String, index=True, nullable=True)  # Eocortex FaceId
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    match_lists: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    camera_name: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    gvd_vms_urid: Mapped[str | None] = mapped_column(String, nullable=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)
    age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gender: Mapped[str | None] = mapped_column(String, nullable=True)
    emotion: Mapped[str | None] = mapped_column(String, nullable=True)
    crop_key: Mapped[str | None] = mapped_column(String, nullable=True)          # RustFS key of the face crop
    embedding_id: Mapped[str | None] = mapped_column(String, nullable=True)       # Qdrant point id (Phase B)
    indexed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)  # embedded yet?
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EocortexServer(Base):
    """One Eocortex VMS the connector live-listens to (the "Eocortex Server" page).
    Multiple servers = multiple parallel listeners (the client has 3). This is the
    CONNECTION + runtime status; its NVRs (and their channels) are config metadata
    that map each VMS channel to a gvd_vms_urid."""

    __tablename__ = "eocortex_servers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    ip: Mapped[str] = mapped_column(String, nullable=False)
    port: Mapped[str] = mapped_column(String, nullable=False, default="8080")
    username: Mapped[str] = mapped_column(String, nullable=False, default="root")
    password: Mapped[str | None] = mapped_column(String, nullable=True)
    extra: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # arbitrary key/value config
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    # Runtime status (written by the connector).
    status: Mapped[str] = mapped_column(String, nullable=False, default="offline")  # offline|connecting|connected|error
    last_error: Mapped[str | None] = mapped_column(String, nullable=True)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    events_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class EocortexNvr(Base):
    """One NVR under an Eocortex Server — config metadata (the "Eocortex Config" tree).
    Groups channels; references its parent VMS server. Its own ip/port/creds are kept
    for reference (the connector connects at the SERVER level, not per-NVR)."""

    __tablename__ = "eocortex_nvrs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    server_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("eocortex_servers.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    ip: Mapped[str | None] = mapped_column(String, nullable=True)
    port: Mapped[str | None] = mapped_column(String, nullable=True)
    username: Mapped[str | None] = mapped_column(String, nullable=True)
    password: Mapped[str | None] = mapped_column(String, nullable=True)
    extra: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class EocortexChannel(Base):
    """One channel under an NVR — maps a VMS channel_id to a gvd_vms_urid (the camera
    identity used across the platform). The connector uses these to tag each incoming
    face event with the right camera; a server with no channels ingests all channels."""

    __tablename__ = "eocortex_channels"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    nvr_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("eocortex_nvrs.id", ondelete="CASCADE"), nullable=False, index=True)
    channel_name: Mapped[str] = mapped_column(String, nullable=False)
    gvd_vms_urid: Mapped[str | None] = mapped_column(String, nullable=True)
    channel_id: Mapped[str | None] = mapped_column(String, nullable=True)   # Eocortex ChannelId this maps
    extra: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # arbitrary key/value config
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
