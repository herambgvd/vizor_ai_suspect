"""Pydantic request/response schemas for the Suspect-Search domain API."""

from __future__ import annotations

import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, Field


# --------------------------------------------------------------------------- cameras
class CameraCreate(BaseModel):
    name: str
    rtsp_url: str
    location: str | None = None
    zone: str | None = None
    enabled: bool = True
    index_enabled: bool = True
    person_conf: float = Field(0.4, ge=0.1, le=0.95)
    fps: int = Field(10, ge=1, le=15)
    hw_accel: str = "none"             # none | nvdec
    analyze_width: int = Field(0, ge=0, le=3840)   # 0 = native; else downscale cap
    roi: list = []                     # polygon(s) [[x,y],..] in 0..1; empty = whole frame


class CameraUpdate(BaseModel):
    name: str | None = None
    rtsp_url: str | None = None
    location: str | None = None
    zone: str | None = None
    enabled: bool | None = None
    index_enabled: bool | None = None
    person_conf: float | None = Field(None, ge=0.1, le=0.95)
    fps: int | None = Field(None, ge=1, le=15)
    hw_accel: str | None = None
    analyze_width: int | None = Field(None, ge=0, le=3840)
    roi: list | None = None


class CameraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    rtsp_url: str
    location: str | None
    zone: str | None
    enabled: bool
    index_enabled: bool
    person_conf: float
    fps: int
    hw_accel: str
    analyze_width: int
    roi: list
    status: str
    last_seen_at: dt.datetime | None
    last_error: str | None
    # Computed / enriched by the router.
    snapshot_url: str | None = None
