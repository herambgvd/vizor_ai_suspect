"""Suspect-Search feature settings (singleton)."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from edge.auth.deps import require_permission
from edge.db.base import get_db

from ..domain.models import SuspectSettings
from ..domain.permissions import SuspectPerm
from .schemas import SettingsOut, SettingsUpdate

router = APIRouter(prefix="/suspect/settings", tags=["suspect-settings"])


async def _row(db: AsyncSession) -> SuspectSettings:
    row = (await db.execute(select(SuspectSettings).where(SuspectSettings.id == "singleton"))).scalar_one_or_none()
    if row is None:
        row = SuspectSettings(id="singleton")
        db.add(row)
        await db.commit()
        await db.refresh(row)
    return row


@router.get("", response_model=SettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.SETTINGS_MANAGE))):
    return SettingsOut.model_validate(await _row(db))


@router.put("", response_model=SettingsOut)
async def update_settings(data: SettingsUpdate, db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.SETTINGS_MANAGE))):
    row = await _row(db)
    for k, v in data.model_dump(exclude_none=True).items():
        setattr(row, k, v)
    await db.commit()
    await db.refresh(row)
    return SettingsOut.model_validate(row)


@router.post("/ingest-key/rotate", response_model=SettingsOut)
async def rotate_key(db: AsyncSession = Depends(get_db), _=Depends(require_permission(SuspectPerm.SETTINGS_MANAGE))):
    row = await _row(db)
    row.ingest_api_key = "ssk_" + secrets.token_urlsafe(24)
    await db.commit()
    await db.refresh(row)
    return SettingsOut.model_validate(row)
