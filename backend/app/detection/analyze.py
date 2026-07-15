"""Appearance extraction shared by the live worker and the search reference path.

Turns an object/person crop into the ``attributes`` + ``color_vec`` a
:class:`app.domain.models.Detection` stores:

* person → clothes parse (upper/lower garment type + colour, carried bag/hat) plus a
  person-level dominant colour; ``color_vec`` = ``[topLab(3), bottomLab(3), domLab(3)]``.
* bag / suitcase → dominant colour only; ``color_vec`` = ``[domLab(3)]``.

The Triton clients (:class:`CocoDetector`, :class:`ClothesParser`) are process-wide
singletons — the worker builds its own per-thread client internally, and the API
process reuses one for reference-image analysis. Everything runs against remote
Triton (``vizor-triton:8000``), so the GPU-less API container can still call it.
"""

from __future__ import annotations

import os

import numpy as np

from . import color as colormod

TRITON_URL = os.getenv("SUS_TRITON_URL", os.getenv("TRITON_URL", "vizor-triton:8000"))

_detector = None
_parser = None


def get_detector():
    global _detector
    if _detector is None:
        from .yolo import CocoDetector

        _detector = CocoDetector(TRITON_URL)
    return _detector


def get_parser():
    global _parser
    if _parser is None:
        from .clothes import ClothesParser

        _parser = ClothesParser(TRITON_URL)
    return _parser


def _lab_or_zeros(v) -> list[float]:
    return [float(x) for x in v] if v else [0.0, 0.0, 0.0]


def extract_person(crop_bgr: np.ndarray, parser=None) -> tuple[dict, list]:
    """Attributes + colour feature for a person crop (clothes parse + dominant colour)."""
    parser = parser or get_parser()
    attributes: dict = {"accessories": []}
    top_lab = bottom_lab = None

    parsed = None
    try:
        parsed = parser.parse(crop_bgr)
    except Exception:  # noqa: BLE001 — clothes parse is best-effort
        parsed = None
    if parsed:
        for k in ("top_type", "top_hex", "top_name", "bottom_type",
                  "bottom_hex", "bottom_name"):
            if parsed.get(k) is not None:
                attributes[k] = parsed[k]
        attributes["accessories"] = parsed.get("accessories", [])
        top_lab = parsed.get("top_lab")
        bottom_lab = parsed.get("bottom_lab")

    # Person-level dominant colour (whole crop) — always attempted so a detection
    # without a clean clothes parse still carries a searchable colour.
    dom = colormod.dominant_color(crop_bgr)
    dom_lab = dom["lab"] if dom else None
    if dom:
        attributes["dominant_hex"] = dom["hex"]

    # Fill missing garment Labs with the dominant colour so color_vec is always 9-D.
    top_lab = top_lab or dom_lab
    bottom_lab = bottom_lab or dom_lab
    color_vec = _lab_or_zeros(top_lab) + _lab_or_zeros(bottom_lab) + _lab_or_zeros(dom_lab)
    return attributes, color_vec


def extract_object(crop_bgr: np.ndarray) -> tuple[dict, list]:
    """Attributes + colour feature for a bag/suitcase crop (dominant colour only)."""
    dom = colormod.dominant_color(crop_bgr)
    if not dom:
        return {"accessories": []}, [0.0, 0.0, 0.0]
    attributes = {"dominant_hex": dom["hex"], "color_name": dom["name"], "accessories": []}
    return attributes, _lab_or_zeros(dom["lab"])


def analyze_reference(image_bytes: bytes, object_type: str = "person") -> tuple[dict, list] | None:
    """Detect the dominant object of ``object_type`` in an uploaded reference image and
    extract its attributes + colour feature. Returns ``None`` if nothing is found."""
    import cv2

    from .yolo import CLASS_TO_OBJECT

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        return None
    dets = get_detector().detect(frame)
    # Keep detections whose mapped object_type matches the query; pick the largest.
    wanted = [
        (b, s, c) for (b, s, c) in dets
        if CLASS_TO_OBJECT.get(c) == object_type
    ]
    if not wanted:
        return None
    b, _s, _c = max(wanted, key=lambda d: (d[0][2] - d[0][0]) * (d[0][3] - d[0][1]))
    x1, y1, x2, y2 = (int(v) for v in b)
    crop = frame[max(0, y1):max(y1 + 1, y2), max(0, x1):max(x1 + 1, x2)]
    if crop.size == 0:
        return None
    if object_type == "person":
        return extract_person(crop)
    return extract_object(crop)
