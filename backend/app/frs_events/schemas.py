from __future__ import annotations

import datetime
import uuid

from pydantic import BaseModel


class FrsEventOut(BaseModel):
    id: uuid.UUID
    event_id: str
    person_id: str | None = None
    name: str | None = None
    confidence: float | None = None
    match_lists: list = []
    camera_name: str | None = None
    occurred_at: datetime.datetime | None = None
    age: int | None = None
    gender: str | None = None
    emotion: str | None = None
    crop_url: str | None = None
    indexed: bool = False

    class Config:
        from_attributes = True
