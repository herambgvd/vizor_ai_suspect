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
from .models import EocortexChannel, EocortexNvr, EocortexServer

router = APIRouter(prefix="/frs/eocortex", tags=["eocortex"])


_PERM = Depends(require_permission(SusPerm.SETTINGS_MANAGE))


# ══ Eocortex Server (VMS connection — the connector connects here) ══
class ServerIn(BaseModel):
    name: str
    ip: str
    port: str = "8080"
    username: str = "root"
    password: str | None = None
    extra: dict = {}
    enabled: bool = True


class ServerOut(BaseModel):
    id: uuid.UUID
    name: str
    ip: str
    port: str
    username: str
    extra: dict = {}
    enabled: bool
    status: str
    last_error: str | None = None
    last_event_at: datetime.datetime | None = None
    events_count: int
    has_password: bool = False

    class Config:
        from_attributes = True


def _srv_out(s: EocortexServer) -> ServerOut:
    o = ServerOut.model_validate(s)
    o.has_password = bool(s.password)
    return o


@router.get("/servers", response_model=list[ServerOut])
async def list_servers(db: AsyncSession = Depends(get_db), _=_PERM):
    rows = (await db.execute(select(EocortexServer).order_by(EocortexServer.created_at))).scalars().all()
    return [_srv_out(s) for s in rows]


@router.post("/servers", response_model=ServerOut, status_code=201)
async def create_server(body: ServerIn, db: AsyncSession = Depends(get_db), _=_PERM):
    s = EocortexServer(**body.model_dump())
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return _srv_out(s)


@router.put("/servers/{sid}", response_model=ServerOut)
async def update_server(sid: uuid.UUID, body: ServerIn, db: AsyncSession = Depends(get_db), _=_PERM):
    s = await db.get(EocortexServer, sid)
    if s is None:
        raise HTTPException(status_code=404, detail="server not found")
    for k, v in body.model_dump().items():
        if k == "password" and (v is None or v == ""):  # blank keeps current
            continue
        setattr(s, k, v)
    await db.commit()
    await db.refresh(s)
    return _srv_out(s)


@router.delete("/servers/{sid}", status_code=204)
async def delete_server(sid: uuid.UUID, db: AsyncSession = Depends(get_db), _=_PERM):
    s = await db.get(EocortexServer, sid)
    if s is not None:
        await db.delete(s)  # NVRs + channels cascade
        await db.commit()


@router.post("/servers/{sid}/toggle", response_model=ServerOut)
async def toggle_server(sid: uuid.UUID, db: AsyncSession = Depends(get_db), _=_PERM):
    s = await db.get(EocortexServer, sid)
    if s is None:
        raise HTTPException(status_code=404, detail="server not found")
    s.enabled = not s.enabled
    await db.commit()
    await db.refresh(s)
    return _srv_out(s)


# ══ Channels (under an NVR) ══
class ChannelIn(BaseModel):
    nvr_id: uuid.UUID
    channel_name: str
    gvd_vms_urid: str | None = None
    channel_id: str | None = None
    extra: dict = {}
    enabled: bool = True


class ChannelOut(BaseModel):
    id: uuid.UUID
    nvr_id: uuid.UUID
    channel_name: str
    gvd_vms_urid: str | None = None
    channel_id: str | None = None
    extra: dict = {}
    enabled: bool

    class Config:
        from_attributes = True


def _chan_out(c: EocortexChannel) -> ChannelOut:
    return ChannelOut.model_validate(c)


# ══ NVR (config metadata under a Server — the "Eocortex Config" tree) ══
class NvrIn(BaseModel):
    server_id: uuid.UUID
    name: str
    ip: str | None = None
    port: str | None = None
    username: str | None = None
    password: str | None = None
    extra: dict = {}
    enabled: bool = True


class NvrOut(BaseModel):
    id: uuid.UUID
    server_id: uuid.UUID
    name: str
    ip: str | None = None
    port: str | None = None
    username: str | None = None
    extra: dict = {}
    enabled: bool
    has_password: bool = False
    channels: list[ChannelOut] = []

    class Config:
        from_attributes = True


def _nvr_out(n: EocortexNvr, channels: list[EocortexChannel] | None = None) -> NvrOut:
    o = NvrOut.model_validate(n)
    o.has_password = bool(n.password)
    o.channels = [_chan_out(c) for c in (channels or [])]
    return o


@router.get("/nvrs", response_model=list[NvrOut])
async def list_nvrs(db: AsyncSession = Depends(get_db), _=_PERM):
    """NVR tree — each NVR with its nested channels."""
    nvrs = (await db.execute(select(EocortexNvr).order_by(EocortexNvr.created_at))).scalars().all()
    chans = (await db.execute(select(EocortexChannel).order_by(EocortexChannel.created_at))).scalars().all()
    by_nvr: dict = {}
    for c in chans:
        by_nvr.setdefault(c.nvr_id, []).append(c)
    return [_nvr_out(n, by_nvr.get(n.id, [])) for n in nvrs]


@router.post("/nvrs", response_model=NvrOut, status_code=201)
async def create_nvr(body: NvrIn, db: AsyncSession = Depends(get_db), _=_PERM):
    if await db.get(EocortexServer, body.server_id) is None:
        raise HTTPException(status_code=404, detail="server not found")
    n = EocortexNvr(**body.model_dump())
    db.add(n)
    await db.commit()
    await db.refresh(n)
    return _nvr_out(n)


@router.put("/nvrs/{nid}", response_model=NvrOut)
async def update_nvr(nid: uuid.UUID, body: NvrIn, db: AsyncSession = Depends(get_db), _=_PERM):
    n = await db.get(EocortexNvr, nid)
    if n is None:
        raise HTTPException(status_code=404, detail="NVR not found")
    for k, v in body.model_dump().items():
        if k == "password" and (v is None or v == ""):
            continue
        setattr(n, k, v)
    await db.commit()
    await db.refresh(n)
    return _nvr_out(n)


@router.delete("/nvrs/{nid}", status_code=204)
async def delete_nvr(nid: uuid.UUID, db: AsyncSession = Depends(get_db), _=_PERM):
    n = await db.get(EocortexNvr, nid)
    if n is not None:
        await db.delete(n)  # channels cascade
        await db.commit()


# ══ Channel CRUD ══
@router.post("/channels", response_model=ChannelOut, status_code=201)
async def create_channel(body: ChannelIn, db: AsyncSession = Depends(get_db), _=_PERM):
    if await db.get(EocortexNvr, body.nvr_id) is None:
        raise HTTPException(status_code=404, detail="NVR not found")
    c = EocortexChannel(**body.model_dump())
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return _chan_out(c)


@router.put("/channels/{cid}", response_model=ChannelOut)
async def update_channel(cid: uuid.UUID, body: ChannelIn, db: AsyncSession = Depends(get_db), _=_PERM):
    c = await db.get(EocortexChannel, cid)
    if c is None:
        raise HTTPException(status_code=404, detail="channel not found")
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    await db.commit()
    await db.refresh(c)
    return _chan_out(c)


@router.delete("/channels/{cid}", status_code=204)
async def delete_channel(cid: uuid.UUID, db: AsyncSession = Depends(get_db), _=_PERM):
    c = await db.get(EocortexChannel, cid)
    if c is not None:
        await db.delete(c)
        await db.commit()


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
