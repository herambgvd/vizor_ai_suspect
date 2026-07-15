"""SegFormer clothes parser over shared Triton (mattmdjaga/segformer_b2_clothes).

Standard SegFormer semantic segmentation: input ``pixel_values`` [1,3,H,W]
(ImageNet-normalised RGB), output ``logits`` [1,18,h,w]. We argmax the logits to a
per-pixel class map and upsample it to the crop resolution, then derive the person's
upper/lower garment type + accessories. Colour of each garment region is computed by
:mod:`app.detection.color` over the crop pixels the mask selects.

18 class labels (model's label order):
    0 Background   1 Hat        2 Hair       3 Sunglasses  4 Upper-clothes
    5 Skirt        6 Pants      7 Dress      8 Belt        9 Left-shoe
   10 Right-shoe  11 Face      12 Left-leg  13 Right-leg  14 Left-arm
   15 Right-arm   16 Bag       17 Scarf

Derived attributes:
  upper  = pixels of Upper-clothes(4) or Dress(7)   → type "top" / "dress"
  lower  = pixels of Pants(6) / Skirt(5) / Dress(7) → type "pants" / "skirt" / "dress"
  accessories = Bag(16) → "bag", Hat(1) → "hat", Sunglasses(3) → "glasses"

The Triton input side length is read from model metadata when available, else it
defaults to :data:`CLOTHES_SIZE` (512 — the mattmdjaga export size). The coordinator
should confirm/align the deployed model's input dims with this constant.
"""

from __future__ import annotations

import threading

import numpy as np

try:
    import tritonclient.http as triton_http
except Exception:  # noqa: BLE001
    triton_http = None


_MODEL = "segformer_clothes"
_INPUT = "pixel_values"
_OUTPUT = "logits"

# Default SegFormer input side length (H=W). Overridden by Triton metadata if the
# deployed model reports fixed input dims; kept as a module constant so the
# coordinator can align the exported size.
CLOTHES_SIZE = 512

_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

# Class ids of interest.
_BACKGROUND = 0
_HAT = 1
_SUNGLASSES = 3
_UPPER = 4
_SKIRT = 5
_PANTS = 6
_DRESS = 7
_BAG = 16

# Fraction of crop pixels a garment/accessory region must cover to count.
_MIN_REGION_FRAC = 0.02
_MIN_ACC_FRAC = 0.012


class ClothesParser:
    """Segment a person crop into garments + accessories via SegFormer on Triton."""

    def __init__(self, url: str, timeout: float = 30.0):
        self.url = url.replace("http://", "").replace("https://", "")
        self._timeout = timeout
        self._tls = threading.local()
        self._size: int | None = None
        self.last_error: str | None = None

    def _conn(self):
        if triton_http is None:
            self.last_error = "tritonclient not installed"
            return None
        c = getattr(self._tls, "client", None)
        if c is not None:
            return c
        try:
            c = triton_http.InferenceServerClient(url=self.url, verbose=False)
            self._tls.client = c
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            c = None
        return c

    def ready(self) -> bool:
        c = self._conn()
        if c is None:
            return False
        try:
            return bool(c.is_model_ready(_MODEL))
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            return False

    def _input_size(self, c) -> int:
        """Model's square input side, read from Triton metadata once (else default)."""
        if self._size is not None:
            return self._size
        size = CLOTHES_SIZE
        try:
            meta = c.get_model_metadata(_MODEL)
            inp = next((i for i in meta.get("inputs", []) if i.get("name") == _INPUT), None)
            if inp:
                dims = [int(d) for d in inp.get("shape", [])]
                # shape is [N,C,H,W]; take a positive H if the export fixed it.
                if len(dims) == 4 and dims[2] > 0:
                    size = dims[2]
        except Exception as exc:  # noqa: BLE001 — metadata is best-effort
            self.last_error = str(exc)
        self._size = int(size)
        return self._size

    def label_map(self, crop_bgr: np.ndarray) -> np.ndarray | None:
        """Per-pixel class map (uint8) at the crop's resolution, or None on failure."""
        import cv2

        c = self._conn()
        if c is None or crop_bgr is None or crop_bgr.size == 0:
            return None
        h, w = crop_bgr.shape[:2]
        size = self._input_size(c)
        rgb = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)
        rgb = cv2.resize(rgb, (size, size), interpolation=cv2.INTER_LINEAR)
        blob = rgb.astype(np.float32) / 255.0
        blob = (blob - _IMAGENET_MEAN) / _IMAGENET_STD
        blob = np.ascontiguousarray(blob.transpose(2, 0, 1)[None])  # (1,3,size,size)
        try:
            inp = triton_http.InferInput(_INPUT, list(blob.shape), "FP32")
            inp.set_data_from_numpy(blob)
            out = c.infer(_MODEL, [inp], outputs=[triton_http.InferRequestedOutput(_OUTPUT)])
            logits = out.as_numpy(_OUTPUT)
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            return None
        if logits is None:
            return None
        logits = np.asarray(logits)
        if logits.ndim == 4:
            logits = logits[0]           # (18, h, w)
        seg = np.argmax(logits, axis=0).astype(np.uint8)   # (h, w)
        # Upsample the label map to the crop resolution (nearest → no new classes).
        seg = cv2.resize(seg, (w, h), interpolation=cv2.INTER_NEAREST)
        return seg

    def parse(self, crop_bgr: np.ndarray) -> dict | None:
        """Extract garment types + colours + accessories from a person crop.

        Returns ``{top_type, top_hex, top_name, top_lab, bottom_type, bottom_hex,
        bottom_name, bottom_lab, accessories:[...]}`` (missing regions omitted), or
        ``None`` if segmentation failed. Colours are computed over the crop pixels
        each garment mask selects (see :mod:`app.detection.color`).
        """
        from . import color as colormod

        seg = self.label_map(crop_bgr)
        if seg is None:
            return None
        total = int(seg.size)
        if total == 0:
            return None
        out: dict = {}

        upper_mask = (seg == _UPPER) | (seg == _DRESS)
        if int(upper_mask.sum()) >= total * _MIN_REGION_FRAC:
            # Dress dominates the upper region → "dress", else a generic "top".
            dress_px = int((seg == _DRESS).sum())
            upper_px = int((seg == _UPPER).sum())
            out["top_type"] = "dress" if dress_px > upper_px else "top"
            col = colormod.dominant_color(crop_bgr, upper_mask.astype(np.uint8))
            if col:
                out["top_hex"] = col["hex"]
                out["top_name"] = col["name"]
                out["top_lab"] = col["lab"]

        lower_mask = (seg == _PANTS) | (seg == _SKIRT) | (seg == _DRESS)
        if int(lower_mask.sum()) >= total * _MIN_REGION_FRAC:
            pants_px = int((seg == _PANTS).sum())
            skirt_px = int((seg == _SKIRT).sum())
            dress_px = int((seg == _DRESS).sum())
            if pants_px >= skirt_px and pants_px >= dress_px:
                out["bottom_type"] = "pants"
            elif skirt_px >= dress_px:
                out["bottom_type"] = "skirt"
            else:
                out["bottom_type"] = "dress"
            col = colormod.dominant_color(crop_bgr, lower_mask.astype(np.uint8))
            if col:
                out["bottom_hex"] = col["hex"]
                out["bottom_name"] = col["name"]
                out["bottom_lab"] = col["lab"]

        accessories: list[str] = []
        if int((seg == _BAG).sum()) >= total * _MIN_ACC_FRAC:
            accessories.append("bag")
        if int((seg == _HAT).sum()) >= total * _MIN_ACC_FRAC:
            accessories.append("hat")
        if int((seg == _SUNGLASSES).sum()) >= total * _MIN_ACC_FRAC:
            accessories.append("glasses")
        out["accessories"] = accessories
        return out
