"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Icon } from "@iconify/react";
import { useRouter, useSearchParams } from "next/navigation";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Button, Card, EmptyState, Modal, Spinner } from "@/web/kit";
import { api, apiError, fileUrl } from "@/web/api";
import { fmt, fmtTime } from "./shared";

// similarity → badge colour (arcface cosine)
const confColor = (s) => (s >= 0.65 ? "green" : s >= 0.5 ? "amber" : "red");
const badgeBg = (s) => (confColor(s) === "green" ? "bg-green-500/80" : confColor(s) === "amber" ? "bg-amber-500/80" : "bg-red-500/80");

// FRS-style investigation: upload a face (or arrive from an FRS event) → find every
// sighting of that person across cameras + time, with a movement trajectory.
export default function InvestigateTab() {
  const router = useRouter();
  const params = useSearchParams();
  const eventId = params.get("event");

  const fileRef = useRef(null);
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [minScore, setMinScore] = useState(0.55);
  const [maxResults, setMaxResults] = useState(100);
  const [uploadRes, setUploadRes] = useState(null);
  const [detail, setDetail] = useState(null);
  const [dragOver, setDragOver] = useState(false);

  // Event mode: arrived from an FRS Events card → auto-search that person.
  const eventQ = useQuery({
    queryKey: ["frs-similar", eventId, minScore, maxResults],
    queryFn: () => api.get(`/frs/events/${eventId}/similar?threshold=${minScore}&limit=${maxResults}`).then((r) => r.data),
    enabled: !!eventId && !file,
  });

  // Upload mode.
  const search = useMutation({
    mutationFn: () => {
      const fd = new FormData();
      fd.append("file", file);
      return api.post(`/frs/events/search-by-photo?threshold=${minScore}&limit=${maxResults}`, fd).then((r) => r.data);
    },
    onSuccess: (data) => { setUploadRes(data); if (data.note && data.note !== "ok") toast.message(data.note); },
    onError: (e) => toast.error(apiError(e)),
  });

  function accept(f) {
    if (!f) return;
    if (!f.type?.startsWith("image/")) { toast.error("Please choose an image file"); return; }
    setFile(f); setPreview(URL.createObjectURL(f)); setUploadRes(null);
  }
  function onPick(e) { const f = e.target.files?.[0]; e.target.value = ""; accept(f); }
  function reset() { setFile(null); setPreview(null); setUploadRes(null); if (eventId) router.push("/investigate"); }

  const usingUpload = !!file;
  const busy = usingUpload ? search.isPending : eventQ.isFetching;
  const ran = usingUpload ? uploadRes != null : !!eventId && eventQ.data != null;
  const queryEv = usingUpload ? null : eventQ.data?.query;
  const hits = usingUpload ? uploadRes?.matches || [] : eventQ.data?.matches || [];
  const trajectory = usingUpload ? uploadRes?.trajectory || [] : eventQ.data?.trajectory || [];
  const note = usingUpload ? uploadRes?.note : eventQ.data?.note;
  const queryImg = usingUpload ? preview : queryEv?.crop_url ? fileUrl(queryEv.crop_url) : null;

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[320px_1fr_300px] gap-4 items-stretch h-full min-h-0">
      {/* ── LEFT: query ── */}
      <Card className="p-5 space-y-4">
        <div className="flex items-center justify-between">
          <span className="text-sm font-semibold text-foreground">Query face</span>
          {usingUpload && <span className="text-[10px] uppercase tracking-widest text-emerald-400">uploaded</span>}
          {!usingUpload && eventId && <span className="text-[10px] uppercase tracking-widest text-blue-400">from event</span>}
        </div>

        <div
          onClick={() => fileRef.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => { e.preventDefault(); setDragOver(false); accept(e.dataTransfer.files?.[0]); }}
          className={`relative aspect-square rounded-lg border border-dashed bg-hover/30 flex items-center justify-center cursor-pointer overflow-hidden transition ${dragOver ? "border-foreground bg-foreground/10" : "border-card-border hover:border-muted"}`}
        >
          {queryImg ? (
            <>
              <img src={queryImg} alt="query" className="h-full w-full object-cover" />
              <button onClick={(e) => { e.stopPropagation(); reset(); }} className="absolute top-2 right-2 p-1 rounded-full bg-black/60 text-white"><Icon icon="heroicons-outline:x-mark" /></button>
            </>
          ) : (
            <div className="text-center text-muted"><Icon icon="heroicons-outline:arrow-up-tray" className="text-3xl mx-auto mb-2" /><div className="text-sm">Drop face image or click</div></div>
          )}
        </div>
        <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={onPick} />

        {!usingUpload && queryEv && (
          <div className="text-xs text-muted">Tracing <b className="text-foreground">{queryEv.name || queryEv.person_id || "this subject"}</b> — upload a photo to search a different face.</div>
        )}

        <div>
          <div className="flex items-center justify-between text-xs text-muted mb-1"><span>Similarity</span><span>{minScore.toFixed(2)}</span></div>
          <input type="range" min="0.3" max="0.95" step="0.01" value={minScore} onChange={(e) => setMinScore(Number(e.target.value))} className="w-full accent-foreground" />
        </div>
        <div>
          <span className="block text-xs text-muted mb-1">Max results</span>
          <input type="number" min="1" max="500" value={maxResults} onChange={(e) => setMaxResults(Number(e.target.value) || 100)} className="w-full rounded-md border border-card-border bg-transparent px-3 py-2 text-sm text-foreground outline-none focus:border-muted" />
        </div>
        <div className="flex gap-2">
          <Button variant="primary" icon="heroicons-outline:magnifying-glass" disabled={!file || search.isPending} onClick={() => search.mutate()}>{search.isPending ? "Searching…" : "Search"}</Button>
          <Button variant="secondary" onClick={reset}>Reset</Button>
        </div>
      </Card>

      {/* ── CENTER: results ── */}
      <Card className="p-4 flex flex-col min-h-0 h-full">
        <div className="flex items-center justify-between mb-3 px-1 shrink-0">
          <div>
            <div className="text-sm font-semibold text-foreground">Results</div>
            <div className="text-xs text-muted">{ran ? `${hits.length} match${hits.length === 1 ? "" : "es"} · similarity ≥ ${minScore.toFixed(2)}` : "Upload a face or investigate from an FRS event…"}</div>
          </div>
        </div>
        <div className="flex-1 min-h-0 overflow-y-auto">
          {busy ? (
            <div className="flex flex-col items-center justify-center py-24 text-muted"><Spinner /><div className="text-sm mt-3">Searching for matches…</div></div>
          ) : note === "no face detected in the uploaded photo" ? (
            <EmptyState icon="heroicons-outline:face-frown" title="No face detected" subtitle="Upload a clearer, front-facing face photo." />
          ) : !ran ? (
            <EmptyState icon="heroicons-outline:magnifying-glass" title="Run an investigation" subtitle="Matches across every camera will appear here." />
          ) : hits.length === 0 ? (
            <EmptyState icon="heroicons-outline:face-frown" title="No matches" subtitle={`No sightings above ${minScore.toFixed(2)} similarity.`} />
          ) : (
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-2">
              {hits.map((h) => (
                <button key={h.id} onClick={() => setDetail(h)} className="text-left rounded-lg border border-card-border overflow-hidden bg-hover/30 hover:border-muted transition">
                  <div className="relative aspect-square bg-black/20 overflow-hidden">
                    {h.crop_url ? (
                      <img src={fileUrl(h.crop_url)} alt="hit" className="h-full w-full object-cover" />
                    ) : <div className="h-full flex items-center justify-center text-muted"><Icon icon="heroicons-outline:user" className="text-2xl" /></div>}
                    {h.score != null && <span className={`absolute top-1.5 right-1.5 text-[11px] px-1.5 rounded font-medium text-white ${badgeBg(h.score)}`}>{Math.round((h.score || 0) * 100)}%</span>}
                  </div>
                  <div className="p-2">
                    <div className="text-sm font-medium text-foreground truncate flex items-center gap-1"><Icon icon="heroicons-outline:user" className="text-xs shrink-0" />{h.name || h.person_id || "Unknown"}</div>
                    <div className="text-[11px] text-muted truncate flex items-center gap-1"><Icon icon="heroicons-outline:video-camera" className="shrink-0 text-[10px]" />{h.camera_name || "—"} · {fmtTime(h.occurred_at)}</div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </Card>

      {/* ── RIGHT: movement trajectory ── */}
      <Card className="p-4 flex flex-col min-h-0 h-full">
        <div className="flex items-center gap-1.5 mb-3 px-1 shrink-0">
          <Icon icon="heroicons-outline:map-pin" className="text-blue-400" />
          <span className="text-sm font-semibold text-foreground">Movement trajectory</span>
        </div>
        <div className="flex-1 min-h-0 overflow-y-auto px-1">
          {trajectory.length === 0 ? (
            <div className="text-xs text-muted">No route until matches are available.</div>
          ) : (
            <div className="space-y-3">
              {trajectory.map((t, i) => (
                <div key={`${t.camera_name}-${i}`} className="flex gap-2.5">
                  <div className="flex flex-col items-center">
                    <div className="h-6 w-6 shrink-0 rounded-full text-[11px] flex items-center justify-center bg-foreground text-background">{i + 1}</div>
                    {i < trajectory.length - 1 && <div className="h-8 w-px bg-card-border" />}
                  </div>
                  <div className="min-w-0"><div className="text-xs text-foreground truncate">{t.camera_name || "Camera"}</div><div className="text-[11px] text-muted truncate">{fmt(t.occurred_at)}</div></div>
                </div>
              ))}
            </div>
          )}
        </div>
      </Card>

      {/* hit detail */}
      <Modal open={!!detail} onClose={() => setDetail(null)} wide title="Sighting detail">
        {detail && (
          <div className="grid gap-4 sm:grid-cols-5">
            <div className="sm:col-span-3 aspect-square bg-black/30 rounded-lg overflow-hidden flex items-center justify-center">
              {detail.crop_url && <img src={fileUrl(detail.crop_url)} alt="snapshot" className="max-h-full max-w-full object-contain" />}
            </div>
            <div className="sm:col-span-2 space-y-2 text-sm">
              {[["Person", detail.name || "Unknown"], ["Person ID", detail.person_id || "—"], ["Match", detail.score != null ? `${Math.round(detail.score * 100)}%` : "—"], ["Confidence", detail.confidence != null ? `${Math.round(detail.confidence)}%` : "—"], ["Camera", detail.camera_name || "—"], ["Time", fmt(detail.occurred_at)], ["Age", detail.age ?? "—"], ["Gender", detail.gender || "—"], ["Emotion", detail.emotion || "—"]].map(([k, v]) => (
                <div key={k} className="flex justify-between gap-3 border-b border-card-border pb-1.5"><span className="text-muted">{k}</span><span className="text-foreground text-right capitalize">{v}</span></div>
              ))}
              <button type="button" onClick={() => { setDetail(null); router.push(`/investigate?event=${detail.id}`); }} className="w-full mt-2 rounded-md px-3 py-2 text-xs font-semibold bg-foreground text-background inline-flex items-center justify-center gap-2"><Icon icon="heroicons-outline:magnifying-glass-circle" />Investigate this face</button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
