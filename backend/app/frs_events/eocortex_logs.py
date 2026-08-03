"""Cross-process log bus for the Eocortex connector, via Redis.

The connector runs in its OWN process; the Settings UI is served by the backend
process. Logs travel through Redis: a capped list (`eocortex:logs`) for recent
history + a pub/sub channel (same key) for real-time streaming to the UI console.
Best-effort — logging must never break the connector or the API.
"""

from __future__ import annotations

import datetime as dt
import json

from edge.core.config import get_settings
from edge.core.logging import get_logger

log = get_logger("frs_events.eocortex_logs")

_KEY = "eocortex:logs"
_MAX = 500
_client = None


def _redis():
    global _client
    if _client is None:
        import redis.asyncio as aioredis

        _client = aioredis.from_url(get_settings().redis_url, decode_responses=True)
    return _client


async def publish(level: str, server: str, message: str) -> None:
    """Append a log line to the capped list + fan out on the pub/sub channel."""
    entry = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
        "level": level,
        "server": server,
        "message": message,
    }
    line = json.dumps(entry)
    try:
        r = _redis()
        await r.lpush(_KEY, line)
        await r.ltrim(_KEY, 0, _MAX - 1)
        await r.publish(_KEY, line)
    except Exception as exc:  # noqa: BLE001
        log.warning("eocortex log publish failed: %s", exc)


async def recent(limit: int = 200) -> list[dict]:
    """Most recent log lines, oldest→newest."""
    try:
        r = _redis()
        lines = await r.lrange(_KEY, 0, max(1, limit) - 1)
        return [json.loads(x) for x in reversed(lines)]
    except Exception:  # noqa: BLE001
        return []


async def subscribe():
    """Async generator of live log entries (dicts) from the pub/sub channel.

    Uses its OWN connection (a pub/sub connection is dedicated) so it never
    interferes with the shared publish/recent client.
    """
    import redis.asyncio as aioredis

    r = aioredis.from_url(get_settings().redis_url, decode_responses=True)
    ps = r.pubsub()
    await ps.subscribe(_KEY)
    try:
        async for msg in ps.listen():
            if msg.get("type") == "message":
                try:
                    yield json.loads(msg["data"])
                except (ValueError, TypeError):
                    continue
    finally:
        try:
            await ps.unsubscribe(_KEY)
            await ps.aclose()
            await r.aclose()
        except Exception:  # noqa: BLE001
            pass
