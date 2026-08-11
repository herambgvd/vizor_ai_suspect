"""FRS event ingest — defensive parsing so a malformed event never crashes ingest.

Idempotent on ``event_id``. Every field is optional/guarded; a bad crop or a bad
field is logged and skipped, the row still lands. Embedding is done later (Phase B),
out of the request path, so the gateway POST returns fast.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import uuid

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.core.logging import get_logger
from edge.core.storage import get_storage
from edge.db.base import get_sessionmaker

from . import index
from .embedder import embed_face
from .models import FrsEvent

log = get_logger("frs_events.ingest")

# Strong references to fire-and-forget embedding tasks so the event loop doesn't
# garbage-collect them mid-flight (asyncio only holds a weak ref to a task).
_bg_tasks: set[asyncio.Task] = set()


def _safe_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _safe_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _parse_additional(items) -> dict:
    """['age_estimation: 25', 'gender: male', 'emotion: happy'] -> {k: v}."""
    out: dict[str, str] = {}
    for it in items or []:
        if isinstance(it, str) and ":" in it:
            k, v = it.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _parse_ts(v):
    """Parse the gateway's ISO timestamp (…Z) or Eocortex's dd.mm.yyyy HH:MM:SS; else None."""
    if not isinstance(v, str) or not v.strip():
        return None
    s = v.strip()
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        pass
    try:
        naive = dt.datetime.strptime(s, "%d.%m.%Y %H:%M:%S")
        return naive.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


async def ingest_event(db: AsyncSession, fr: dict) -> tuple[FrsEvent | None, bool]:
    """Persist one face-recognition event. Returns (row, created)."""
    if not isinstance(fr, dict):
        return None, False
    event_id = str(fr.get("event_id") or uuid.uuid4())

    existing = (await db.execute(select(FrsEvent).where(FrsEvent.event_id == event_id))).scalar_one_or_none()
    if existing is not None:
        return existing, False  # idempotent — already ingested

    pd = fr.get("person_data") or {}
    cd = fr.get("camera_data") or {}
    img = fr.get("crop_view_image_data") or {}
    add = _parse_additional(fr.get("additional_data_list"))

    ev = FrsEvent(
        event_id=event_id,
        person_id=(pd.get("person_id") or None),
        name=(pd.get("name") or None),
        confidence=_safe_float(pd.get("confidence")),
        match_lists=pd.get("match_lists") if isinstance(pd.get("match_lists"), list) else [],
        camera_name=(cd.get("camera_name") or None),
        gvd_vms_urid=(cd.get("gvd_vms_urid") or None),
        occurred_at=_parse_ts(fr.get("timestamp")),
        age=_safe_int(add.get("age_estimation") or add.get("age")),
        gender=(add.get("gender") or None),
        emotion=(add.get("emotion") or None),
    )

    # Decode + store the cropped face (best-effort — a bad image must not drop the
    # event). Every skip/failure logs a DISTINCT reason so "no image from Eocortex"
    # is never confused with "storage write failed" (disk full / perms) when the
    # crop stops appearing in the UI.
    b64 = img.get("encoded_image")
    if not b64:
        log.warning("frs crop skipped event=%s: Eocortex payload has no image bytes (ImageBytes empty)", event_id)
    else:
        try:
            raw = base64.b64decode(b64, validate=False)
            if not raw:
                log.warning("frs crop skipped event=%s: image bytes decoded to empty", event_id)
            else:
                key = f"frs/events/{event_id}.jpg"
                await get_storage().put(key, raw, "image/jpeg")
                ev.crop_key = key
        except Exception as exc:  # noqa: BLE001
            log.warning("frs crop store FAILED event=%s err=%s (storage full / perms?)", event_id, exc)

    db.add(ev)
    await db.commit()
    await db.refresh(ev)
    log.info("frs event ingested id=%s person=%s cam=%s", event_id, ev.person_id, ev.camera_name)

    # Real-time SSE fan-out — pop the new face on every connected client immediately
    # (no polling lag). Best-effort; a publish failure must not fail ingest.
    try:
        from . import bus

        crop_url = await get_storage().url(ev.crop_key) if ev.crop_key else None
        await bus.publish({
            "id": str(ev.id), "event_id": ev.event_id, "name": ev.name, "person_id": ev.person_id,
            "confidence": ev.confidence, "camera_name": ev.camera_name,
            "occurred_at": ev.occurred_at.isoformat() if ev.occurred_at else None,
            "age": ev.age, "gender": ev.gender, "emotion": ev.emotion, "crop_url": crop_url,
        })
    except Exception as exc:  # noqa: BLE001
        log.warning("frs sse publish failed event=%s err=%s", event_id, exc)

    # Phase B: embed the crop → Qdrant, OUT of the request path so the gateway
    # POST returns fast. Only when this is a NEW row that actually stored a crop.
    if ev.crop_key:
        task = asyncio.create_task(embed_and_index(ev.event_id))
        _bg_tasks.add(task)
        task.add_done_callback(_bg_tasks.discard)

    return ev, True


def _payload_for(row: FrsEvent) -> dict:
    """The Qdrant payload — a SHARED CONTRACT with the Investigate module (Phase C)."""
    return {
        "event_id": row.event_id,
        "person_id": row.person_id,
        "name": row.name,
        "camera_name": row.camera_name,
        "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
    }


async def embed_and_index(event_id: str) -> bool:
    """Embed one event's crop and index it in Qdrant. Runs on its OWN session.

    Loads the row by gateway ``event_id``, reads the crop bytes from storage,
    runs the (blocking) ArcFace embedder in a threadpool, upserts the vector into
    Qdrant keyed by ``str(row.id)``, and marks the row indexed. Best-effort — any
    failure is logged and leaves ``indexed=False`` so a later reindex retries.
    Returns True on success.
    """
    async with get_sessionmaker()() as db:
        row = (
            await db.execute(select(FrsEvent).where(FrsEvent.event_id == event_id))
        ).scalar_one_or_none()
        if row is None or not row.crop_key:
            return False
        crop_key = row.crop_key

        try:
            raw = await get_storage().get(crop_key)
            # S3Storage.get() returns bytes AS STORED — encrypted-at-rest for biometric
            # prefixes like ``frs/`` (only the /files route decrypts). Decrypt here so the
            # embedder sees a real JPEG. _dec is a no-op for non-encrypted keys.
            from edge.core.storage import _dec

            jpeg = _dec(crop_key, raw)
        except Exception as exc:  # noqa: BLE001
            log.warning("frs embed crop read failed event=%s err=%s", event_id, exc)
            return False

        vec = await run_in_threadpool(embed_face, jpeg)
        if not vec:
            log.warning("frs embed produced no vector event=%s", event_id)
            return False

        point_id = str(row.id)
        try:
            await run_in_threadpool(index.upsert_face, point_id, vec, _payload_for(row))
        except Exception as exc:  # noqa: BLE001
            log.warning("frs qdrant upsert failed event=%s err=%s", event_id, exc)
            return False

        row.indexed = True
        row.embedding_id = point_id
        await db.commit()
        log.info("frs event indexed id=%s point=%s", event_id, point_id)
        return True


async def delete_events(db: AsyncSession, ids: list[str] | None = None, *, all_events: bool = False) -> int:
    """Delete FRS events (by row-id list, or every event when ``all_events``) and
    clean up their Qdrant vectors + RustFS crops. Returns the number removed."""
    q = select(FrsEvent)
    if not all_events:
        if not ids:
            return 0
        q = q.where(FrsEvent.id.in_([uuid.UUID(str(i)) for i in ids]))
    rows = (await db.execute(q)).scalars().all()
    if not rows:
        return 0

    point_ids = [str(r.id) for r in rows]
    storage = get_storage()
    for r in rows:
        if r.crop_key:
            try:
                await storage.delete(r.crop_key)
            except Exception as exc:  # noqa: BLE001
                log.warning("frs crop delete skip key=%s err=%s", r.crop_key, exc)
    await run_in_threadpool(index.delete_faces, point_ids)

    await db.execute(sa_delete(FrsEvent).where(FrsEvent.id.in_([r.id for r in rows])))
    await db.commit()
    log.info("frs deleted %d events (all=%s)", len(rows), all_events)
    return len(rows)


async def reindex_all() -> dict:
    """Embed + index every row with ``indexed=False`` (backfill existing rows).

    Returns ``{"total", "ok", "failed"}``. Idempotent — already-indexed rows are
    skipped; a row that fails stays ``indexed=False`` for the next run.
    """
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(FrsEvent).where(FrsEvent.indexed.is_(False)).order_by(FrsEvent.created_at)
            )
        ).scalars().all()
        event_ids = [r.event_id for r in rows if r.crop_key]

    ok = 0
    for eid in event_ids:
        try:
            if await embed_and_index(eid):
                ok += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("frs reindex failed event=%s err=%s", eid, exc)
    total = len(event_ids)
    log.info("frs reindex_all total=%d ok=%d failed=%d", total, ok, total - ok)
    return {"total": total, "ok": ok, "failed": total - ok}
