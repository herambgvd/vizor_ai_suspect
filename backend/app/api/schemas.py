"""Pydantic request/response schemas for the Suspect-Search domain API."""

from __future__ import annotations

import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict


# --- cameras -----------------------------------------------------------------
class CameraCreate(BaseModel):
    name: str
    rtsp_url: str
    location: str | None = None
    zone: str | None = None
    enabled: bool = True
    hw_accel: str = "none"


class CameraUpdate(BaseModel):
    name: str | None = None
    rtsp_url: str | None = None
    location: str | None = None
    zone: str | None = None
    enabled: bool | None = None
    hw_accel: str | None = None


class CameraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    rtsp_url: str
    location: str | None
    zone: str | None
    enabled: bool
    hw_accel: str
    status: str
    last_seen_at: dt.datetime | None
    last_error: str | None
    snapshot_url: str | None = None
    created_at: dt.datetime
    updated_at: dt.datetime


# --- search results ----------------------------------------------------------
class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    result_id: str = ""
    camera_id: uuid.UUID | None
    camera_name: str | None
    object_type: str
    timestamp: dt.datetime
    confidence: float | None
    top_type: str | None
    top_hex: str | None
    bottom_type: str | None
    bottom_hex: str | None
    dominant_hex: str | None
    gender: str | None
    age_band: str | None
    accessories: list
    thumbnail_url: str | None = None


class SearchResponse(BaseModel):
    items: list[ResultOut]
    total: int
    engine: str = "attribute_filter_v1"


# --- jobs --------------------------------------------------------------------
class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    job_id: str = ""
    job_type: str
    status: str
    progress: float
    message: str | None
    created_at: dt.datetime


# --- settings ----------------------------------------------------------------
class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    public_dashboard_enabled: bool
    ingest_api_enabled: bool
    ingest_api_key: str | None


class SettingsUpdate(BaseModel):
    public_dashboard_enabled: bool | None = None
    ingest_api_enabled: bool | None = None
