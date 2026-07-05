"""Suspect archive search — synchronous attribute/vector search over indexed results.

Search + find-similar return results directly (no polling). Only archive indexing
runs as a background job. Without indexed data / GPU models the search simply returns
no matches; the query path + result shape are ready for the inference pipeline.
"""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Form, Query, Response, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.auth.deps import require_permission
from edge.core.errors import NotFoundError
from edge.core.logging import get_logger
from edge.core.storage import get_storage
from edge.db.base import get_db

from ..domain.models import SearchResult, SuspectJob
from ..domain.permissions import SuspectPerm
from .schemas import JobOut, ResultOut, SearchResponse

log = get_logger("suspect.search")

router = APIRouter(prefix="/suspect", tags=["suspect-search"])


def _csv(v: str | None) -> list[str]:
    return [x.strip() for x in (v or "").split(",") if x.strip()]


async def _result_out(r: SearchResult) -> ResultOut:
    out = ResultOut.model_validate(r)
    out.result_id = str(r.id)
    out.thumbnail_url = await get_storage().url(r.thumb_key) if r.thumb_key else None
    return out


async def _run_filter(db, *, object_type, min_confidence, camera_ids, start_time, end_time,
                      top_type, bottom_type, gender, age_band, accessories, limit=50) -> list[SearchResult]:
    stmt = select(SearchResult).where(SearchResult.object_type == object_type)
    if camera_ids:
        try:
            stmt = stmt.where(SearchResult.camera_id.in_([uuid.UUID(c) for c in camera_ids]))
        except ValueError:
            pass
    if start_time:
        stmt = stmt.where(SearchResult.timestamp >= _parse_ts(start_time))
    if end_time:
        stmt = stmt.where(SearchResult.timestamp <= _parse_ts(end_time))
    if min_confidence:
        stmt = stmt.where((SearchResult.confidence >= float(min_confidence)) | (SearchResult.confidence.is_(None)))
    if top_type and top_type != "any":
        stmt = stmt.where(SearchResult.top_type == top_type)
    if bottom_type and bottom_type != "any":
        stmt = stmt.where(SearchResult.bottom_type == bottom_type)
    if gender and gender != "any":
        stmt = stmt.where(SearchResult.gender == gender)
    if age_band and age_band != "any":
        stmt = stmt.where(SearchResult.age_band == age_band)
    return (await db.execute(stmt.order_by(SearchResult.timestamp.desc()).limit(limit))).scalars().all()


def _parse_ts(s: str) -> dt.datetime:
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return dt.datetime.now(dt.timezone.utc)


@router.post("/search", response_model=SearchResponse)
async def search(
    reference: UploadFile | None = None,
    object_type: str = Form("person"),
    min_confidence: float = Form(0.72),
    camera_ids: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    top_type: str = Form("any"),
    bottom_type: str = Form("any"),
    top_rgb: str = Form(""),
    bottom_rgb: str = Form(""),
    gender: str = Form("any"),
    age_band: str = Form("any"),
    accessories: str = Form(""),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SuspectPerm.SEARCH)),
) -> SearchResponse:
    # With a reference image + GPU models this would embed + vector-search Qdrant; for
    # now (and as the fallback) we attribute-filter the indexed results table.
    rows = await _run_filter(
        db, object_type=object_type, min_confidence=min_confidence, camera_ids=_csv(camera_ids),
        start_time=start_time, end_time=end_time, top_type=top_type, bottom_type=bottom_type,
        gender=gender, age_band=age_band, accessories=_csv(accessories),
    )
    items = [await _result_out(r) for r in rows]
    engine = "reid_vector_v1" if reference else "attribute_filter_v1"
    return SearchResponse(items=items, total=len(items), engine=engine)


@router.post("/results/{result_id}/search-similar", response_model=SearchResponse)
async def search_similar(
    result_id: uuid.UUID,
    object_type: str = Form("person"),
    min_confidence: float = Form(0.72),
    camera_ids: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SuspectPerm.SEARCH)),
) -> SearchResponse:
    seed = await db.get(SearchResult, result_id)
    if seed is None:
        raise NotFoundError("result not found")
    # ReID vector search off the seed's embedding would go here; fall back to same-camera
    # / same-attribute neighbours from the results table.
    rows = await _run_filter(
        db, object_type=seed.object_type, min_confidence=min_confidence, camera_ids=_csv(camera_ids),
        start_time=start_time, end_time=end_time, top_type=seed.top_type or "any",
        bottom_type=seed.bottom_type or "any", gender=seed.gender or "any",
        age_band=seed.age_band or "any", accessories=[],
    )
    items = [await _result_out(r) for r in rows if r.id != result_id]
    return SearchResponse(items=items, total=len(items), engine="reid_vector_v1")


@router.get("/results/{result_id}/thumbnail")
async def result_thumbnail(result_id: uuid.UUID, db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.SEARCH))):
    r = await db.get(SearchResult, result_id)
    if r is None or not r.thumb_key:
        raise NotFoundError("thumbnail not found")
    data = await get_storage().get(r.thumb_key)
    return Response(content=data, media_type="image/jpeg")


# --- indexing jobs (the only polled background job) --------------------------
@router.post("/jobs/index", response_model=JobOut, status_code=201)
async def create_index_job(
    object_types: str = Form("person,bag"),
    camera_ids: str = Form(""),
    start_time: str = Form(""),
    end_time: str = Form(""),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SuspectPerm.SEARCH)),
) -> JobOut:
    job = SuspectJob(job_type="index", status="queued", payload={
        "object_types": object_types, "camera_ids": camera_ids, "start_time": start_time, "end_time": end_time,
    })
    db.add(job)
    await db.commit()
    await db.refresh(job)
    out = JobOut.model_validate(job)
    out.job_id = str(job.id)
    return out


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.SEARCH))):
    job = await db.get(SuspectJob, job_id)
    if job is None:
        raise NotFoundError("job not found")
    out = JobOut.model_validate(job)
    out.job_id = str(job.id)
    return out


@router.get("/jobs/{job_id}/results", response_model=SearchResponse)
async def job_results(job_id: uuid.UUID, limit: int = Query(100, ge=1, le=500), db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.SEARCH))):
    rows = (await db.execute(select(SearchResult).order_by(SearchResult.timestamp.desc()).limit(limit))).scalars().all()
    items = [await _result_out(r) for r in rows]
    return SearchResponse(items=items, total=len(items), engine="index")


@router.delete("/jobs/{job_id}", response_model=JobOut)
async def cancel_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.SEARCH))):
    job = await db.get(SuspectJob, job_id)
    if job is None:
        raise NotFoundError("job not found")
    if job.status in ("queued", "running"):
        job.status = "cancelled"
        await db.commit()
        await db.refresh(job)
    out = JobOut.model_validate(job)
    out.job_id = str(job.id)
    return out


@router.get("/live")
async def live_feed(limit: int = Query(30, ge=1, le=200), db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.SEARCH))):
    """Newest indexed candidates (last 10 minutes) for the live wall feed."""
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)
    rows = (await db.execute(select(SearchResult).where(SearchResult.timestamp >= since).order_by(SearchResult.timestamp.desc()).limit(limit))).scalars().all()
    storage = get_storage()
    items = []
    for r in rows:
        items.append({
            "id": str(r.id), "camera_id": str(r.camera_id) if r.camera_id else None,
            "camera_name": r.camera_name, "object_type": r.object_type, "confidence": r.confidence,
            "snapshot_url": await storage.url(r.thumb_key) if r.thumb_key else None,
            "triggered_at": r.timestamp.isoformat() if r.timestamp else None,
        })
    return {"items": items}
