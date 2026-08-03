"""FRS Events ORM model — one row per face-recognition event from Eocortex."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Uuid, func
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
