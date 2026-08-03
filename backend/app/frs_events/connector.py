"""Eocortex connector — live face-event listener, stitched INTO the backend.

Replaces the standalone gateway script: a long-lived worker that subscribes to the
Eocortex VMS event stream, filters ``Face recognized`` events (optionally by channel),
transforms them to our event shape and ingests them DIRECTLY (in-process — no HTTP
round-trip, no mTLS). Ingest then does the crop store + embedding + SSE pop-up.

Hardened vs the PoC gateway: auto-reconnect with exponential backoff, a read timeout
of None (idle streams don't kill it), a bounded reassembly buffer, and per-event error
isolation. Config via env; DISABLED by default so dev (no Eocortex) just idles.

Run:  python -m app.frs_events.connector
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid

from edge.core.logging import get_logger
from edge.db.base import get_sessionmaker

from .service import ingest_event

log = get_logger("frs_events.eocortex")

_MAX_BUFFER = 5_000_000  # safety cap on the JSON reassembly buffer


def _cfg() -> dict:
    return {
        "enabled": os.getenv("EOCORTEX_ENABLED", "0") == "1",
        "host": os.getenv("EOCORTEX_HOST", "127.0.0.1"),
        "port": os.getenv("EOCORTEX_PORT", "8080"),
        "login": os.getenv("EOCORTEX_LOGIN", "root"),
        "password": os.getenv("EOCORTEX_PASSWORD", ""),
        "channel_id": os.getenv("EOCORTEX_CHANNEL_ID", "").strip(),  # blank = all channels
        "gvd_vms_urid": os.getenv("GVD_VMS_URID", ""),
    }


def _stable_event_id(raw: dict, channel_id) -> str:
    """A stable id so re-delivery is idempotent, but distinct recognitions differ.

    Prefer an Eocortex-provided id; else compose from channel + face + timestamp.
    """
    eid = raw.get("EventId") or raw.get("Id")
    if eid:
        return f"eoc-{eid}"
    parts = [str(channel_id or raw.get("ChannelId") or "?"), str(raw.get("FaceId") or "?"), str(raw.get("Timestamp") or "?")]
    return "eoc-" + re.sub(r"[^A-Za-z0-9_.-]+", "", "-".join(parts)) or f"eoc-{uuid.uuid4()}"


def transform(raw: dict, gvd_vms_urid: str) -> dict:
    """Eocortex raw ``Face recognized`` event → our ``face_recognition`` inner dict.

    Mirrors the gateway's transform_payload; ingest_event's defensive parsers handle
    the Timestamp (dd.mm.yyyy HH:MM:SS) + additional_data_list.
    """
    sim = raw.get("Similarity")
    try:
        confidence = float(sim) * 100 if sim is not None else 100.0
    except (TypeError, ValueError):
        confidence = 100.0
    name = f"{raw.get('firstName', '') or ''} {raw.get('lastName', '') or ''}".strip() or (raw.get("FaceName") or "Unknown")
    groups = raw.get("groups") or ""
    return {
        "event_id": _stable_event_id(raw, raw.get("ChannelId")),
        "event_type": "FRS",
        "timestamp": raw.get("Timestamp"),
        "person_data": {
            "person_id": raw.get("FaceId"),
            "name": name,
            "confidence": confidence,
            "match_lists": [g.strip() for g in groups.split(",") if g.strip()] if groups else [],
        },
        "camera_data": {"gvd_vms_urid": gvd_vms_urid, "camera_name": raw.get("ChannelName")},
        "crop_view_image_data": {"encoded_image": raw.get("ImageBytes")},
        "additional_data_list": [
            f"age_estimation: {raw.get('Age')}",
            f"gender: {raw.get('Gender')}",
            f"emotion: {raw.get('Emotion')}",
        ],
    }


async def handle_raw(text: str, cfg: dict) -> None:
    """Parse one raw JSON message; ingest if it's a matching face-recognition event."""
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        return
    if not isinstance(raw, dict) or raw.get("EventDescription") != "Face recognized":
        return
    if cfg["channel_id"] and str(raw.get("ChannelId")) != cfg["channel_id"]:
        return
    fr = transform(raw, cfg["gvd_vms_urid"])
    try:
        async with get_sessionmaker()() as db:
            ev, created = await ingest_event(db, fr)
        if created:
            log.info("eocortex ingested face=%s cam=%s event=%s", raw.get("FaceId"), raw.get("ChannelName"), ev.event_id if ev else "?")
    except Exception as exc:  # noqa: BLE001 — one bad event must not drop the stream
        log.warning("eocortex ingest failed face=%s err=%s", raw.get("FaceId"), exc)


async def _listen_once(cfg: dict) -> None:
    """One connection to the Eocortex stream — reads until it drops (then caller retries)."""
    import httpx

    url = f"http://{cfg['host']}:{cfg['port']}/event?login={cfg['login']}&password={cfg['password']}"
    log.info("eocortex connecting host=%s:%s login=%s channel=%s", cfg["host"], cfg["port"], cfg["login"], cfg["channel_id"] or "ALL")
    timeout = httpx.Timeout(connect=15.0, read=None, write=15.0, pool=None)  # read=None: idle streams stay open
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("GET", url, headers={"Accept": "text/event-stream", "Connection": "keep-alive"}) as resp:
            resp.raise_for_status()
            log.info("eocortex stream connected")
            buffer = ""
            async for line in resp.aiter_lines():
                data = (line or "").strip().lstrip("﻿")
                if data.startswith("data:"):  # tolerate SSE-style framing
                    data = data[5:].strip()
                if not data:
                    continue
                if data.startswith("{") and data.endswith("}"):
                    await handle_raw(data, cfg)
                    buffer = ""
                else:
                    buffer += data
                    if buffer.startswith("{") and buffer.endswith("}"):
                        await handle_raw(buffer, cfg)
                        buffer = ""
                    elif len(buffer) > _MAX_BUFFER:
                        log.warning("eocortex reassembly buffer overflow — resetting")
                        buffer = ""


async def run() -> None:
    cfg = _cfg()
    if not cfg["enabled"]:
        log.info("eocortex connector DISABLED (set EOCORTEX_ENABLED=1 + host/creds to enable). Idling.")
        while True:
            await asyncio.sleep(3600)
    backoff = 2
    while True:
        try:
            await _listen_once(cfg)
            backoff = 2  # a clean end-of-stream → reconnect promptly
            log.info("eocortex stream ended — reconnecting")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("eocortex stream error: %s — reconnecting in %ss", exc, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
