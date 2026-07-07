"""Shared detection writer for the suspect-search worker.

The single path for persisting a :class:`app.domain.models.Detection` — used by the
live worker after it detects, dedups (ByteTrack) and extracts appearance attributes.
Stores the object crop under ``suspect/crops/{id}.jpg`` and the full-frame snapshot
under ``suspect/snapshots/{id}.jpg`` (both best-effort), then commits the row.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from edge.core.logging import get_logger

from .domain.models import Detection

log = get_logger("suspect.detections")


async def record_detection(
    db: AsyncSession,
    *,
    camera_id=None,
    camera_name: str | None = None,
    object_type: str,
    confidence: float,
    bbox: list | None = None,
    attributes: dict | None = None,
    color_vec: list | None = None,
    crop_bytes: bytes | None = None,
    snapshot_bytes: bytes | None = None,
) -> Detection:
    """Persist one ``sus_detections`` row + its crop / snapshot JPEGs.

    Storage puts are guarded — a storage hiccup must not lose the detection, so the
    row still commits without a crop/snapshot key. Commits and returns the row.
    """
    det = Detection(
        id=uuid.uuid4(),
        camera_id=camera_id,
        camera_name=camera_name,
        object_type=object_type,
        confidence=float(confidence),
        bbox=bbox or [],
        attributes=dict(attributes or {}),
        color_vec=list(color_vec or []),
    )

    try:
        from edge.core.storage import get_storage

        storage = get_storage()
        if crop_bytes:
            ckey = f"suspect/crops/{det.id.hex}.jpg"
            await storage.put(ckey, crop_bytes, "image/jpeg")
            det.crop_key = ckey
        if snapshot_bytes:
            skey = f"suspect/snapshots/{det.id.hex}.jpg"
            await storage.put(skey, snapshot_bytes, "image/jpeg")
            det.snapshot_key = skey
    except Exception as exc:  # noqa: BLE001 — images are best-effort
        log.warning("detection image store failed det=%s err=%s", det.id, exc)

    db.add(det)
    await db.commit()
    await db.refresh(det)
    return det
