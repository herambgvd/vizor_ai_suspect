"""Face embedding for FRS events.

Turns a stored event crop (JPEG bytes) into a 512-d L2-normalised ArcFace vector
using the vendored recognition pipeline over the shared Triton server:

    decode → SCRFD detect → pick largest face → 5-landmark align 112×112
    → ArcFace embed → L2-normalise

The crop coming off an FRS event is usually ALREADY a tight face, so if SCRFD
finds nothing we fall back to resizing the whole crop to 112×112 and embedding
that — an already-cropped face still yields a usable vector.

This is blocking/sync (Triton HTTP). Callers run it in a threadpool.
"""
from __future__ import annotations

import os

import cv2
import numpy as np

from edge.core.config import get_settings
from edge.core.logging import get_logger

from .recognition import TritonEngine, align_face

log = get_logger("frs_events.embedder")

_ARCFACE_SIZE = (112, 112)
_engine: TritonEngine | None = None


def _triton_url() -> str:
    """Triton endpoint: settings.triton_url → env VE_TRITON_URL → default."""
    url = getattr(get_settings(), "triton_url", None)
    if not url:
        url = os.environ.get("VE_TRITON_URL", "vizor-triton:8000")
    return url


def _get_engine() -> TritonEngine:
    """Lazily build one shared engine (its Triton client is thread-local)."""
    global _engine
    if _engine is None:
        _engine = TritonEngine(_triton_url())
    return _engine


def _largest_face(faces: list[dict]) -> dict | None:
    """Return the detection with the biggest bbox area."""
    if not faces:
        return None

    def area(f: dict) -> float:
        x1, y1, x2, y2 = (float(v) for v in f["bbox"])
        return max(0.0, x2 - x1) * max(0.0, y2 - y1)

    return max(faces, key=area)


def embed_face(jpeg_bytes: bytes) -> list[float] | None:
    """JPEG bytes → 512-d L2-normalised ArcFace vector, or None on hard failure."""
    if not jpeg_bytes:
        return None

    try:
        frame = cv2.imdecode(np.frombuffer(jpeg_bytes, np.uint8), cv2.IMREAD_COLOR)
    except Exception as exc:  # noqa: BLE001
        log.warning("frs embed decode failed err=%s", exc)
        return None
    if frame is None or frame.size == 0:
        return None

    engine = _get_engine()
    fh, fw = frame.shape[:2]

    aligned: np.ndarray | None = None
    try:
        faces = engine.detect_faces(frame)
    except Exception as exc:  # noqa: BLE001
        log.warning("frs embed detect failed err=%s", exc)
        faces = []

    best = _largest_face(faces)
    if best is not None:
        try:
            aligned = align_face(frame, best["bbox"], best.get("landmarks"), fw, fh)
        except Exception as exc:  # noqa: BLE001
            log.warning("frs embed align failed err=%s", exc)
            aligned = None

    # Fallback: no detected/alignable face → the crop is likely already a tight
    # face; resize the whole thing to 112×112 and embed it as-is.
    if aligned is None or aligned.size == 0:
        try:
            aligned = cv2.resize(frame, _ARCFACE_SIZE)
        except Exception as exc:  # noqa: BLE001
            log.warning("frs embed fallback resize failed err=%s", exc)
            return None

    try:
        vec = engine.embed_face(aligned)
    except Exception as exc:  # noqa: BLE001
        log.warning("frs embed arcface failed err=%s", exc)
        return None
    if vec is None:
        return None

    # postprocess_arcface already L2-normalises; re-normalise defensively so the
    # contract (unit-norm 512-d) holds even if the model output changes.
    arr = np.asarray(vec, dtype=np.float32).flatten()
    if arr.shape[0] != 512:
        log.warning("frs embed unexpected dim=%d (want 512)", arr.shape[0])
        return None
    norm = float(np.linalg.norm(arr))
    if norm > 0:
        arr = arr / norm
    return arr.astype(np.float32).tolist()
