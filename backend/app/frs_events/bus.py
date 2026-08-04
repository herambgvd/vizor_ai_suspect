"""Cross-process pub/sub for FRS events → SSE fan-out, via Redis.

The Eocortex connector runs in its OWN process (docker service `suspect-connector`),
while the `/frs/events/stream` SSE endpoint is served by the backend process. So the
event bus MUST cross process boundaries — an in-process asyncio.Queue would only fan
out events ingested inside the same process (e.g. direct POSTs to the API), never the
connector's live face events. Redis pub/sub (channel `frs:events`) bridges them, the
same way `eocortex_logs.py` bridges the connector's logs.

Best-effort — a publish failure must never fail ingest, and a subscribe failure must
never crash the SSE handler.
"""

from __future__ import annotations

import json

from edge.core.config import get_settings
from edge.core.logging import get_logger

log = get_logger("frs_events.bus")

_CHANNEL = "frs:events"
_client = None


def _redis():
    global _client
    if _client is None:
        import redis.asyncio as aioredis

        _client = aioredis.from_url(get_settings().redis_url, decode_responses=True)
    return _client


async def publish(payload: dict) -> None:
    """Fan a new FRS event out to every connected SSE client (any process)."""
    try:
        await _redis().publish(_CHANNEL, json.dumps(payload))
    except Exception as exc:  # noqa: BLE001
        log.warning("frs sse publish failed: %s", exc)


async def subscribe():
    """Async generator of live FRS event payloads from the pub/sub channel.

    Uses its OWN dedicated connection so it never interferes with the shared
    publish client.
    """
    import redis.asyncio as aioredis

    r = aioredis.from_url(get_settings().redis_url, decode_responses=True)
    ps = r.pubsub()
    await ps.subscribe(_CHANNEL)
    try:
        async for msg in ps.listen():
            if msg.get("type") == "message":
                try:
                    yield json.loads(msg["data"])
                except (ValueError, TypeError):
                    continue
    finally:
        try:
            await ps.unsubscribe(_CHANNEL)
            await ps.aclose()
            await r.aclose()
        except Exception:  # noqa: BLE001
            pass
