"""Classical colour recognition (no ML) for suspect-search appearance attributes.

Given a crop (or a masked region of one) we compute the DOMINANT colour via k-means
(k=3 on downsampled pixels, pick the most-common non-background cluster) and map the
result to the nearest named colour from a fixed palette using CIE-Lab distance. Lab
(rather than raw RGB) so "nearest colour" and colour-similarity match human
perception. All pure numpy + OpenCV (``cv2.kmeans``); no sklearn / torch.

The named palette mirrors the frontend swatch palette exactly so the operator's
"paint the silhouette blue" maps to the same bucket the indexer wrote.
"""

from __future__ import annotations

import numpy as np

# Palette — MUST match frontend views/suspect/shared.js PALETTE (name → hex).
PALETTE: dict[str, str] = {
    "black": "#000000", "white": "#ffffff", "gray": "#808080", "red": "#e11d48",
    "maroon": "#800000", "orange": "#f97316", "yellow": "#eab308", "green": "#16a34a",
    "olive": "#808000", "teal": "#0d9488", "blue": "#2563eb", "navy": "#1e3a5f",
    "purple": "#7c3aed", "pink": "#ec4899", "brown": "#854d0e", "beige": "#d9c5a0",
}

# Colour-distance threshold (Lab units) under which two colours count as "matching"
# for the search top_rgb / bottom_rgb filter (in addition to a nearest-name match).
COLOR_MATCH_THRESHOLD = 30.0


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = (h or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join( c * 2 for c in h)
    if len(h) != 6:
        return (0, 0, 0)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (0, 0, 0)


def rgb_to_hex(rgb) -> str:
    r, g, b = (int(max(0, min(255, round(float(v))))) for v in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _srgb_to_linear(c: np.ndarray) -> np.ndarray:
    c = c / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def rgb_to_lab(rgb) -> tuple[float, float, float]:
    """Convert an sRGB triple (0..255) to CIE-Lab (D65). Pure numpy."""
    rgb = np.asarray(rgb, dtype=np.float64).reshape(3)
    lin = _srgb_to_linear(rgb)
    # linear sRGB → XYZ (D65)
    m = np.array([
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ])
    xyz = m @ lin
    # normalise by D65 white point
    xyz = xyz / np.array([0.95047, 1.00000, 1.08883])

    def f(t):
        return np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16.0 / 116.0)

    fx, fy, fz = f(xyz)
    L = 116.0 * fy - 16.0
    a = 500.0 * (fx - fy)
    b = 200.0 * (fy - fz)
    return (float(L), float(a), float(b))


def lab_distance(a, b) -> float:
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    return float(np.linalg.norm(a - b))


# Pre-compute palette Lab points once.
_PALETTE_LAB: dict[str, tuple[float, float, float]] = {
    name: rgb_to_lab(hex_to_rgb(hexv)) for name, hexv in PALETTE.items()
}


def nearest_name(rgb) -> str:
    """Name of the nearest palette colour to an sRGB triple (Lab distance)."""
    lab = rgb_to_lab(rgb)
    return min(_PALETTE_LAB, key=lambda n: lab_distance(lab, _PALETTE_LAB[n]))


def nearest_name_lab(lab) -> str:
    return min(_PALETTE_LAB, key=lambda n: lab_distance(lab, _PALETTE_LAB[n]))


def dominant_color(bgr: np.ndarray, mask: np.ndarray | None = None, k: int = 3,
                   max_samples: int = 3000) -> dict | None:
    """Dominant colour of a BGR crop (or its masked region) via k-means.

    Downsamples to at most ``max_samples`` pixels, runs ``cv2.kmeans`` with ``k``
    clusters and returns the largest cluster's colour as
    ``{"hex", "name", "rgb": [r,g,b], "lab": [L,a,b]}``. When a boolean/uint8
    ``mask`` is given only masked-in pixels are considered (e.g. the upper-clothes
    region). Returns ``None`` when there are too few pixels to be meaningful.
    """
    import cv2

    if bgr is None or bgr.size == 0:
        return None
    pixels = bgr.reshape(-1, 3)
    if mask is not None:
        m = mask.reshape(-1).astype(bool)
        pixels = pixels[m]
    if pixels.shape[0] < 10:
        return None
    if pixels.shape[0] > max_samples:
        idx = np.random.default_rng(0).choice(pixels.shape[0], max_samples, replace=False)
        pixels = pixels[idx]
    samples = pixels.astype(np.float32)
    kk = int(min(k, max(1, samples.shape[0])))
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)
    try:
        _, labels, centers = cv2.kmeans(
            samples, kk, None, criteria, 2, cv2.KMEANS_PP_CENTERS
        )
    except Exception:  # noqa: BLE001 — degrade to a plain mean
        centers = samples.mean(axis=0, keepdims=True)
        labels = np.zeros((samples.shape[0], 1), dtype=np.int32)
    labels = labels.reshape(-1)
    counts = np.bincount(labels, minlength=centers.shape[0])
    best = int(np.argmax(counts))
    b, g, r = centers[best]
    rgb = [float(r), float(g), float(b)]
    lab = rgb_to_lab(rgb)
    return {
        "hex": rgb_to_hex(rgb),
        "name": nearest_name_lab(lab),
        "rgb": [round(v, 1) for v in rgb],
        "lab": [round(v, 2) for v in lab],
    }


def colors_match(query_hex: str, det_lab, det_name: str | None = None,
                 threshold: float = COLOR_MATCH_THRESHOLD) -> bool:
    """Does a detection's colour (Lab + optional name) match a query hex?

    True when the Lab distance is within ``threshold`` OR the nearest palette names
    agree — the name test rescues perceptually-obvious matches (both clearly "blue")
    that drift just past the Lab threshold under different lighting.
    """
    if det_lab is None:
        return False
    q_rgb = hex_to_rgb(query_hex)
    q_lab = rgb_to_lab(q_rgb)
    if lab_distance(q_lab, det_lab) <= threshold:
        return True
    q_name = nearest_name(q_rgb)
    d_name = det_name or nearest_name_lab(det_lab)
    return q_name == d_name


def vec_distance(a: list, b: list) -> float:
    """Distance between two colour_vecs (Lab feature lists) over their shared length.

    Both are flat Lab triples ([topLab, bottomLab, domLab] for a person; [domLab] for
    an object). Compares only the overlapping prefix so a partial feature still ranks.
    Returns ``inf`` when there is nothing to compare.
    """
    if not a or not b:
        return float("inf")
    n = min(len(a), len(b))
    n -= n % 3  # whole Lab triples only
    if n == 0:
        return float("inf")
    av = np.asarray(a[:n], dtype=np.float64)
    bv = np.asarray(b[:n], dtype=np.float64)
    # Average per-triple Lab distance so vecs of different length stay comparable.
    triples = n // 3
    return float(np.mean([np.linalg.norm(av[i * 3:i * 3 + 3] - bv[i * 3:i * 3 + 3])
                          for i in range(triples)]))


def garment_distance(a: list, b: list, bottom_weight: float = 1.0) -> float:
    """Colour distance focused on GARMENT colour — top-wear + bottom-wear only.

    ``color_vec`` for a person is ``[topLab(3), bottomLab(3), domLab(3)]``. "Find
    similar" ranks on how close the *clothing* colours are, so this compares only the
    top-wear and bottom-wear Lab triples and ignores the whole-body dominant colour
    (which is muddied by skin/background). Falls back to the shared dominant prefix
    for objects (bag/suitcase → ``[domLab]``). Returns ``inf`` when incomparable.
    """
    if not a or not b:
        return float("inf")
    if len(a) >= 6 and len(b) >= 6:
        top = float(np.linalg.norm(np.asarray(a[0:3], dtype=np.float64) - np.asarray(b[0:3], dtype=np.float64)))
        bottom = float(np.linalg.norm(np.asarray(a[3:6], dtype=np.float64) - np.asarray(b[3:6], dtype=np.float64)))
        return top + bottom_weight * bottom
    # Object / partial feature: nothing garment-specific → dominant-colour distance.
    return vec_distance(a, b)


def garment_match(a: list, b: list, threshold: float = COLOR_MATCH_THRESHOLD) -> bool:
    """True when two garment feature vectors are the SAME outfit: BOTH the top-wear
    and the bottom-wear Lab colours are within ``threshold`` of each other. This is
    the gate behind "find similar" — it returns only genuinely matching outfits
    rather than the whole archive ranked by closeness. Falls back to the dominant
    colour for objects (bag/suitcase)."""
    if not a or not b:
        return False
    if len(a) >= 6 and len(b) >= 6:
        top = float(np.linalg.norm(np.asarray(a[0:3], dtype=np.float64) - np.asarray(b[0:3], dtype=np.float64)))
        bottom = float(np.linalg.norm(np.asarray(a[3:6], dtype=np.float64) - np.asarray(b[3:6], dtype=np.float64)))
        return top <= threshold and bottom <= threshold
    n = min(len(a), len(b))
    if n < 3:
        return False
    dom = float(np.linalg.norm(np.asarray(a[:3], dtype=np.float64) - np.asarray(b[:3], dtype=np.float64)))
    return dom <= threshold
