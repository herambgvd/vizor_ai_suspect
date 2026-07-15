"""Live suspect-search stream supervisor — the indexing worker process.

Runs OUTSIDE the API process (its own container / ``python -m app.stream_supervisor``,
behind the compose ``live`` profile). For every enabled camera with indexing on, a
worker thread pulls frames via the shared FFmpeg RTSPReader, detects people + bags +
suitcases with the shared YOLO26 COCO detector, tracks each object class with
ByteTrack to DEDUP sightings, and for each new (deduped) sighting extracts appearance
attributes — clothes type + colour (SegFormer clothes parser) for people, dominant
colour for bags — and persists a :class:`app.domain.models.Detection` row with the
object crop + a full-frame snapshot via :func:`app.detections.record_detection`.

The stream plumbing (RTSPReader with NVDEC + scale_cuda, the offline watchdog with a
startup grace, the per-camera restart-on-config-change) is ported verbatim from the
People-Analytics supervisor; the analytics/scenario pipeline is replaced by the
detect → track → dedup → attribute-extract → persist indexing pipeline.

Import-safe on a machine with no cameras: it finds no enabled cameras and idles,
refreshing the camera list periodically.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import threading
import time

from edge.core.logging import get_logger
from edge.db.base import get_sessionmaker

log = get_logger("suspect.supervisor")

# How often the supervisor re-reads the camera table to pick up add/edit/disable.
REFRESH_SECONDS = 20.0


def _envf(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _envi(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


# Triton endpoint hosting yolo26 + segformer_clothes. Shared-infra hostname by
# default; override with SUS_TRITON_URL (or the platform-wide TRITON_URL).
TRITON_URL = os.getenv("SUS_TRITON_URL", os.getenv("TRITON_URL", "vizor-triton:8000"))
# Detector confidence fallback (per-camera person_conf overrides it).
PERSON_CONF = _envf("SUS_PERSON_CONF", 0.4)
# Minimum seconds between two stored sightings of the SAME track — the dedup gate
# that stops a lingering person/bag from flooding the index while still capturing a
# trajectory over time.
DEDUP_SECONDS = _envf("SUS_DEDUP_SECONDS", 8.0)
# Motion gate for re-capture: after the first sighting of a track, a NEW row is only
# stored when the subject has actually moved this far (foot point, fraction of the
# frame) AND DEDUP_SECONDS has passed. A person standing still therefore yields ONE
# event, not a new one every DEDUP_SECONDS — while a walking subject still lays down
# trajectory points. Set to 0 to restore pure time-based re-capture.
MOVE_FRAC = _envf("SUS_MOVE_FRAC", 0.06)
# Minimum object crop side (px) worth indexing — tiny far-field boxes segment poorly.
MIN_CROP_PX = _envi("SUS_MIN_CROP_PX", 24)

# ── Frame-quality gate ──────────────────────────────────────────────────────
# A subject half-in the frame (just entering from a side, feet cut off) yields a
# poor crop and a bad match. We only index a subject that has arrived "to a level"
# inside the frame: sitting a margin clear of the left/right/bottom borders (both
# sides + feet visible — the head may touch the top when the subject is close) and
# covering a minimum share of the frame (rejects tiny far-field boxes and thin
# edge slivers). All knobs are env-overridable per deployment.
EDGE_MARGIN = _envf("SUS_EDGE_MARGIN", 0.012)        # fraction of frame counted as "border"
MIN_BOX_H_FRAC = _envf("SUS_MIN_BOX_H_FRAC", 0.22)   # person box must be at least this tall
MIN_BOX_W_FRAC = _envf("SUS_MIN_BOX_W_FRAC", 0.05)   # reject thin vertical slivers (partial body)


def _well_framed(tb, w: int, h: int, object_type: str) -> bool:
    """True when a tracked box is properly inside the frame (not clipped at an edge
    it should sit within) and large enough to attribute reliably. For a *person* we
    require both sides and the feet to be in-frame so clothes (upper + lower) parse
    cleanly; for bags/suitcases we only drop the tiny/heavily-clipped case."""
    x1, y1, x2, y2 = float(tb[0]), float(tb[1]), float(tb[2]), float(tb[3])
    bw = (x2 - x1) / max(w, 1)
    bh = (y2 - y1) / max(h, 1)
    mx = EDGE_MARGIN * w
    my = EDGE_MARGIN * h
    clipped_left = x1 <= mx
    clipped_right = x2 >= w - mx
    clipped_bottom = y2 >= h - my
    if object_type == "person":
        if clipped_left or clipped_right or clipped_bottom:
            return False
        return bh >= MIN_BOX_H_FRAC and bw >= MIN_BOX_W_FRAC
    # Accessories: only skip the tiny far-field / sliver box.
    return bw >= MIN_BOX_W_FRAC * 0.6 or bh >= MIN_BOX_H_FRAC * 0.6


def _iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    ua = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    ub = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    denom = ua + ub - inter
    return inter / denom if denom > 0 else 0.0


def _normalize_roi(raw):
    """Normalise a camera ROI to a list-of-polygons of [[x,y],...] in 0..1 coords.
    Accepts a single flat polygon [[x,y],...], [{"points":[...]}], or a list of
    polygons. Returns None when empty → the whole frame is indexed. (Ported from FRS.)"""
    if not raw:
        return None
    if isinstance(raw, list) and raw and isinstance(raw[0], (list, tuple)) and len(raw[0]) == 2:
        return [raw]  # single flat polygon → wrap as one polygon
    return raw


def _point_in_any_roi(px: float, py: float, polygons) -> bool:
    """Ray-cast point-in-polygon over normalised [[x,y],...] polygons (0..1)."""
    for poly in polygons or []:
        pts = poly.get("points") if isinstance(poly, dict) else poly
        if not pts or len(pts) < 3:
            continue
        inside = False
        n = len(pts)
        j = n - 1
        for i in range(n):
            xi, yi = pts[i][0], pts[i][1]
            xj, yj = pts[j][0], pts[j][1]
            if (yi > py) != (yj > py):
                xint = (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi
                if px < xint:
                    inside = not inside
            j = i
        if inside:
            return True
    return False


class CameraWorker(threading.Thread):
    """Pulls frames from one camera, detects+tracks objects, indexes new sightings."""

    def __init__(self, camera, loop: asyncio.AbstractEventLoop):
        super().__init__(daemon=True, name=f"cam-{camera.id}")
        self.camera = camera
        self.loop = loop
        self._stop = threading.Event()

        def _val(attr, default):
            v = getattr(camera, attr, None)
            return v if v is not None else default

        self._person_conf = float(_val("person_conf", PERSON_CONF))
        self._live_fps = int(_val("fps", 10))
        # Region(s) of interest — only index detections whose foot point is inside.
        self._roi = _normalize_roi(getattr(camera, "roi", None))

        # Stateful pipeline (detector, clothes parser, per-class trackers) built lazily
        # on first frame so a missing dependency never breaks worker construction.
        self._detector = None
        self._parser = None
        self._trackers: dict = {}          # object_type -> ByteTracker
        self._dedup: dict[tuple, float] = {}   # (object_type, track_id) -> last stored ts
        self._last_pos: dict[tuple, tuple] = {}  # (object_type, track_id) -> last stored foot point (fx, fy)

        # Liveness / startup bookkeeping for the offline watchdog.
        self.last_frame_at = time.time()
        self.started_at = time.time()
        self.got_first_frame = False

    def _ensure_pipeline(self) -> bool:
        if self._detector is not None:
            return True
        try:
            from .detection.clothes import ClothesParser
            from .detection.yolo import CocoDetector

            self._detector = CocoDetector(TRITON_URL, conf=self._person_conf)
            self._parser = ClothesParser(TRITON_URL)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("pipeline init failed cam=%s err=%s", self.camera.id, exc)
            return False

    def _tracker_for(self, object_type: str):
        t = self._trackers.get(object_type)
        if t is None:
            from .detection.tracker import ByteTracker

            # max_age is generous (≈ fps × 15s of coasting) so a brief occlusion or a
            # couple of missed detections does NOT drop the track and re-ID the same
            # subject as a fresh one — re-IDs are a prime source of duplicate events.
            t = ByteTracker(
                iou_threshold=0.2, max_age=max(90, int(self._live_fps) * 15),
                high_thresh=min(0.4, self._person_conf), low_thresh=0.1,
            )
            self._trackers[object_type] = t
        return t

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        import cv2

        from edge.stream.rtsp import RTSPReader

        c = self.camera
        log.info("camera worker start id=%s name=%s fps=%s", c.id, c.name, c.fps)
        if not self._ensure_pipeline():
            log.warning("camera worker idling (no pipeline) id=%s", c.id)
            return
        reader = RTSPReader(
            c.rtsp_url,
            fps=max(1, int(c.fps or self._live_fps)),
            reconnect=True,
            hw_accel=getattr(c, "hw_accel", "none") or "none",
            max_width=int(getattr(c, "analyze_width", 0) or 0),
        )
        got_frame = False
        try:
            for frame in reader.frames():
                if self._stop.is_set():
                    break
                self.last_frame_at = time.time()
                self.got_first_frame = True
                if not got_frame:
                    got_frame = True
                    self._set_status("online")
                try:
                    pending, snapshot = self._process_frame(frame, cv2)
                except Exception as exc:  # noqa: BLE001 — never let one bad frame kill the worker
                    log.warning("analyse failed cam=%s err=%s", c.id, exc)
                    continue
                for det in pending:
                    asyncio.run_coroutine_threadsafe(self._persist(det, snapshot), self.loop)
        except Exception as exc:  # noqa: BLE001
            log.warning("camera worker error id=%s err=%s", c.id, exc)
            self._set_status("error", str(exc)[:500])
        finally:
            reader.close()
            log.info("camera worker stop id=%s", c.id)

    def _process_frame(self, frame, cv2):
        """One frame → detect → per-class track → dedup → attribute-extract.

        Returns ``(pending, snapshot_bytes|None)`` where ``pending`` is a list of
        ready-to-store detection dicts and ``snapshot`` is the FULL frame encoded ONCE
        (only when something is being stored) and shared by every detection on it.
        """
        from .detection import analyze
        from .detection.yolo import CLASS_TO_OBJECT

        h, w = frame.shape[:2]
        now = time.time()

        dets = self._detector.detect(frame, conf=self._person_conf)
        by_type: dict[str, list] = {}
        for b, s, cid in dets:
            ot = CLASS_TO_OBJECT.get(cid)
            if ot is None:
                continue
            by_type.setdefault(ot, []).append((b, float(s)))

        pending: list[dict] = []
        for object_type, items in by_type.items():
            tracks = self._tracker_for(object_type).update(items)   # [(tid, bbox)]
            for tid, tb in tracks:
                # Foot point (bottom-centre), normalised — drives the ROI gate, the
                # motion-gated dedup and the trajectory.
                fx = ((float(tb[0]) + float(tb[2])) / 2.0) / max(w, 1)
                fy = float(tb[3]) / max(h, 1)
                # ROI gate: only index objects whose foot point is inside the configured
                # region(s). No ROI → index the whole frame.
                if self._roi is not None and not _point_in_any_roi(fx, fy, self._roi):
                    continue
                # Frame-quality gate: skip a subject that is clipped at the frame edge
                # or too small — wait until it has arrived properly in-frame. Evaluated
                # before dedup so an early half-in sighting doesn't "use up" the track's
                # dedup window; the first well-framed frame is the one we index.
                if not _well_framed(tb, w, h, object_type):
                    continue
                key = (object_type, int(tid))
                # Dedup + motion gate. The FIRST sighting of a track always stores.
                # After that we re-store only when DEDUP_SECONDS has passed AND the
                # subject has actually moved MOVE_FRAC — so a person standing still is
                # ONE event, while a walking subject still lays down trajectory points.
                last_ts = self._dedup.get(key)
                if last_ts is not None:
                    if now - last_ts < DEDUP_SECONDS:
                        continue
                    if MOVE_FRAC > 0:
                        lx, ly = self._last_pos.get(key, (fx, fy))
                        if ((fx - lx) ** 2 + (fy - ly) ** 2) ** 0.5 < MOVE_FRAC:
                            continue
                x1, y1 = int(max(0, tb[0])), int(max(0, tb[1]))
                x2, y2 = int(min(w, tb[2])), int(min(h, tb[3]))
                if x2 - x1 < MIN_CROP_PX or y2 - y1 < MIN_CROP_PX:
                    continue
                crop = frame[y1:y2, x1:x2]
                if crop.size == 0:
                    continue
                self._dedup[key] = now
                self._last_pos[key] = (fx, fy)
                # Recover the detection score by matching the tracked box back to the
                # nearest input detection (the tracker returns a Kalman-smoothed box).
                score = max((s for (b, s) in items if _iou(b, tb) > 0.3), default=0.0)
                try:
                    if object_type == "person":
                        attributes, color_vec = analyze.extract_person(crop, self._parser)
                    else:
                        attributes, color_vec = analyze.extract_object(crop)
                except Exception as exc:  # noqa: BLE001 — extraction is best-effort
                    log.debug("attr extract failed cam=%s err=%s", self.camera.id, exc)
                    attributes, color_vec = {"accessories": []}, []
                ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
                crop_bytes = buf.tobytes() if ok else None
                pending.append({
                    "object_type": object_type,
                    "confidence": float(score),
                    "bbox": [x1 / w, y1 / h, x2 / w, y2 / h],
                    "attributes": attributes,
                    "color_vec": color_vec,
                    "crop_bytes": crop_bytes,
                })

        snapshot = None
        if pending:
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            snapshot = buf.tobytes() if ok else None
        return pending, snapshot

    async def _persist(self, det: dict, snapshot: bytes | None) -> None:
        from .detections import record_detection

        c = self.camera
        async with get_sessionmaker()() as db:
            try:
                await record_detection(
                    db,
                    camera_id=c.id,
                    camera_name=c.name,
                    object_type=det["object_type"],
                    confidence=det["confidence"],
                    bbox=det["bbox"],
                    attributes=det["attributes"],
                    color_vec=det["color_vec"],
                    crop_bytes=det.get("crop_bytes"),
                    snapshot_bytes=snapshot,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("detection persist failed cam=%s err=%s", c.id, exc)

    def _set_status(self, status: str, error: str | None = None) -> None:
        asyncio.run_coroutine_threadsafe(self._write_status(status, error), self.loop)

    async def _write_status(self, status: str, error: str | None) -> None:
        from .domain.models import Camera

        async with get_sessionmaker()() as db:
            cam = await db.get(Camera, self.camera.id)
            if cam is not None:
                cam.status = status
                cam.last_error = error
                if status == "online":
                    cam.last_seen_at = dt.datetime.now(dt.timezone.utc)
                await db.commit()


def _cfg_sig(cam) -> str:
    """Order-stable signature of the indexing-affecting PER-CAMERA config.
    Editing a camera's name / location does NOT change it (no needless worker churn),
    but any stream param, detector tuning, or the index toggle does → the supervisor
    restarts the worker so the new params take effect."""
    import json

    return json.dumps(
        {
            "rtsp_url": getattr(cam, "rtsp_url", None),
            "fps": getattr(cam, "fps", None),
            "hw_accel": getattr(cam, "hw_accel", None),
            "analyze_width": getattr(cam, "analyze_width", None),
            "roi": getattr(cam, "roi", None),
            "person_conf": getattr(cam, "person_conf", None),
            "index_enabled": getattr(cam, "index_enabled", None),
        },
        sort_keys=True,
        default=str,
    )


async def _load_cameras():
    """Snapshot of cameras with indexing turned ON (detached simple objects)."""
    from sqlalchemy import select

    from .domain.models import Camera

    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(Camera).where(
                    Camera.enabled.is_(True), Camera.index_enabled.is_(True)
                )
            )
        ).scalars().all()
        return [
            type("Cam", (), {
                "id": c.id, "name": c.name, "rtsp_url": c.rtsp_url, "fps": c.fps,
                "hw_accel": c.hw_accel, "analyze_width": c.analyze_width, "roi": c.roi,
                "person_conf": c.person_conf, "index_enabled": c.index_enabled,
            })()
            for c in rows
        ]


async def _mark_status(cam_id, cam_name: str, status: str) -> None:
    """Persist a camera's online/offline state and raise an in-app notification
    (bell) for every active operator on the transition."""
    from sqlalchemy import select

    from .domain.models import Camera

    async with get_sessionmaker()() as db:
        cam = await db.get(Camera, cam_id)
        if cam is not None:
            cam.status = status
            cam.last_error = "stream unreachable" if status == "offline" else None
            await db.commit()
        try:
            from edge.auth.models import User
            from edge.messaging.dispatcher import notify

            uids = (await db.execute(select(User.id).where(User.is_active.is_(True)))).scalars().all()
            if uids:
                offline = status == "offline"
                await notify(
                    db, user_ids=list(uids),
                    title=f"Camera {'offline' if offline else 'back online'}",
                    body=f"{cam_name} {'is offline — no video stream received.' if offline else 'is online again.'}",
                )
        except Exception as exc:  # noqa: BLE001 — never let a notify failure break the loop
            log.warning("camera-status notify failed cam=%s: %s", cam_id, exc)


async def supervise() -> None:
    """Reconcile running workers with the enabled-camera set forever."""
    loop = asyncio.get_running_loop()
    workers: dict[str, CameraWorker] = {}
    sigs: dict[str, str] = {}
    offline_state: dict[str, bool] = {}   # cid -> currently flagged offline
    offline_after = _envf("SUS_OFFLINE_SECONDS", 45.0)
    # Grace window after a worker (re)starts before it can be judged offline. Covers
    # ffprobe + RTSP handshake + first decode (and NVDEC init), so a routine
    # config-change restart never emits a spurious "camera offline" alert.
    startup_grace = _envf("SUS_OFFLINE_STARTUP_SECONDS", 90.0)
    log.info("suspect-search stream supervisor started")
    while True:
        try:
            cams = await _load_cameras()
        except Exception as exc:  # noqa: BLE001
            log.warning("camera load failed: %s", exc)
            cams = []
        want = {str(c.id): c for c in cams}

        # Stop a worker whose camera was removed / indexing turned off, that died, OR
        # whose per-camera config changed — restart to pick up new params.
        for cid in list(workers):
            changed = cid in want and _cfg_sig(want[cid]) != sigs.get(cid)
            if cid not in want or not workers[cid].is_alive() or changed:
                workers[cid].stop()
                workers.pop(cid, None)
                sigs.pop(cid, None)
                if changed:
                    log.info("camera %s config changed → restarting worker", cid)
        # Start a worker for every desired camera not currently running.
        for cid, cam in want.items():
            if cid not in workers:
                w = CameraWorker(cam, loop)
                w.start()
                workers[cid] = w
                sigs[cid] = _cfg_sig(cam)

        # ── Offline watchdog: no decoded frame for `offline_after`s → flip to offline. ──
        now = time.time()
        for cid, w in list(workers.items()):
            if getattr(w, "got_first_frame", False):
                stale = (now - getattr(w, "last_frame_at", now)) > offline_after
            else:
                stale = (now - getattr(w, "started_at", now)) > startup_grace
            if stale and not offline_state.get(cid):
                offline_state[cid] = True
                await _mark_status(w.camera.id, getattr(w.camera, "name", "Camera"), "offline")
            elif not stale and offline_state.get(cid):
                offline_state[cid] = False
                await _mark_status(w.camera.id, getattr(w.camera, "name", "Camera"), "online")
        for cid in list(offline_state):
            if cid not in workers:
                offline_state.pop(cid, None)

        if not workers:
            log.info("no cameras with indexing on; idling")
        await asyncio.sleep(REFRESH_SECONDS)


def main() -> None:
    import logging

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        asyncio.run(supervise())
    except KeyboardInterrupt:
        log.info("supervisor interrupted; exiting")


if __name__ == "__main__":
    main()
