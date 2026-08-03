"""Qdrant index for FRS event faces.

A thin, feature-local wrapper around one Qdrant collection holding the 512-d
ArcFace embedding of every indexed FRS event. The Investigate module (Phase C)
searches this collection for cosine face-matches, so the collection name, vector
size, distance, point-id scheme and payload shape are a SHARED CONTRACT and must
not drift:

  collection : ``frs_event_faces``
  vector     : 512-d, Cosine distance
  point id   : ``str(FrsEvent.id)`` (a UUID string — a valid Qdrant point id)
  payload    : {event_id, person_id, name, camera_name, occurred_at}

``qdrant_client`` is imported LAZILY inside each function so simply importing
this module costs nothing on a deployment with no vector scenario. The client is
built once and cached at module level.
"""
from __future__ import annotations

from typing import Any

from edge.core.config import get_settings
from edge.core.logging import get_logger

log = get_logger("frs_events.index")

COLLECTION = "frs_event_faces"
VECTOR_SIZE = 512

_client: Any = None


def _get_client() -> Any:
    """Construct (once) and return the QdrantClient. Lazy, optional dependency."""
    global _client
    if _client is None:
        url = get_settings().qdrant_url
        if not url:
            raise RuntimeError(
                "frs_events.index requires a Qdrant URL (set VE_QDRANT_URL)."
            )
        from qdrant_client import QdrantClient  # lazy, optional dependency

        _client = QdrantClient(url=url)
        log.info("frs_events qdrant client connected url=%s", url)
    return _client


def ensure_collection() -> None:
    """Create ``frs_event_faces`` (512-d, Cosine) if missing. Idempotent.

    Does NOT drop an existing collection — recreate-if-missing only.
    """
    client = _get_client()
    from qdrant_client import models as qmodels

    if client.collection_exists(COLLECTION):
        return
    client.create_collection(
        collection_name=COLLECTION,
        vectors_config=qmodels.VectorParams(size=VECTOR_SIZE, distance=qmodels.Distance.COSINE),
    )
    log.info("frs_events qdrant collection created name=%s dim=%d", COLLECTION, VECTOR_SIZE)


def upsert_face(point_id: str, vector: list[float], payload: dict) -> None:
    """Insert or replace one face point (id + 512-d vector + payload)."""
    client = _get_client()
    ensure_collection()
    from qdrant_client import models as qmodels

    vec = vector.tolist() if hasattr(vector, "tolist") else list(vector)
    client.upsert(
        collection_name=COLLECTION,
        points=[qmodels.PointStruct(id=point_id, vector=vec, payload=payload)],
    )
    log.debug("frs_events qdrant upsert id=%s", point_id)


def delete_faces(point_ids: list[str]) -> None:
    """Remove face points from Qdrant (best-effort — collection may not exist yet)."""
    if not point_ids:
        return
    try:
        _get_client().delete(collection_name=COLLECTION, points_selector=point_ids)
        log.debug("frs_events qdrant deleted %d points", len(point_ids))
    except Exception as exc:  # noqa: BLE001
        log.warning("frs_events qdrant delete failed err=%s", exc)


def search_faces(
    vector: list[float],
    limit: int = 50,
    score_threshold: float = 0.35,
) -> list[dict]:
    """Cosine nearest-neighbour search → best-first list of

    ``{"id": point_id, "score": float, "payload": {...}}``.
    """
    client = _get_client()
    vec = vector.tolist() if hasattr(vector, "tolist") else list(vector)

    response = client.query_points(
        collection_name=COLLECTION,
        query=vec,
        limit=limit,
        score_threshold=score_threshold,
        with_payload=True,
    )
    points = getattr(response, "points", response)
    return [
        {"id": str(p.id), "score": float(p.score), "payload": p.payload or {}}
        for p in points
    ]


def get_face_vector(point_id: str) -> list[float] | None:
    """Return the stored 512-d vector for ``point_id``, or None if not present."""
    client = _get_client()
    try:
        records = client.retrieve(
            collection_name=COLLECTION,
            ids=[point_id],
            with_vectors=True,
            with_payload=False,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("frs_events qdrant retrieve failed id=%s err=%s", point_id, exc)
        return None
    if not records:
        return None
    vec = records[0].vector
    # A single-vector collection returns a plain list; a named-vectors collection
    # returns a dict — this collection is single-vector, but guard anyway.
    if isinstance(vec, dict):
        vec = next(iter(vec.values()), None)
    if vec is None:
        return None
    return [float(x) for x in vec]
