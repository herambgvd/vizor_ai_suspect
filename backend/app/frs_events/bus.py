"""In-process pub/sub for FRS events → SSE fan-out.

One bounded asyncio.Queue per connected SSE client. Ingest calls ``publish()`` when
a new event lands; each ``/frs/events/stream`` connection drains its own queue. A full
queue (a slow/dead client) drops rather than blocks ingest.
"""

from __future__ import annotations

import asyncio

_subscribers: set[asyncio.Queue] = set()


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _subscribers.discard(q)


def publish(payload: dict) -> None:
    for q in list(_subscribers):
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            pass
