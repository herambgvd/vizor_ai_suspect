"""Suspect-Search — synchronous attribute + colour search over indexed detections.

Search and find-similar return results directly (no polling). The worker indexes
sightings live, so the archive is always current; ``/jobs/index`` is a lightweight
status endpoint (it reports how many rows already exist in the requested scope).

Filtering that maps to real columns (object_type, camera, time, confidence) runs in
SQL; the appearance filters (garment type, accessories) and colour matching live in
the ``attributes`` / ``color_vec`` JSON, so they are applied in Python over the
candidate rows. When a reference image is uploaded we run the same detector + clothes
parser on it and RANK the candidates by colour-feature similarity to the reference.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid

from fastapi import APIRouter, Depends, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.auth.deps import require_permission
from edge.core.errors import NotFoundError
from edge.core.logging import get_logger
from edge.core.storage import get_storage
from edge.db.base import get_db

from ..detection import color as colormod
from ..domain.models import Detection
from ..domain.permissions import SusPerm

log = get_logger("suspect.search")

router = APIRouter(prefix="/suspect", tags=["suspect-search"])

# Candidate pool pulled from SQL before the in-Python appearance/colour pass, and the
# max results handed back to the UI.
_CANDIDATE_LIMIT = 800
_RESULT_LIMIT = 200

# Max per-garment Lab distance for a "find similar" match: BOTH top-wear and bottom-wear
# must be within this of the seed for a candidate to count as the same outfit. Lower =
# stricter (fewer, tighter matches); raise if lighting variation splits a real match.
_SIMILAR_THRESHOLD = float(os.getenv("SUS_SIMILAR_THRESHOLD", "32"))


def _csv(v: str | None) -> list[str]:
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def _parse_ts(s: str) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


async def _item(det: Detection, storage) -> dict:
    """Serialize a Detection into the flat result shape the frontend renders."""
    attrs = det.attributes or {}
    thumb = det.crop_key or det.snapshot_key
    snap = det.snapshot_key or det.crop_key
    ts = det.triggered_at.isoformat() if det.triggered_at else None
    return {
        "id": str(det.id),
        "object_type": det.object_type,
        "thumbnail_url": await storage.url(thumb) if thumb else None,
        "snapshot_url": await storage.url(snap) if snap else None,
        "camera_id": str(det.camera_id) if det.camera_id else None,
        "camera_name": det.camera_name,
        "timestamp": ts,
        "triggered_at": ts,
        "confidence": det.confidence,
        "top_type": attrs.get("top_type"),
        "top_hex": attrs.get("top_hex"),
        "bottom_type": attrs.get("bottom_type"),
        "bottom_hex": attrs.get("bottom_hex"),
        "dominant_hex": attrs.get("dominant_hex"),
        "accessories": attrs.get("accessories", []),
    }


async def _candidates(db, *, object_type, min_confidence, camera_ids,
                      start_time, end_time) -> list[Detection]:
    """SQL-level candidate fetch (columns only): object_type + camera + time + conf."""
    stmt = select(Detection).where(Detection.object_type == object_type)
    if camera_ids:
        try:
            stmt = stmt.where(Detection.camera_id.in_([uuid.UUID(c) for c in camera_ids]))
        except ValueError:
            pass
    start = _parse_ts(start_time)
    end = _parse_ts(end_time)
    if start:
        stmt = stmt.where(Detection.triggered_at >= start)
    if end:
        stmt = stmt.where(Detection.triggered_at <= end)
    if min_confidence:
        stmt = stmt.where(Detection.confidence >= float(min_confidence))
    stmt = stmt.order_by(Detection.triggered_at.desc()).limit(_CANDIDATE_LIMIT)
    return (await db.execute(stmt)).scalars().all()


def _appearance_ok(det: Detection, *, top_type, bottom_type, accessories,
                   top_rgb, bottom_rgb) -> bool:
    """In-Python appearance + colour gate over a detection's attributes/color_vec."""
    attrs = det.attributes or {}
    if top_type and top_type != "any" and attrs.get("top_type") != top_type:
        return False
    if bottom_type and bottom_type != "any" and attrs.get("bottom_type") != bottom_type:
        return False
    if accessories:
        have = set(attrs.get("accessories") or [])
        if not set(accessories).issubset(have):
            return False
    vec = det.color_vec or []
    if top_rgb:
        top_lab = vec[0:3] if len(vec) >= 3 else None
        if not colormod.colors_match(top_rgb, top_lab, attrs.get("top_name")):
            return False
    if bottom_rgb:
        bottom_lab = vec[3:6] if len(vec) >= 6 else None
        if not colormod.colors_match(bottom_rgb, bottom_lab, attrs.get("bottom_name")):
            return False
    return True


@router.post("/search")
async def search(
    reference: UploadFile | None = None,
    object_type: str = Form("person"),
    min_confidence: float = Form(0.0),
    camera_ids: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    top_type: str = Form("any"),
    bottom_type: str = Form("any"),
    top_rgb: str = Form(""),
    bottom_rgb: str = Form(""),
    accessories: str = Form(""),
    # gender / age_band may be sent by the UI — accepted and ignored (out of scope).
    gender: str = Form("any"),
    age_band: str = Form("any"),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.DETECTION_READ)),
) -> dict:
    rows = await _candidates(
        db, object_type=object_type, min_confidence=min_confidence,
        camera_ids=_csv(camera_ids), start_time=start_time, end_time=end_time,
    )
    acc = _csv(accessories)
    rows = [
        r for r in rows
        if _appearance_ok(r, top_type=top_type, bottom_type=bottom_type,
                          accessories=acc, top_rgb=top_rgb, bottom_rgb=bottom_rgb)
    ]

    # Reference image → extract its colour feature and rank candidates by similarity.
    ref_vec = None
    if reference is not None:
        try:
            data = await reference.read()
            from ..detection import analyze

            result = await run_in_threadpool(analyze.analyze_reference, data, object_type)
            if result:
                _ref_attrs, ref_vec = result
        except Exception as exc:  # noqa: BLE001 — reference is best-effort; fall back to filters
            log.warning("reference analysis failed err=%s", exc)
            ref_vec = None
    if ref_vec:
        rows.sort(key=lambda r: colormod.vec_distance(r.color_vec or [], ref_vec))

    rows = rows[:_RESULT_LIMIT]
    storage = get_storage()
    items = [await _item(r, storage) for r in rows]
    return {"items": items}


@router.post("/results/{detection_id}/search-similar")
async def search_similar(
    detection_id: uuid.UUID,
    object_type: str = Form("person"),
    min_confidence: float = Form(0.0),
    camera_ids: str = Form(""),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.DETECTION_READ)),
) -> dict:
    """Find detections visually/colour-nearest to detection {id} (same object type)."""
    seed = await db.get(Detection, detection_id)
    if seed is None:
        raise NotFoundError("detection not found")
    rows = await _candidates(
        db, object_type=seed.object_type, min_confidence=min_confidence,
        camera_ids=_csv(camera_ids), start_time="", end_time="",
    )
    seed_vec = seed.color_vec or []
    # "Find similar" must return only the SAME outfit, not the whole archive ranked by
    # closeness. So we FILTER to candidates whose top-wear AND bottom-wear both match
    # the seed's garment colours (within _SIMILAR_THRESHOLD Lab units), then rank those
    # by garment distance. Result: this person's other sightings + others dressed the
    # same, not every event.
    matches = [
        r for r in rows
        if r.id != detection_id and colormod.garment_match(r.color_vec or [], seed_vec, _SIMILAR_THRESHOLD)
    ]
    ranked = sorted(
        matches, key=lambda r: colormod.garment_distance(r.color_vec or [], seed_vec),
    )[:_RESULT_LIMIT]
    storage = get_storage()
    items = [await _item(r, storage) for r in ranked]
    return {"items": items}


@router.post("/jobs/index")
async def index_job(
    object_types: str = Form("person,bag"),
    camera_ids: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.DETECTION_READ)),
) -> dict:
    """Lightweight index status — the worker indexes live, so report the row count in scope.

    Returns ``{status, indexed, progress}``. Kept non-erroring and side-effect-free.
    """
    types = _csv(object_types) or ["person", "bag", "suitcase"]
    stmt = select(func.count()).select_from(Detection).where(Detection.object_type.in_(types))
    cams = _csv(camera_ids)
    if cams:
        try:
            stmt = stmt.where(Detection.camera_id.in_([uuid.UUID(c) for c in cams]))
        except ValueError:
            pass
    start = _parse_ts(start_time)
    end = _parse_ts(end_time)
    if start:
        stmt = stmt.where(Detection.triggered_at >= start)
    if end:
        stmt = stmt.where(Detection.triggered_at <= end)
    indexed = int(await db.scalar(stmt) or 0)
    return {"status": "ok", "indexed": indexed, "progress": 1.0,
            "message": f"{indexed} detections indexed in range"}
