"""Eocortex connector — MULTI-SERVER live listener, driven by the DB config.

The client has 3 Eocortex VMS servers, so we run ONE listener per enabled
``EocortexServer`` row. A reconcile loop starts / stops / restarts listeners as the
Settings UI edits config. Each listener subscribes to its VMS event stream, filters
``Face recognized`` (optional per-server channel), transforms + ingests in-process
(→ crop store + embedding + SSE pop-up), updates its server's status in the DB, and
logs to Redis for the live log console. Hardened: async httpx (read timeout None),
per-server reconnect with backoff, bounded reassembly buffer, per-event isolation.

Run:  python -m app.frs_events.connector
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import uuid

from sqlalchemy import select

from edge.core.logging import get_logger
from edge.db.base import get_sessionmaker

from . import eocortex_logs as logbus
from .models import EocortexChannel, EocortexNvr, EocortexServer
from .service import ingest_event

log = get_logger("frs_events.eocortex")

_MAX_BUFFER = 5_000_000
_RECONCILE_S = 8


def _stable_event_id(raw: dict, channel_id) -> str:
    # Eocortex's `EventId` is the event-RULE id — CONSTANT across every "Face
    # recognized" detection — so it must NOT be the idempotency key (using it collapses
    # all faces into one row). FaceId + a per-event timestamp (BinaryTimestamp is a
    # high-precision tick count) is unique per detection, yet still dedups genuine
    # re-deliveries of the same detection.
    parts = [
        str(raw.get("ChannelId") or channel_id or "?"),
        str(raw.get("FaceId") or "?"),
        str(raw.get("BinaryTimestamp") or raw.get("ZonedTimestamp") or raw.get("Timestamp") or "?"),
    ]
    key = re.sub(r"[^A-Za-z0-9_.-]+", "", "-".join(parts))
    return f"eoc-{key}" if key.strip("-.?") else f"eoc-{uuid.uuid4()}"


def transform(raw: dict, gvd_vms_urid: str, camera_name: str | None = None) -> dict:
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
        "camera_data": {"gvd_vms_urid": gvd_vms_urid, "camera_name": camera_name or raw.get("ChannelName")},
        "crop_view_image_data": {"encoded_image": raw.get("ImageBytes")},
        "additional_data_list": [
            f"age_estimation: {raw.get('Age')}",
            f"gender: {raw.get('Gender')}",
            f"emotion: {raw.get('Emotion')}",
        ],
    }


async def _emit(level: str, server_name: str, message: str) -> None:
    getattr(log, level if level in ("info", "warning", "error") else "info")("[%s] %s", server_name, message)
    await logbus.publish(level, server_name, message)


async def _set_status(server_id, status: str, error: str | None = None, bump: bool = False) -> None:
    try:
        async with get_sessionmaker()() as db:
            row = await db.get(EocortexServer, server_id)
            if row is None:
                return
            row.status = status
            if status == "connected":
                row.last_error = None
            elif error is not None:
                row.last_error = str(error)[:500]
            if bump:
                row.events_count = (row.events_count or 0) + 1
                row.last_event_at = dt.datetime.now(dt.timezone.utc)
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("eocortex status update failed: %s", exc)


class _Listener:
    """One reconnecting connection to a single Eocortex server."""

    def __init__(self, server: dict):
        self.s = server
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()

    async def _run(self) -> None:
        s = self.s
        # channel_id → {urid, name} for enabled channels that declare a channel_id.
        cmap = {
            str(c["channel_id"]): {"urid": c.get("gvd_vms_urid") or "", "name": c.get("channel_name")}
            for c in s.get("channels", [])
            if c.get("enabled") and (c.get("channel_id") or "").strip()
        }
        cfg = {"cmap": cmap, "has_channels": bool(cmap)}
        backoff = 2
        while not self._stop.is_set():
            try:
                await _set_status(s["id"], "connecting")
                await _emit("info", s["name"], f"connecting {s['ip']}:{s['port']} channels={len(cmap) or 'ALL'}")
                await self._listen_once(s, cfg)
                backoff = 2
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                msg = str(exc) or type(exc).__name__  # some httpx errors (ConnectTimeout) have empty str
                await _set_status(s["id"], "error", msg)
                await _emit("error", s["name"], f"stream error: {msg} — reconnecting in {backoff}s")
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 30)
        await _set_status(s["id"], "offline")
        await _emit("info", s["name"], "listener stopped")

    async def _handle(self, text: str, cfg: dict) -> None:
        try:
            raw = json.loads(text)
        except json.JSONDecodeError:
            return
        if not isinstance(raw, dict) or raw.get("EventDescription") != "Face recognized":
            return
        # Resolve the channel → gvd_vms_urid + camera name. If channels are configured
        # on this NVR, only ingest events whose ChannelId matches one of them.
        if cfg["has_channels"]:
            match = cfg["cmap"].get(str(raw.get("ChannelId")))
            if match is None:
                return
            urid, camera_name = match["urid"], match["name"]
        else:
            urid, camera_name = "", raw.get("ChannelName")
        # DIAGNOSTIC: if the expected image field is empty, surface every key of the
        # raw "Face recognized" event (long strings summarised as <Nb>) so we can see
        # whether Eocortex simply stopped sending the crop or moved it to another
        # field name. This is why crops show as blank in the UI despite events flowing.
        if not raw.get("ImageBytes"):
            _keys = {k: (f"<{len(v)}b>" if isinstance(v, str) and len(v) > 64 else v) for k, v in raw.items()}
            log.warning("frs NO ImageBytes face=%s cam=%s keys=%s", raw.get("FaceId"), raw.get("ChannelName"), _keys)
        fr = transform(raw, urid, camera_name)
        try:
            async with get_sessionmaker()() as db:
                ev, created = await ingest_event(db, fr)
            if created:
                await _set_status(self.s["id"], "connected", bump=True)
                await _emit("info", self.s["name"], f"ingested face={raw.get('FaceId')} name={fr['person_data']['name']} cam={raw.get('ChannelName')}")
        except Exception as exc:  # noqa: BLE001
            await _emit("warning", self.s["name"], f"ingest failed face={raw.get('FaceId')}: {exc}")

    async def _listen_once(self, s: dict, cfg: dict) -> None:
        import httpx

        url = f"http://{s['ip']}:{s['port']}/event?login={s['username']}&password={s.get('password') or ''}"
        timeout = httpx.Timeout(connect=15.0, read=None, write=15.0, pool=None)
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("GET", url, headers={"Accept": "text/event-stream", "Connection": "keep-alive"}) as resp:
                resp.raise_for_status()
                await _set_status(s["id"], "connected")
                await _emit("info", s["name"], "stream connected")
                buffer = ""
                async for line in resp.aiter_lines():
                    if self._stop.is_set():
                        break
                    data = (line or "").strip().lstrip("﻿")
                    if data.startswith("data:"):
                        data = data[5:].strip()
                    if not data:
                        continue
                    if data.startswith("{") and data.endswith("}"):
                        await self._handle(data, cfg)
                        buffer = ""
                    else:
                        buffer += data
                        if buffer.startswith("{") and buffer.endswith("}"):
                            await self._handle(buffer, cfg)
                            buffer = ""
                        elif len(buffer) > _MAX_BUFFER:
                            buffer = ""


def _sig(s: dict) -> str:
    return json.dumps(
        {"ip": s.get("ip"), "port": s.get("port"), "username": s.get("username"),
         "password": s.get("password"), "channels": s.get("channels")},
        sort_keys=True, default=str,
    )


async def _load_enabled() -> list[dict]:
    """Enabled Eocortex Servers (VMS), each with its channel map aggregated across
    its enabled NVRs (channel_id → gvd_vms_urid/name)."""
    async with get_sessionmaker()() as db:
        servers = (await db.execute(select(EocortexServer).where(EocortexServer.enabled.is_(True)))).scalars().all()
        nvrs = (await db.execute(select(EocortexNvr))).scalars().all()
        chans = (await db.execute(select(EocortexChannel))).scalars().all()
        nvr_server = {n.id: n.server_id for n in nvrs}
        nvr_enabled = {n.id: n.enabled for n in nvrs}
        by_server: dict = {}
        for c in chans:
            sid = nvr_server.get(c.nvr_id)
            if sid is None or not nvr_enabled.get(c.nvr_id, False):
                continue
            by_server.setdefault(sid, []).append(
                {"channel_id": c.channel_id, "gvd_vms_urid": c.gvd_vms_urid,
                 "channel_name": c.channel_name, "enabled": c.enabled}
            )
        return [
            {"id": r.id, "name": r.name, "ip": r.ip, "port": r.port, "username": r.username,
             "password": r.password, "channels": by_server.get(r.id, [])}
            for r in servers
        ]


async def run() -> None:
    log.info("eocortex connector started (DB-driven, multi-server)")
    await logbus.publish("info", "connector", "connector started — watching for enabled servers")
    listeners: dict = {}  # server_id -> (sig, _Listener)
    while True:
        try:
            servers = await _load_enabled()
        except Exception as exc:  # noqa: BLE001
            log.warning("eocortex load servers failed: %s", exc)
            await asyncio.sleep(_RECONCILE_S)
            continue
        seen = set()
        for s in servers:
            seen.add(s["id"])
            sig = _sig(s)
            cur = listeners.get(s["id"])
            if cur and cur[0] == sig:
                continue
            if cur:
                cur[1].stop()
                await _emit("info", s["name"], "config changed — restarting listener")
            lis = _Listener(s)
            lis.start()
            listeners[s["id"]] = (sig, lis)
        for sid in list(listeners):
            if sid not in seen:
                listeners[sid][1].stop()
                del listeners[sid]
                await _set_status(sid, "offline")
        await asyncio.sleep(_RECONCILE_S)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
