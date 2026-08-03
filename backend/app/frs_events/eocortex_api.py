"""Eocortex config API — per-server CRUD + live connector logs.

Powers the Settings ▸ Eocortex Config page: manage the (up to N) VMS servers the
connector listens to, and stream the connector's real-time logs for debugging. All
endpoints are settings-gated; the log stream uses ?token= (EventSource can't send an
Authorization header). Passwords are write-only (never returned).
"""

from __future__ import annotations

import asyncio
import datetime
import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.auth.deps import require_permission
from edge.auth.security import decode_token
from edge.core.errors import UnauthorizedError
from edge.db.base import get_db

from ..domain.permissions import SusPerm
from . import eocortex_logs as logbus
from .models import EocortexServer

router = APIRouter(prefix="/frs/eocortex", tags=["eocortex"])


class ServerIn(BaseModel):
    name: str
    host: str
    port: str = "8080"
    login: str = "root"
    password: str | None = None
    channel_id: str | None = None
    gvd_vms_urid: str | None = None
    enabled: bool = True


class ServerOut(BaseModel):
    id: uuid.UUID
    name: str
    host: str
    port: str
    login: str
    channel_id: str | None = None
    gvd_vms_urid: str | None = None
    enabled: bool
    status: str
    last_error: str | None = None
    last_event_at: datetime.datetime | None = None
    events_count: int
    has_password: bool = False

    class Config:
        from_attributes = True


def _out(s: EocortexServer) -> ServerOut:
    o = ServerOut.model_validate(s)
    o.has_password = bool(s.password)
    return o


@router.get("/servers", response_model=list[ServerOut])
async def list_servers(db: AsyncSession = Depends(get_db), _=Depends(require_permission(SusPerm.SETTINGS_MANAGE))):
    rows = (await db.execute(select(EocortexServer).order_by(EocortexServer.created_at))).scalars().all()
    return [_out(s) for s in rows]


@router.post("/servers", response_model=ServerOut, status_code=201)
async def create_server(body: ServerIn, db: AsyncSession = Depends(get_db), _=Depends(require_permission(SusPerm.SETTINGS_MANAGE))):
    s = EocortexServer(**body.model_dump())
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return _out(s)


@router.put("/servers/{sid}", response_model=ServerOut)
async def update_server(sid: uuid.UUID, body: ServerIn, db: AsyncSession = Depends(get_db), _=Depends(require_permission(SusPerm.SETTINGS_MANAGE))):
    s = await db.get(EocortexServer, sid)
    if s is None:
        raise HTTPException(status_code=404, detail="server not found")
    data = body.model_dump()
    for k, v in data.items():
        # Keep the existing password when the edit form leaves it blank.
        if k == "password" and (v is None or v == ""):
            continue
        setattr(s, k, v)
    await db.commit()
    await db.refresh(s)
    return _out(s)


@router.delete("/servers/{sid}", status_code=204)
async def delete_server(sid: uuid.UUID, db: AsyncSession = Depends(get_db), _=Depends(require_permission(SusPerm.SETTINGS_MANAGE))):
    s = await db.get(EocortexServer, sid)
    if s is not None:
        await db.delete(s)
        await db.commit()


@router.post("/servers/{sid}/toggle", response_model=ServerOut)
async def toggle_server(sid: uuid.UUID, db: AsyncSession = Depends(get_db), _=Depends(require_permission(SusPerm.SETTINGS_MANAGE))):
    s = await db.get(EocortexServer, sid)
    if s is None:
        raise HTTPException(status_code=404, detail="server not found")
    s.enabled = not s.enabled
    await db.commit()
    await db.refresh(s)
    return _out(s)


@router.get("/logs")
async def get_logs(limit: int = Query(200, le=500), _=Depends(require_permission(SusPerm.SETTINGS_MANAGE))):
    """Recent connector log lines (oldest→newest)."""
    return await logbus.recent(limit)


@router.get("/logs/stream")
async def logs_stream(request: Request, token: str = Query(...)):
    """Live SSE stream of the connector's logs (real-time debugging console)."""
    try:
        decode_token(token)
    except Exception as exc:
        raise UnauthorizedError("invalid or expired token") from exc

    q: asyncio.Queue = asyncio.Queue(maxsize=500)

    async def _pump():
        try:
            async for item in logbus.subscribe():
                try:
                    q.put_nowait(item)
                except asyncio.QueueFull:
                    pass
        except asyncio.CancelledError:
            pass

    task = asyncio.create_task(_pump())

    async def _gen():
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(item)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            task.cancel()

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
