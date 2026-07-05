"""Suspect-Search domain ORM models.

- Camera:        video sources indexed + searched.
- SearchResult:  a candidate crop (person/bag) with extracted appearance attributes
                 + its ReID embedding point in Qdrant; the rows the search reads/filters.
- SuspectJob:    background archive-indexing job (searches are synchronous).
- SuspectSettings: singleton feature config (public dashboard + ingest API).

All portable types (Uuid/JSON/String) so the same models run on Postgres and SQLite.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from edge.db.base import Base


class Camera(Base):
    """A video source that gets indexed for suspect search (and shown on the wall)."""

    __tablename__ = "suspect_cameras"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False, index=True)
    rtsp_url: Mapped[str] = mapped_column(String, nullable=False)
    location: Mapped[str | None] = mapped_column(String, nullable=True)
    zone: Mapped[str | None] = mapped_column(String, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # none | nvdec — hardware decode selection for the archive indexer.
    hw_accel: Mapped[str] = mapped_column(String, nullable=False, default="none")
    # online | offline | error — maintained by the indexer's health check.
    status: Mapped[str] = mapped_column(String, nullable=False, default="offline", index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String, nullable=True)
    snapshot_key: Mapped[str | None] = mapped_column(String, nullable=True)
    attributes: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class SearchResult(Base):
    """A candidate detection (person/bag) with appearance attributes + a thumbnail.

    Written by the archive indexer (YOLO detect -> ReID embed -> attribute extract ->
    Qdrant point keyed by this id). The search API filters / vector-ranks these rows.
    """

    __tablename__ = "suspect_results"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    camera_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    camera_name: Mapped[str | None] = mapped_column(String, nullable=True)
    object_type: Mapped[str] = mapped_column(String, nullable=False, default="person", index=True)  # person | bag
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # appearance attributes
    top_type: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    top_hex: Mapped[str | None] = mapped_column(String, nullable=True)
    bottom_type: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    bottom_hex: Mapped[str | None] = mapped_column(String, nullable=True)
    dominant_hex: Mapped[str | None] = mapped_column(String, nullable=True)
    gender: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    age_band: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    accessories: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    bbox: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    thumb_key: Mapped[str | None] = mapped_column(String, nullable=True)
    recording_id: Mapped[str | None] = mapped_column(String, nullable=True)
    offset_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detection_mode: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SuspectJob(Base):
    """A background job (archive indexing). Searches are synchronous; only indexing polls."""

    __tablename__ = "suspect_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_type: Mapped[str] = mapped_column(String, nullable=False, default="index")  # index
    status: Mapped[str] = mapped_column(String, nullable=False, default="queued")   # queued|running|completed|failed|cancelled
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    message: Mapped[str | None] = mapped_column(String, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class SuspectSettings(Base):
    """Singleton feature config (row id='singleton')."""

    __tablename__ = "suspect_settings"

    id: Mapped[str] = mapped_column(String, primary_key=True, default="singleton")
    public_dashboard_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ingest_api_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ingest_api_key: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
