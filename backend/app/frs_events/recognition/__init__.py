"""Vendored FRS recognition — the minimal detect → align → embed path.

Self-contained copy of the FRS scenario's recognition primitives, kept inside
``app.frs_events`` so the suspect app never imports from ``vizor_ai_frs`` or from
``app`` outside this feature. Only SCRFD detection + ArcFace embedding are
vendored (no age/gender/liveness). Triton is the transport (shared server).
"""

from .triton_engine import TritonEngine
from .align import align_face
from .scrfd import postprocess_scrfd, preprocess_scrfd
from .preprocess import postprocess_arcface, preprocess_arcface

__all__ = [
    "TritonEngine",
    "align_face",
    "postprocess_scrfd",
    "preprocess_scrfd",
    "postprocess_arcface",
    "preprocess_arcface",
]
