"""FRS Events API — ingest (from the Eocortex gateway) + card-grid list.

Ingest (`POST /api/v1/ai/event/insert`) is UNAUTHENTICATED at the app layer: the
gateway posts over mTLS and there is no bearer token. Protect it at the edge (Caddy
mTLS / network) in production. The list endpoint (browser) is permission-gated.
"""

from __future__ import annotations

import uuid

import asyncio
import json

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.auth.deps import require_permission
from edge.auth.security import decode_token
from edge.core.errors import UnauthorizedError
from edge.core.logging import get_logger
from edge.core.storage import get_storage
from edge.db.base import get_db

from ..domain.permissions import SusPerm
from .models import FrsEvent
from .schemas import FrsEventOut
from .service import delete_events, ingest_event

log = get_logger("frs_events.api")

# ── Ingest — the Eocortex gateway target (no app auth; mTLS/network at the edge) ──
ingest_router = APIRouter(prefix="/ai/event", tags=["frs-ingest"])


@ingest_router.post("/insert")
async def insert_event(payload: dict = Body(...), db: AsyncSession = Depends(get_db)):
    """Accepts the gateway envelope {"face_recognition": {...}} (or a bare event)."""
    fr = payload.get("face_recognition") if isinstance(payload, dict) and "face_recognition" in payload else payload
    ev, created = await ingest_event(db, fr)
    if ev is None:
        return {"ok": False, "error": "unparseable event"}
    return {"ok": True, "event_id": ev.event_id, "created": created}


# ── Browser API — the FRS Events card grid ──
frs_router = APIRouter(prefix="/frs/events", tags=["frs-events"])


async def _out(e: FrsEvent) -> FrsEventOut:
    o = FrsEventOut.model_validate(e)
    if e.crop_key:
        o.crop_url = await get_storage().url(e.crop_key)
    return o


@frs_router.get("")
async def list_events(
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.CAMERA_READ)),
    limit: int = Query(100, le=200),
    offset: int = Query(0, ge=0),
    camera: str | None = Query(None),
    person_id: str | None = Query(None),
    with_image: bool = Query(True),
):
    """Paginated FRS events (newest first). Returns ``{items, total, limit, offset}``.

    ``with_image`` (default true) hides events whose face crop never stored (e.g. an
    Eocortex event that arrived without ImageBytes) — those render as blank cards, so
    by default they're excluded from BOTH the count and the page for a clean grid.
    Pass ``with_image=false`` to see every event including image-less ones.
    """
    filt = []
    if with_image:
        filt.append(FrsEvent.crop_key.isnot(None))
    if camera:
        filt.append(FrsEvent.camera_name == camera)
    if person_id:
        filt.append(FrsEvent.person_id == person_id)
    total = (await db.execute(select(func.count(FrsEvent.id)).where(*filt))).scalar() or 0
    q = (
        select(FrsEvent)
        .where(*filt)
        .order_by(FrsEvent.occurred_at.desc().nullslast(), FrsEvent.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await db.execute(q)).scalars().all()
    return {"items": [await _out(e) for e in rows], "total": total, "limit": limit, "offset": offset}


@frs_router.post("/delete")
async def bulk_delete_events(
    payload: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.CAMERA_MANAGE)),
):
    """Delete many events at once — body ``{"ids": [...]}`` or ``{"all": true}``."""
    removed = await delete_events(db, payload.get("ids") or [], all_events=bool(payload.get("all")))
    return {"deleted": removed}


@frs_router.delete("/{event_row_id}")
async def delete_event(
    event_row_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.CAMERA_MANAGE)),
):
    removed = await delete_events(db, [event_row_id])
    if not removed:
        raise HTTPException(status_code=404, detail="event not found")
    return {"deleted": removed}


@frs_router.get("/{event_row_id}/similar")
async def similar_events(
    event_row_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.CAMERA_READ)),
    threshold: float = Query(0.55, ge=0.0, le=1.0),  # arcface cosine: same-person high, tune per data quality
    limit: int = Query(50, ge=1, le=200),
):
    """Face-similarity search: from one FRS event, pull ALL events of the same
    person (cross-camera / cross-time) via the Phase-B Qdrant index, plus a
    movement trajectory ordered by time.

    Returns ``{"query", "matches", "trajectory"}``. Degrades gracefully to empty
    matches (with a ``note``) when the face is not yet embedded or the Phase-B
    index module is unavailable, so the endpoint never hard-fails on those.
    """
    query_ev = await db.get(FrsEvent, event_row_id)
    if query_ev is None:
        raise HTTPException(status_code=404, detail="event not found")

    query_out = await _out(query_ev)
    empty = {"query": query_out, "matches": [], "trajectory": []}

    # Lazily import the Phase-B index so a missing module never breaks app import.
    try:
        from .index import get_face_vector, search_faces
    except Exception:  # pragma: no cover - Phase B not present
        log.warning("frs_events index module unavailable; returning empty similar set")
        return {**empty, "note": "index unavailable"}

    vec = get_face_vector(str(event_row_id))
    if not vec:
        return {**empty, "note": "not indexed yet"}

    hits = search_faces(vec, limit, threshold)

    # Map every hit id back to a FrsEvent row in one query.
    by_id: dict[str, tuple[float, FrsEvent]] = {}
    ids: list[uuid.UUID] = []
    for h in hits:
        try:
            hid = uuid.UUID(str(h.get("id")))
        except (ValueError, TypeError):
            continue
        ids.append(hid)
    rows: list[FrsEvent] = []
    if ids:
        rows = (await db.execute(select(FrsEvent).where(FrsEvent.id.in_(ids)))).scalars().all()
    row_by_id = {str(r.id): r for r in rows}

    # Build matches in hit order (score desc from Qdrant), excluding the query event.
    matches = []
    for h in hits:
        hid = str(h.get("id"))
        if hid == str(event_row_id):
            continue
        row = row_by_id.get(hid)
        if row is None:
            continue
        m = (await _out(row)).model_dump()
        m["score"] = float(h.get("score") or 0.0)
        matches.append(m)

    # Trajectory: every matched event plus the query, sorted by time ascending.
    traj_rows = [query_ev] + [row_by_id[str(m["id"])] for m in matches]
    traj_rows.sort(key=lambda e: (e.occurred_at is None, e.occurred_at))
    trajectory = [{"camera_name": e.camera_name, "occurred_at": e.occurred_at} for e in traj_rows]

    return {"query": query_out, "matches": matches, "trajectory": trajectory}


@frs_router.post("/search-by-photo")
async def search_by_photo(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.CAMERA_READ)),
    threshold: float = Query(0.55, ge=0.0, le=1.0),
    limit: int = Query(50, ge=1, le=200),
):
    """Upload a face photo → embed it → find ALL events of that person (+trajectory).

    Like ``/similar`` but the query is an uploaded image instead of an existing event.
    Returns ``{"matches", "trajectory"}`` (no ``query`` event). Degrades gracefully
    when no face is found in the upload or the index is unavailable.
    """
    raw = await file.read()
    try:
        from .embedder import embed_face
        from .index import search_faces
    except Exception:  # pragma: no cover - Phase B not present
        return {"matches": [], "trajectory": [], "note": "index unavailable"}

    vec = await run_in_threadpool(embed_face, raw)
    if not vec:
        return {"matches": [], "trajectory": [], "note": "no face detected in the uploaded photo"}

    hits = search_faces(vec, limit, threshold)
    ids: list[uuid.UUID] = []
    for h in hits:
        try:
            ids.append(uuid.UUID(str(h.get("id"))))
        except (ValueError, TypeError):
            continue
    rows = (await db.execute(select(FrsEvent).where(FrsEvent.id.in_(ids)))).scalars().all() if ids else []
    row_by_id = {str(r.id): r for r in rows}

    matches = []
    for h in hits:
        row = row_by_id.get(str(h.get("id")))
        if row is None:
            continue
        m = (await _out(row)).model_dump()
        m["score"] = float(h.get("score") or 0.0)
        matches.append(m)

    traj_rows = [row_by_id[str(m["id"])] for m in matches]
    traj_rows.sort(key=lambda e: (e.occurred_at is None, e.occurred_at))
    trajectory = [{"camera_name": e.camera_name, "occurred_at": e.occurred_at} for e in traj_rows]
    return {"matches": matches, "trajectory": trajectory}


@frs_router.get("/stream")
async def events_stream(request: Request, token: str = Query(...)):
    """SSE stream of new FRS events (real-time — replaces polling for live pop-ups).

    EventSource can't send an Authorization header, so the access token comes as
    ``?token=<access>`` (same transport as the FRS live stream). Each connection
    drains its own bus queue; a ``: keepalive`` comment every ~15s keeps proxies open.
    """
    try:
        decode_token(token)  # verifies HS256 signature + expiry
    except Exception as exc:
        raise UnauthorizedError("invalid or expired token") from exc

    from . import bus

    # A pump task owns the Redis pub/sub generator (cross-process) and drains it into
    # a bounded queue; the SSE loop races the QUEUE for keepalive so a 15s timeout
    # never cancels — and thus never corrupts — the underlying pub/sub connection.
    q: asyncio.Queue = asyncio.Queue(maxsize=100)

    async def _pump():
        try:
            async for item in bus.subscribe():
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
