"""Suspect-Search domain ORM models.

A forensic person/object search tool. The live worker detects people + bags +
suitcases on every enabled camera (shared YOLO26 COCO detector), extracts
appearance attributes (clothes type + colour via the SegFormer clothes parser,
dominant colour for bags) and stores every deduped sighting as a
:class:`Detection` row with a crop + full-frame snapshot. The search API filters
and colour-ranks those rows.

Cameras reuse the proven stream plumbing (NVDEC/scale_cuda decode, offline
watchdog, per-camera restart) ported from the People-Analytics supervisor. All
portable SQLAlchemy types so the same models run on Postgres and SQLite. Tables
are prefixed ``sus_``.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from edge.db.base import Base


class Camera(Base):
    """An RTSP camera indexed by the suspect-search worker.

    Stream columns (fps / hw_accel / analyze_width / status) are ported verbatim
    from the People supervisor so the shared RTSPReader + supervisor behave
    identically. ``index_enabled`` is the master toggle: detection + indexing only
    run on a camera that is both ``enabled`` and ``index_enabled``.
    """

    __tablename__ = "sus_cameras"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False, index=True)
    rtsp_url: Mapped[str] = mapped_column(String, nullable=False)
    location: Mapped[str | None] = mapped_column(String, nullable=True)
    zone: Mapped[str | None] = mapped_column(String, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Master detection/indexing toggle — off pauses indexing without deleting.
    index_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Person/object detector confidence floor.
    person_conf: Mapped[float] = mapped_column(Float, nullable=False, default=0.4)

    # Stream (ported from FRS/People — NVDEC + GPU downscale support).
    fps: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    hw_accel: Mapped[str] = mapped_column(String, nullable=False, default="none")
    analyze_width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Region(s) of interest — polygon(s) of [[x,y],...] in 0..1 coords. Detections
    # whose foot point falls OUTSIDE every ROI are ignored (not indexed). Empty =
    # the whole frame is indexed.
    roi: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Health (maintained by the supervisor's offline watchdog).
    status: Mapped[str] = mapped_column(String, nullable=False, default="offline", index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String, nullable=True)
    snapshot_key: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Detection(Base):
    """A single deduped sighting of a person / bag / suitcase.

    Written by the live worker (YOLO26 detect → ByteTrack dedup → clothes parse /
    dominant colour → persist). One row per (track, ~time) with the object crop, a
    full-frame snapshot and the extracted appearance attributes. ``attributes``
    holds the human-readable appearance (garment type + colour name/hex,
    accessories); ``color_vec`` holds the numeric Lab colour feature the
    find-similar / colour-rank search compares.
    """

    __tablename__ = "sus_detections"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    camera_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    camera_name: Mapped[str | None] = mapped_column(String, nullable=True)
    # person | bag | suitcase
    object_type: Mapped[str] = mapped_column(String, nullable=False, default="person", index=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    # Native-pixel box normalised 0..1 w.r.t. the analysis frame: [x1, y1, x2, y2].
    bbox: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Full-frame snapshot + the object/person crop (storage keys).
    snapshot_key: Mapped[str | None] = mapped_column(String, nullable=True)
    crop_key: Mapped[str | None] = mapped_column(String, nullable=True)
    # person → {top_type, top_hex, top_name, bottom_type, bottom_hex, bottom_name,
    #           dominant_hex, accessories:[...]}
    # object → {dominant_hex, color_name}
    attributes: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Small colour feature for similar-search: person → [topLab(3), bottomLab(3),
    # domLab(3)]; object → [domLab(3)]. Lab components.
    color_vec: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
