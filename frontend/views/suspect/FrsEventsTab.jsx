"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Icon } from "@iconify/react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Modal } from "@/web/kit";
import { api, fileUrl, tokens } from "@/web/api";
import { fmt, fmtTime } from "./shared";

// Absolute backend base for EventSource — native EventSource can't use axios' baseURL
// or send an Authorization header, so we hit the backend directly and pass the access
// token as ?token=. ?? (not ||) preserves a same-origin "" behind a reverse proxy.
function _sseBase() {
  const host = typeof window !== "undefined" ? window.location.hostname : "localhost";
  return process.env.NEXT_PUBLIC_API_URL ?? `http://${host}:8000`;
}

// Live FRS events (from the Eocortex gateway) as a card grid — REAL-TIME via SSE.
export default function FrsEventsTab() {
  const router = useRouter();
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["frs-events"],
    queryFn: () => api.get("/frs/events", { params: { limit: 120 } }).then((r) => r.data),
    refetchInterval: 30000, // slow safety-net; the SSE stream is the real-time path
  });
  const events = data || [];
  const [selected, setSelected] = useState(null); // event shown in the detail modal

  // SSE: pop a toast for each NEW face the instant it lands + refresh the grid.
  const seenRef = useRef(new Set());
  useEffect(() => {
    const token = tokens.access;
    if (!token) return undefined;
    const es = new EventSource(`${_sseBase()}/api/v1/frs/events/stream?token=${encodeURIComponent(token)}`);
    es.onmessage = (msg) => {
      let e;
      try { e = JSON.parse(msg.data); } catch { return; }
      if (!e?.id || seenRef.current.has(e.id)) return;
      seenRef.current.add(e.id);
      qc.invalidateQueries({ queryKey: ["frs-events"] }); // new card appears instantly
      toast.custom(
        (tid) => (
          <div
            onClick={() => { toast.dismiss(tid); setSelected(e); }}
            className="flex items-center gap-3 rounded-lg border border-card-border bg-card shadow-2xl p-2.5 pr-4 cursor-pointer hover:border-foreground/30 transition w-[330px]"
          >
            <div className="h-14 w-14 rounded-md overflow-hidden bg-black/40 shrink-0 flex items-center justify-center">
              {e.crop_url ? <img src={fileUrl(e.crop_url)} alt="" className="h-full w-full object-cover" /> : <Icon icon="heroicons-outline:user" className="text-xl text-muted" />}
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
                <span className="text-[10px] uppercase tracking-widest text-emerald-400 font-semibold">New face detected</span>
              </div>
              <div className="text-sm font-medium text-foreground truncate">{e.name || e.person_id || "Unknown"}</div>
              <div className="text-[11px] text-muted truncate">{e.camera_name || "Camera"} · {fmtTime(e.occurred_at)}{e.confidence != null ? ` · ${Math.round(e.confidence)}%` : ""}</div>
            </div>
            <Icon icon="heroicons-outline:magnifying-glass-circle" className="text-muted shrink-0" />
          </div>
        ),
        { duration: 6000 },
      );
    };
    return () => es.close();
  }, [qc, router]);

  return (
    <div className="flex flex-col min-h-0 h-full">
      <div className="flex items-center justify-between px-1 pb-3">
        <div className="flex items-center gap-2">
          <span className="text-sm font-semibold text-foreground uppercase tracking-wider">{events.length} FRS EVENTS</span>
          <span className="inline-flex items-center gap-1 rounded-full border border-card-border bg-hover px-2 py-0.5 text-[10px] uppercase tracking-widest text-emerald-400">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" /> Live
          </span>
        </div>
        <span className="text-[10px] uppercase tracking-widest text-muted">Select a face and press “Investigate” to trace it</span>
      </div>

      {isLoading ? (
        <div className="flex-1 flex items-center justify-center text-muted"><Icon icon="svg-spinners:ring-resize" className="text-2xl" /></div>
      ) : events.length === 0 ? (
        <div className="flex-1 flex flex-col items-center justify-center text-muted gap-2 py-20">
          <Icon icon="heroicons-outline:face-smile" className="text-3xl" />
          <span className="text-sm">No FRS events yet — waiting for the Eocortex gateway.</span>
        </div>
      ) : (
        <div className="flex-1 min-h-0 overflow-y-auto">
          <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-6 lg:grid-cols-8 xl:grid-cols-10 gap-1.5">
            {events.map((e) => (
              <article key={e.id} className="group rounded-lg border border-card-border bg-card overflow-hidden hover:border-foreground/25 transition">
                <div className="relative aspect-square">
                  <div className="h-full w-full bg-black/40 overflow-hidden flex items-center justify-center">
                    {e.crop_url ? <img src={fileUrl(e.crop_url)} alt="" className="h-full w-full object-cover" /> : <Icon icon="heroicons-outline:user" className="text-2xl text-muted" />}
                  </div>
                  <span className="absolute top-1.5 left-1.5 rounded bg-black/55 backdrop-blur-sm px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wider text-white/90">FRS</span>
                  {e.confidence != null && (
                    <span className="absolute top-1.5 right-1.5 rounded bg-black/55 backdrop-blur-sm px-1.5 py-0.5 text-[10px] font-semibold text-white tabular-nums">{Math.round(e.confidence)}%</span>
                  )}
                  <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/40 to-transparent px-2 pb-1 pt-6">
                    <div className="text-[11px] font-medium text-white truncate">{e.name || e.person_id || "Unknown"}</div>
                    <div className="text-[9px] text-white/70 truncate">{e.camera_name || "Camera"} · {fmtTime(e.occurred_at)}</div>
                  </div>
                </div>
                <div className="px-1.5 py-1 flex items-center gap-1 flex-wrap min-h-[1.9rem]">
                  {e.age != null && <span className="text-[9px] rounded bg-hover px-1 py-0.5 text-muted">{e.age}y</span>}
                  {e.gender && <span className="text-[9px] rounded bg-hover px-1 py-0.5 text-muted capitalize">{e.gender}</span>}
                  {e.emotion && <span className="text-[9px] rounded bg-hover px-1 py-0.5 text-muted capitalize">{e.emotion}</span>}
                </div>
                <button
                  type="button"
                  onClick={() => setSelected(e)}
                  className="w-full px-2 py-1 text-[10px] font-semibold text-muted hover:text-background hover:bg-foreground transition flex items-center justify-center gap-1 border-t border-card-border"
                >
                  <Icon icon="heroicons-outline:eye" className="text-[11px]" />View
                </button>
              </article>
            ))}
          </div>
        </div>
      )}

      {/* Detail modal — pop-up / card "View" opens this; user then chooses to Investigate */}
      <Modal open={!!selected} onClose={() => setSelected(null)} wide title="FRS event">
        {selected && (
          <div className="grid gap-4 sm:grid-cols-5">
            <div className="sm:col-span-2 aspect-[3/4] bg-black/30 rounded-lg overflow-hidden flex items-center justify-center">
              {selected.crop_url ? <img src={fileUrl(selected.crop_url)} alt="" className="h-full w-full object-cover" /> : <Icon icon="heroicons-outline:user" className="text-4xl text-muted" />}
            </div>
            <div className="sm:col-span-3 space-y-2 text-sm">
              {[["Name", selected.name || "Unknown"], ["Person ID", selected.person_id || "—"], ["Confidence", selected.confidence != null ? `${Math.round(selected.confidence)}%` : "—"], ["Camera", selected.camera_name || "—"], ["Time", fmt(selected.occurred_at)], ["Age", selected.age ?? "—"], ["Gender", selected.gender || "—"], ["Emotion", selected.emotion || "—"]].map(([k, v]) => (
                <div key={k} className="flex justify-between gap-3 border-b border-card-border pb-1.5"><span className="text-muted">{k}</span><span className="text-foreground text-right capitalize">{v}</span></div>
              ))}
              <button
                type="button"
                onClick={() => { const id = selected.id; setSelected(null); router.push(`/investigate?event=${id}`); }}
                className="w-full mt-2 rounded-md px-3 py-2 text-xs font-semibold bg-foreground text-background inline-flex items-center justify-center gap-2"
              >
                <Icon icon="heroicons-outline:magnifying-glass-circle" />Investigate this face
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
