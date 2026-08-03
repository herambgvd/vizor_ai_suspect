"""Triton-backed inference engine (trimmed for the suspect frs_events feature).

Vendored from the FRS scenario's ``app/recognition/triton_engine.py`` and reduced
to ONLY what embedding an event crop needs: SCRFD face detection + ArcFace
embedding. Age/gender/liveness heads were dropped so this stays self-contained
(no fairface/antispoofing vendoring).

Pre/post-processing lives here in the plugin; Triton only runs the raw model
graph. One shared Triton (``vizor-triton:8000``) serves every AI scenario.
"""
from __future__ import annotations

import threading
from typing import Any

import numpy as np

try:
    import tritonclient.http as triton_http
except Exception:  # noqa: BLE001
    triton_http = None

from .scrfd import names_for, postprocess_scrfd, preprocess_scrfd
from .preprocess import postprocess_arcface, preprocess_arcface

# Triton model names (match the model_repository dir names) + their IO tensor
# names (from the ONNX exports — see config.pbtxt).
_DET_MODEL = "scrfd_10g"
_EMB_MODEL = "arcface_r50"

_DET_IN, _EMB_IN = "input.1", "input.1"
_EMB_OUT = "683"
_DET_OUTS = ["448", "471", "494", "451", "474", "497", "454", "477", "500"]


class TritonEngine:
    """Shared-Triton inference engine — detect_faces + embed_face only."""

    def __init__(self, url: str, timeout: float = 30.0):
        self.url = url.replace("http://", "").replace("https://", "")
        self._timeout = timeout
        # The triton HTTP client (geventhttpclient) is NOT safe to share across
        # threads — FastAPI runs blocking work in a threadpool, so keep one client
        # PER THREAD (a client built on one thread silently fails on another).
        self._tls = threading.local()
        self._load_errors: dict[str, str] = {}

    # ── client (thread-local) ──────────────────────────────────────────────
    def _conn(self):
        if triton_http is None:
            return None
        c = getattr(self._tls, "client", None)
        if c is not None:
            return c
        try:
            c = triton_http.InferenceServerClient(url=self.url, verbose=False)
            self._tls.client = c
        except Exception as exc:  # noqa: BLE001
            self._load_errors["client"] = str(exc)
            c = None
        return c

    def _model_ready(self, name: str) -> bool:
        c = self._conn()
        if c is None:
            return False
        try:
            return bool(c.is_model_ready(name))
        except Exception as exc:  # noqa: BLE001
            self._load_errors[name] = str(exc)
            return False

    def _infer(self, model: str, inp_name: str, tensor: np.ndarray,
               out_names: list[str]) -> dict[str, np.ndarray] | None:
        c = self._conn()
        if c is None:
            return None
        try:
            t = tensor.astype(np.float32)
            inp = triton_http.InferInput(inp_name, list(t.shape), "FP32")
            inp.set_data_from_numpy(t)
            outs = [triton_http.InferRequestedOutput(n) for n in out_names]
            res = c.infer(model_name=model, inputs=[inp], outputs=outs, timeout=int(self._timeout))
            return {n: res.as_numpy(n) for n in out_names}
        except Exception as exc:  # noqa: BLE001
            self._load_errors[model] = str(exc)
            return None

    # ── readiness / status ─────────────────────────────────────────────────
    @property
    def ready(self) -> bool:
        return self._model_ready(_DET_MODEL) and self._model_ready(_EMB_MODEL)

    def status(self) -> dict[str, Any]:
        return {
            "backend": "triton",
            "triton_url": self.url,
            "detector_loadable": self._model_ready(_DET_MODEL),
            "embed_loadable": self._model_ready(_EMB_MODEL),
            "load_errors": self._load_errors,
            "ready": self.ready,
        }

    # ── inference ──────────────────────────────────────────────────────────
    def detect_faces(self, frame_bgr: np.ndarray, conf_thresh: float = 0.5,
                     nms_thresh: float = 0.4) -> list[dict]:
        tensor, scale = preprocess_scrfd(frame_bgr)
        raw = self._infer(_DET_MODEL, _DET_IN, tensor, _DET_OUTS)
        if not raw:
            return []
        names = names_for()
        logical = {k: raw[t] for k, t in names.items() if t in raw}
        if len(logical) < 9:
            order = ["score_8", "score_16", "score_32", "bbox_8", "bbox_16",
                     "bbox_32", "kps_8", "kps_16", "kps_32"]
            logical = {order[i]: raw[_DET_OUTS[i]] for i in range(9)}
        h, w = frame_bgr.shape[:2]
        return postprocess_scrfd(logical, w, h, scale, conf_thresh=conf_thresh, nms_thresh=nms_thresh)

    def embed_face(self, aligned_bgr: np.ndarray) -> np.ndarray | None:
        raw = self._infer(_EMB_MODEL, _EMB_IN, preprocess_arcface(aligned_bgr), [_EMB_OUT])
        if not raw:
            return None
        return postprocess_arcface(raw[_EMB_OUT])
