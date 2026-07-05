"""Suspect cameras (video sources) CRUD + connection test."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.auth.deps import require_permission
from edge.core.audit import record as audit_record
from edge.core.errors import NotFoundError
from edge.core.logging import get_logger
from edge.core.storage import get_storage
from edge.db.base import get_db

from ..domain.models import Camera
from ..domain.permissions import SuspectPerm
from .schemas import CameraCreate, CameraOut, CameraUpdate

log = get_logger("suspect.cameras")

router = APIRouter(prefix="/suspect/cameras", tags=["suspect-cameras"])


async def _out(c: Camera) -> CameraOut:
    out = CameraOut.model_validate(c)
    out.snapshot_url = await get_storage().url(c.snapshot_key) if c.snapshot_key else None
    return out


@router.get("", response_model=list[CameraOut])
async def list_cameras(db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.CAMERA_READ))):
    rows = (await db.execute(select(Camera).order_by(Camera.name))).scalars().all()
    return [await _out(c) for c in rows]


@router.post("", response_model=CameraOut, status_code=201)
async def create_camera(data: CameraCreate, db: AsyncSession = Depends(get_db), actor=Depends(require_permission(SuspectPerm.CAMERA_MANAGE))):
    c = Camera(**data.model_dump())
    db.add(c)
    await db.commit()
    await db.refresh(c)
    await audit_record(db, actor=actor, action="suspect.camera.create", target_type="suspect_camera", target_id=str(c.id), meta={"name": c.name})
    return await _out(c)


@router.put("/{camera_id}", response_model=CameraOut)
async def update_camera(camera_id: uuid.UUID, data: CameraUpdate, db: AsyncSession = Depends(get_db), actor=Depends(require_permission(SuspectPerm.CAMERA_MANAGE))):
    c = await db.get(Camera, camera_id)
    if c is None:
        raise NotFoundError("camera not found")
    for k, v in data.model_dump(exclude_none=True).items():
        setattr(c, k, v)
    await db.commit()
    await db.refresh(c)
    return await _out(c)


@router.delete("/{camera_id}", status_code=204)
async def delete_camera(camera_id: uuid.UUID, db: AsyncSession = Depends(get_db), actor=Depends(require_permission(SuspectPerm.CAMERA_MANAGE))):
    c = await db.get(Camera, camera_id)
    if c is None:
        raise NotFoundError("camera not found")
    name = c.name
    await db.delete(c)
    await db.commit()
    await audit_record(db, actor=actor, action="suspect.camera.delete", target_type="suspect_camera", target_id=str(camera_id), meta={"name": name})


def _grab_frame(url: str) -> bytes | None:
    import cv2

    from edge.stream.rtsp import RTSPReader

    reader = RTSPReader(url, fps=1, reconnect=False)
    try:
        for frame in reader.frames():
            ok, buf = cv2.imencode(".jpg", frame)
            return buf.tobytes() if ok else None
    finally:
        reader.close()
    return None


@router.post("/{camera_id}/test", response_model=CameraOut)
async def test_camera(camera_id: uuid.UUID, db: AsyncSession = Depends(get_db), actor=Depends(require_permission(SuspectPerm.CAMERA_MANAGE))):
    c = await db.get(Camera, camera_id)
    if c is None:
        raise NotFoundError("camera not found")
    try:
        frame = await run_in_threadpool(_grab_frame, c.rtsp_url)
    except Exception as exc:  # noqa: BLE001
        frame = None
        c.last_error = str(exc)[:500]
    if frame:
        key = f"suspect/cameras/{c.id.hex}.jpg"
        await get_storage().put(key, frame, "image/jpeg")
        c.snapshot_key = key
        c.status = "online"
        c.last_seen_at = dt.datetime.now(dt.timezone.utc)
        c.last_error = None
    else:
        c.status = "error"
        c.last_error = c.last_error or "no frame received"
    await db.commit()
    await db.refresh(c)
    return await _out(c)
