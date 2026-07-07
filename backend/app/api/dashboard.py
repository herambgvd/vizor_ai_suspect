"""Suspect-Search dashboard rollup — the authenticated home view's data source.

A single ``GET /suspect/summary`` returns everything the operations overview needs:
headline totals (persons / accessories indexed), an hourly detection timeline, the
dominant garment/object colour distribution, a per-camera breakdown, and the most
recent sightings. All scoped to a rolling ``since_hours`` window (default 24h).

Counts + timeline + per-camera run as SQL aggregates (column-only, cheap); the colour
distribution reads the ``attributes`` JSON over a bounded recent window in Python.
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.auth.deps import require_permission
from edge.core.logging import get_logger
from edge.core.storage import get_storage
from edge.db.base import get_db

from ..domain.models import Camera, Detection
from ..domain.permissions import SusPerm
from .search import _item

log = get_logger("suspect.dashboard")

router = APIRouter(prefix="/suspect", tags=["suspect-search"])

OBJECT_TYPES = ("person", "bag", "suitcase")
_COLOR_SCAN_LIMIT = 4000   # rows scanned for the colour distribution
_RECENT_LIMIT = 8          # most-recent sightings surfaced on the dashboard


def _rep_color(object_type: str, attrs: dict) -> tuple[str | None, str | None]:
    """Representative (name, hex) for a detection: a person's top-wear garment colour
    (most identifying), else the object's dominant colour."""
    if object_type == "person":
        name = attrs.get("top_name") or attrs.get("dominant_name")
        hexv = attrs.get("top_hex") or attrs.get("dominant_hex")
    else:
        name = attrs.get("color_name")
        hexv = attrs.get("dominant_hex")
    return name, hexv


@router.get("/summary")
async def summary(
    since_hours: int = Query(24, ge=1, le=168),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_permission(SusPerm.DETECTION_READ)),
) -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    since = now - dt.timedelta(hours=since_hours)

    # ── Totals by object type ────────────────────────────────────────────────
    by_type_rows = (await db.execute(
        select(Detection.object_type, func.count())
        .where(Detection.triggered_at >= since)
        .group_by(Detection.object_type)
    )).all()
    by_type = {ot: int(n) for ot, n in by_type_rows}
    totals = {
        "detections": sum(by_type.values()),
        "person": by_type.get("person", 0),
        "bag": by_type.get("bag", 0),
        "suitcase": by_type.get("suitcase", 0),
    }
    totals["accessories"] = totals["bag"] + totals["suitcase"]

    # ── Hourly timeline (continuous, zero-filled) ────────────────────────────
    tl_rows = (await db.execute(
        select(
            func.date_trunc("hour", Detection.triggered_at).label("hour"),
            Detection.object_type,
            func.count(),
        )
        .where(Detection.triggered_at >= since)
        .group_by("hour", Detection.object_type)
    )).all()
    tl: dict[str, dict] = {}
    for hour, ot, n in tl_rows:
        h = hour.astimezone(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
        key = h.isoformat()
        b = tl.setdefault(key, {"hour": key, "person": 0, "bag": 0, "suitcase": 0, "total": 0})
        b[ot] = b.get(ot, 0) + int(n)
        b["total"] += int(n)
    cur = since.replace(minute=0, second=0, microsecond=0)
    top_hour = now.replace(minute=0, second=0, microsecond=0)
    timeline = []
    while cur <= top_hour:
        key = cur.isoformat()
        timeline.append(tl.get(key, {"hour": key, "person": 0, "bag": 0, "suitcase": 0, "total": 0}))
        cur += dt.timedelta(hours=1)

    # ── Per-camera breakdown ─────────────────────────────────────────────────
    cam_rows = (await db.execute(
        select(
            Detection.camera_id,
            Detection.camera_name,
            Detection.object_type,
            func.count(),
            func.max(Detection.triggered_at),
        )
        .where(Detection.triggered_at >= since)
        .group_by(Detection.camera_id, Detection.camera_name, Detection.object_type)
    )).all()
    cams: dict[str, dict] = {}
    for cid, cname, ot, n, last_at in cam_rows:
        key = str(cid)
        c = cams.setdefault(key, {
            "camera_id": key, "camera_name": cname,
            "person": 0, "bag": 0, "suitcase": 0, "total": 0, "last_at": None,
        })
        c[ot] = c.get(ot, 0) + int(n)
        c["total"] += int(n)
        iso = last_at.isoformat() if last_at else None
        if iso and (c["last_at"] is None or iso > c["last_at"]):
            c["last_at"] = iso
    # Enrich with live status from the camera table (include cameras with 0 detections).
    all_cams = (await db.execute(select(Camera))).scalars().all()
    for cam in all_cams:
        key = str(cam.id)
        c = cams.setdefault(key, {
            "camera_id": key, "camera_name": cam.name,
            "person": 0, "bag": 0, "suitcase": 0, "total": 0, "last_at": None,
        })
        c["status"] = cam.status
        c["index_enabled"] = bool(cam.index_enabled)
        c["camera_name"] = cam.name
    cameras = sorted(cams.values(), key=lambda c: (-c["total"], c["camera_name"] or ""))

    # ── Colour distribution (top garment/object colours) ─────────────────────
    color_rows = (await db.execute(
        select(Detection.object_type, Detection.attributes)
        .where(Detection.triggered_at >= since)
        .order_by(Detection.triggered_at.desc())
        .limit(_COLOR_SCAN_LIMIT)
    )).all()
    color_agg: dict[str, dict] = {}
    for ot, attrs in color_rows:
        name, hexv = _rep_color(ot, attrs or {})
        if not name:
            continue
        a = color_agg.setdefault(name, {"name": name, "hex": hexv, "count": 0})
        a["count"] += 1
        if not a["hex"] and hexv:
            a["hex"] = hexv
    colors = sorted(color_agg.values(), key=lambda c: -c["count"])[:8]

    # ── Recent sightings ─────────────────────────────────────────────────────
    recent_rows = (await db.execute(
        select(Detection).order_by(Detection.triggered_at.desc()).limit(_RECENT_LIMIT)
    )).scalars().all()
    storage = get_storage()
    recent = [await _item(r, storage) for r in recent_rows]

    return {
        "since_hours": since_hours,
        "totals": totals,
        "timeline": timeline,
        "colors": colors,
        "cameras": cameras,
        "recent": recent,
    }
