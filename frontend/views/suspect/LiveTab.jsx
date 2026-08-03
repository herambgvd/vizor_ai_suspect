"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Icon } from "@iconify/react";

import { api, fileUrl } from "@/web/api";
import { Select } from "@/web/kit";

import { fmtTime, pct } from "./shared";

// VMS grid layouts: cell-count -> column-count.
const LAYOUTS = [
  { n: 1, cols: 1 }, { n: 4, cols: 2 }, { n: 9, cols: 3 }, { n: 16, cols: 4 },
  { n: 25, cols: 5 }, { n: 36, cols: 6 }, { n: 48, cols: 8 },
];

// Low-latency WebRTC playback via MediaMTX WHEP (sub-second vs HLS's ~5–10s).
async function startWhep(video, whepUrl, onFail) {
  const pc = new RTCPeerConnection({ iceServers: [] });
  pc.addTransceiver("video", { direction: "recvonly" });
  pc.addTransceiver("audio", { direction: "recvonly" });
  pc.ontrack = (e) => {
    if (video && e.streams && e.streams[0]) {
      video.srcObject = e.streams[0];
      video.play?.().catch(() => {});
    }
  };
  pc.oniceconnectionstatechange = () => {
    if (["failed", "disconnected", "closed"].includes(pc.iceConnectionState)) onFail?.();
  };
  await pc.setLocalDescription(await pc.createOffer());
  await new Promise((resolve) => {
    if (pc.iceGatheringState === "complete") return resolve();
    const check = () => {
      if (pc.iceGatheringState === "complete") {
        pc.removeEventListener("icegatheringstatechange", check);
        resolve();
      }
    };
    pc.addEventListener("icegatheringstatechange", check);
    setTimeout(resolve, 1500);
  });
  const res = await fetch(whepUrl, {
    method: "POST",
    headers: { "Content-Type": "application/sdp" },
    body: pc.localDescription.sdp,
  });
  if (!res.ok) { pc.close(); throw new Error(`WHEP ${res.status}`); }
  const answer = await res.text();
  await pc.setRemoteDescription({ type: "answer", sdp: answer });
  return pc;
}

// One VMS wall tile. Streams the live WebRTC feed when the camera is online.
// ROI may be a single polygon [[x,y],…] or a list of polygons [[[x,y],…],…].
function normPolys(roi) {
  if (!Array.isArray(roi) || !roi.length) return [];
  if (typeof roi[0]?.[0] === "number") return [roi];
  return roi.filter((p) => Array.isArray(p) && p.length >= 3);
}

// Draws the camera's ROI region over the live feed. Matches the CamerasTab RoiEditor
// EXACTLY so the region lands on the same pixels: the editor stores points 0..1
// relative to a 16:9 box whose image is object/background-COVER fitted, with an SVG
// `viewBox 0..100 / preserveAspectRatio=none`. The Live tile reproduces that same
// 16:9 box + cover video (see Tile), so this overlay uses the identical convention.
function RoiOverlay({ roi }) {
  const polys = normPolys(roi);
  if (!polys.length) return null;
  return (
    <svg viewBox="0 0 100 100" preserveAspectRatio="none"
      className="absolute inset-0 h-full w-full pointer-events-none z-10">
      {polys.map((pts, i) => (
        <polygon key={i} points={pts.map((p) => `${p[0] * 100},${p[1] * 100}`).join(" ")}
          fill="rgba(56,189,248,0.16)" stroke="rgba(56,189,248,0.95)"
          strokeWidth="0.5" strokeLinejoin="round" />
      ))}
    </svg>
  );
}

function Tile({ cam, last }) {
  const videoRef = useRef(null);
  const [state, setState] = useState("connecting"); // connecting | live | offline | unavailable

  const online = cam?.status === "online";
  const indexing = !!cam?.index_enabled;

  useEffect(() => {
    if (typeof window === "undefined" || !cam) return undefined;
    if (!online) { setState("offline"); return undefined; }
    // Semi-AI VMS: only stream a camera that's actually being indexed — a camera with
    // indexing OFF shows a placeholder, not a live feed.
    if (!indexing) { setState("idle"); return undefined; }
    let cancelled = false;
    let pc = null;
    setState("connecting");
    (async () => {
      let webrtc;
      try {
        const r = await api.post(`/suspect/live/streams/${cam.id}`);
        webrtc = r?.data?.webrtc;
      } catch {
        if (!cancelled) setState("unavailable");
        return;
      }
      const video = videoRef.current;
      if (cancelled || !webrtc || !video) { if (!cancelled) setState("unavailable"); return; }
      const whepUrl = webrtc.replace(/\/+$/, "") + "/whep";
      try {
        pc = await startWhep(video, whepUrl, () => { if (!cancelled) setState("unavailable"); });
      } catch {
        if (!cancelled) setState("unavailable");
      }
    })();
    return () => {
      cancelled = true;
      if (pc) { try { pc.close(); } catch { /* noop */ } }
      const v = videoRef.current;
      if (v) { try { v.srcObject = null; } catch { /* noop */ } }
    };
  }, [cam?.id, online, indexing]);

  if (!cam) {
    return <div className="relative bg-black rounded-sm border border-white/5 flex items-center justify-center"><Icon icon="heroicons-outline:video-camera-slash" className="text-white/10 text-2xl" /></div>;
  }

  return (
    <div className="relative bg-black rounded-sm overflow-hidden border border-white/10 group flex items-center justify-center">
      {/* 16:9 stage — identical to the CamerasTab RoiEditor box (aspect-video + COVER
          fit), so the ROI overlay lands on exactly the same pixels as when it was drawn. */}
      <div className="relative w-full aspect-video">
        <video ref={videoRef} autoPlay muted playsInline onPlaying={() => setState("live")}
          className="absolute inset-0 h-full w-full object-cover bg-black" />
        {state === "live" && <RoiOverlay roi={cam.roi} />}
      </div>

      {/* placeholder when not live */}
      {state !== "live" && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 text-center">
          {state === "offline" ? (
            <><Icon icon="heroicons-outline:video-camera-slash" className="text-white/20 text-3xl" /><span className="text-[10px] uppercase tracking-wider text-white/40">{cam.status}</span></>
          ) : state === "idle" ? (
            <><Icon icon="heroicons-outline:pause-circle" className="text-white/20 text-3xl" /><span className="text-[10px] uppercase tracking-wider text-white/40">indexing off</span><span className="text-[9px] text-white/30 px-4">enable indexing to view live</span></>
          ) : state === "unavailable" ? (
            <><Icon icon="heroicons-outline:exclamation-triangle" className="text-white/25 text-3xl" /><span className="text-[10px] uppercase tracking-wider text-white/40">unavailable</span></>
          ) : (
            <><Icon icon="heroicons-outline:signal" className="text-white/25 text-2xl animate-pulse" /><span className="text-[10px] uppercase tracking-wider text-white/40">connecting…</span></>
          )}
        </div>
      )}

      {/* top bar: status dot + name */}
      <div className="absolute top-0 inset-x-0 flex items-center gap-1.5 px-2 py-1 bg-gradient-to-b from-black/70 to-transparent">
        <span className={`h-2 w-2 rounded-full shrink-0 ${online ? "bg-green-500" : cam.status === "error" ? "bg-red-500" : "bg-slate-500"}`} />
        <span className="text-[11px] font-medium text-white/90 truncate">{cam.name}</span>
      </div>

      {/* bottom overlay: latest detection on this camera */}
      {last && (
        <div className="absolute bottom-0 inset-x-0 flex items-center gap-1.5 px-2 py-1 bg-gradient-to-t from-black/80 to-transparent">
          <Icon icon="heroicons-solid:user" className="text-blue-400 shrink-0" />
          <span className="text-[11px] text-white truncate capitalize">{last.object_type || "detection"}</span>
          {last.confidence != null && <span className="ml-auto text-[10px] tabular-nums text-white/80">{pct(last.confidence)}</span>}
        </div>
      )}
    </div>
  );
}

// A small colour dot for a detection's dominant/garment colours.
function Dot({ hex }) {
  if (!hex) return null;
  return <span className="h-2.5 w-2.5 rounded-full border border-white/20 shrink-0" style={{ backgroundColor: hex }} />;
}

export default function LiveTab() {
  const [layout, setLayout] = useState(9);
  const [showFeed, setShowFeed] = useState(true);
  const [selectedCamId, setSelectedCamId] = useState("");

  const cams = useQuery({
    queryKey: ["suspect-cameras"],
    queryFn: () => api.get("/suspect/cameras").then((r) => r.data),
    refetchInterval: 15000,
  });
  const live = useQuery({
    queryKey: ["suspect-live"],
    queryFn: () => api.get("/suspect/live", { params: { limit: 50 } }).then((r) => r.data.items),
    refetchInterval: 3000,
  });

  const cameras = cams.data || [];
  const feed = live.data || [];
  const online = cameras.filter((c) => c.status === "online").length;
  const cols = LAYOUTS.find((l) => l.n === layout)?.cols || 3;
  const single = cameras.find((c) => c.id === selectedCamId) || cameras[0] || null;
  const cells = layout === 1 ? [single] : Array.from({ length: layout }, (_, i) => cameras[i] || null);
  const latestByCam = (id) => feed.find((e) => e.camera_id === id);

  return (
    <div className="flex flex-col h-full min-h-0">
      {/* Toolbar */}
      <div className="flex items-center gap-3 mb-2 shrink-0">
        <span className="flex items-center gap-1.5 text-xs"><span className="h-2 w-2 rounded-full bg-red-500 animate-pulse" /><span className="text-muted">LIVE</span></span>
        <span className="text-sm text-muted"><span className="text-green-500">{online}</span> / {cameras.length} online</span>
        {layout === 1 && cameras.length > 0 && (
          <div className="w-52"><Select options={cameras.map((c) => ({ value: c.id, label: c.name }))} value={single?.id || ""} onChange={(e) => setSelectedCamId(e.target.value)} placeholder="Select camera" /></div>
        )}
        <div className="ml-auto flex items-center gap-1 rounded-lg border border-card-border bg-card p-0.5">
          {LAYOUTS.map((l) => (
            <button key={l.n} onClick={() => setLayout(l.n)} title={`${l.n}-up`} className={`px-2.5 py-1 rounded-md text-xs font-medium transition ${layout === l.n ? "bg-foreground text-background" : "text-muted hover:text-foreground hover:bg-hover"}`}>{l.n}</button>
          ))}
        </div>
        <button onClick={() => setShowFeed((v) => !v)} title="Detections feed" className={`inline-flex items-center justify-center h-8 w-8 rounded-md border transition ${showFeed ? "bg-foreground text-background border-foreground" : "border-card-border text-muted hover:text-foreground hover:bg-hover"}`}><Icon icon="heroicons-outline:bell-alert" className="text-base" /></button>
      </div>

      {/* Wall + optional detections feed */}
      <div className="flex-1 min-h-0 flex gap-2">
        {cameras.length === 0 && !cams.isLoading ? (
          <div className="flex-1 flex flex-col items-center justify-center text-muted border border-dashed border-card-border rounded-lg"><Icon icon="heroicons-outline:video-camera-slash" className="text-4xl mb-2" /><span className="text-sm">No cameras — add one to see the wall.</span></div>
        ) : (
          <div className="flex-1 min-h-0 grid gap-1" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gridAutoRows: "1fr" }}>
            {cells.map((cam, i) => <Tile key={cam?.id || `empty-${i}`} cam={cam} last={cam ? latestByCam(cam.id) : null} />)}
          </div>
        )}

        {showFeed && (
          <div className="w-72 shrink-0 rounded-lg border border-card-border bg-card flex flex-col min-h-0 overflow-hidden">
            <div className="px-3 py-2 border-b border-card-border text-xs uppercase tracking-wider text-muted">Detections</div>
            {feed.length === 0 ? (
              <div className="flex-1 flex flex-col items-center justify-center text-muted text-sm gap-2"><Icon icon="heroicons-outline:signal" className="text-2xl" />Waiting for detections…</div>
            ) : (
              <ul className="flex-1 min-h-0 overflow-y-auto divide-y divide-card-border">
                {feed.map((e) => (
                  <li key={e.id} className="flex items-center gap-2.5 px-3 py-2">
                    <div className="h-10 w-10 rounded-md bg-black/40 overflow-hidden shrink-0 flex items-center justify-center">
                      {e.thumbnail_url || e.snapshot_url ? <img src={fileUrl(e.thumbnail_url || e.snapshot_url)} alt="" className="h-full w-full object-cover" /> : <Icon icon="heroicons-outline:user" className="text-muted" />}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="text-sm text-foreground truncate capitalize">{e.object_type || "detection"}</span>
                        <Dot hex={e.top_hex} /><Dot hex={e.bottom_hex} />{!e.top_hex && !e.bottom_hex && <Dot hex={e.dominant_hex} />}
                      </div>
                      <div className="text-[11px] text-muted truncate">{e.camera_name || "—"} · {fmtTime(e.timestamp || e.triggered_at)}</div>
                    </div>
                    {e.confidence != null && <span className="text-[11px] tabular-nums text-blue-500">{pct(e.confidence)}</span>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
