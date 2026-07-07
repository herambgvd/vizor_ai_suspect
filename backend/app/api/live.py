"""Suspect-Search live feed — recent detections + MediaMTX live-stream republish.

``GET /suspect/live`` returns the newest indexed detections (last 10 minutes) for the
Live wall's detections feed. ``/streams`` republishes each camera's RTSP through
MediaMTX so the browser plays HLS/WebRTC without ever touching the camera (ported
verbatim from the People-Analytics live API). Gated by ``suspect.detection.read``.
"""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.auth.deps import require_permission
from edge.core.errors import NotFoundError
from edge.core.logging import get_logger
from edge.core.storage import get_storage
from edge.db.base import get_db
from edge.stream.mediamtx import MediaMTXClient, MediaMTXError

from ..domain.models import Camera, Detection
from ..domain.permissions import SusPerm

log = get_logger("suspect.live")

router = APIRouter(prefix="/suspect/live", tags=["suspect-live"])


@router.get("")
async def live_feed(
    camera_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.DETECTION_READ)),
) -> dict:
    """Newest detections (last 10 minutes), optionally scoped to a camera."""
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)
    stmt = select(Detection).where(Detection.triggered_at >= since)
    if camera_id:
        stmt = stmt.where(Detection.camera_id == camera_id)
    rows = (
        await db.execute(stmt.order_by(Detection.triggered_at.desc()).limit(limit))
    ).scalars().all()
    storage = get_storage()
    items = []
    for d in rows:
        attrs = d.attributes or {}
        thumb = d.crop_key or d.snapshot_key
        ts = d.triggered_at.isoformat() if d.triggered_at else None
        items.append({
            "id": str(d.id),
            "object_type": d.object_type,
            "camera_id": str(d.camera_id) if d.camera_id else None,
            "camera_name": d.camera_name,
            "confidence": d.confidence,
            "thumbnail_url": await storage.url(thumb) if thumb else None,
            "snapshot_url": await storage.url(thumb) if thumb else None,
            "timestamp": ts,
            "triggered_at": ts,
            "top_type": attrs.get("top_type"),
            "top_hex": attrs.get("top_hex"),
            "bottom_type": attrs.get("bottom_type"),
            "bottom_hex": attrs.get("bottom_hex"),
            "dominant_hex": attrs.get("dominant_hex"),
            "accessories": attrs.get("accessories", []),
        })
    return {"items": items}


# =============================================================================
# Live video streams — register a camera's RTSP under MediaMTX and hand the
# browser back HLS / WebRTC republish URLs for the VMS wall. MediaMTX pulls the
# camera on demand and re-publishes it on host-published ports, so the Live wall
# never touches the camera RTSP. (Ported verbatim from People-Analytics live.py.)
# =============================================================================

def _stream_urls_for(camera: Camera) -> dict:
    """Ensure a MediaMTX path for ``camera`` and return its playback URLs."""
    name = f"cam-{camera.id}"
    client = MediaMTXClient()
    try:
        try:
            client.add_path(name, camera.rtsp_url)
        except MediaMTXError as exc:
            # add_path isn't idempotent — MediaMTX 400s if the path already exists.
            # That's the happy path for a re-mount: treat "already exists" as success.
            if "already exists" not in str(exc):
                raise
            log.debug("MediaMTX path %s already registered — reusing", name)
        return {
            "name": name,
            "hls": client.read_url(name, "hls"),
            "webrtc": client.read_url(name, "webrtc"),
        }
    finally:
        client.close()


@router.post("/streams/{camera_id}")
async def register_stream(
    camera_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.DETECTION_READ)),
) -> dict:
    """Register (or refresh) the live MediaMTX stream for one camera and return its URLs."""
    camera = await db.get(Camera, camera_id)
    if camera is None:
        raise NotFoundError(f"camera {camera_id} not found")
    try:
        return await run_in_threadpool(_stream_urls_for, camera)
    except MediaMTXError as exc:
        log.error("MediaMTX register failed for camera %s: %s", camera_id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/streams")
async def list_streams(
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.DETECTION_READ)),
) -> dict:
    """Ensure + return live-stream URLs for every enabled camera (bulk wall bootstrap)."""
    rows = (
        await db.execute(select(Camera).where(Camera.enabled.is_(True)).order_by(Camera.name))
    ).scalars().all()
    items = []
    for c in rows:
        entry = {"camera_id": str(c.id)}
        try:
            entry.update(await run_in_threadpool(_stream_urls_for, c))
        except MediaMTXError as exc:
            entry["error"] = str(exc)
            log.warning("MediaMTX register failed for camera %s: %s", c.id, exc)
        items.append(entry)
    return {"items": items}
