"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Icon } from "@iconify/react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Button, ConfirmDialog, Modal } from "@/web/kit";
import { api, apiError, fileUrl, tokens } from "@/web/api";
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
  const PAGE_SIZE = 100;
  const [page, setPage] = useState(0);
  const { data, isLoading } = useQuery({
    queryKey: ["frs-events", page],
    queryFn: () => api.get("/frs/events", { params: { limit: PAGE_SIZE, offset: page * PAGE_SIZE } }).then((r) => r.data),
    refetchInterval: 30000, // slow safety-net; the SSE stream is the real-time path
    keepPreviousData: true,
  });
  const events = data?.items || [];
  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  // Clamp the page ONLY on a real shrink (after deletes) — guarded by total>0 so a
  // transient empty/loading response (total momentarily 0 → totalPages 1) can never
  // yank the user back to page 1 while they're browsing history.
  useEffect(() => { if (total > 0 && page > totalPages - 1) setPage(totalPages - 1); }, [totalPages, page, total]);
  const [selected, setSelected] = useState(null); // event shown in the detail modal

  // ── selection / delete ──
  const [selectMode, setSelectMode] = useState(false);
  const [picked, setPicked] = useState(() => new Set()); // row ids checked for bulk delete
  const [confirm, setConfirm] = useState(null);          // drives ConfirmDialog
  const invalidate = () => qc.invalidateQueries({ queryKey: ["frs-events"] });

  const togglePick = (id) =>
    setPicked((prev) => { const n = new Set(prev); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const exitSelect = () => { setSelectMode(false); setPicked(new Set()); };

  const delOne = useMutation({
    mutationFn: (id) => api.delete(`/frs/events/${id}`),
    onSuccess: () => { invalidate(); toast.success("Event deleted"); },
    onError: (e) => toast.error(apiError(e)),
  });
  const delBulk = useMutation({
    mutationFn: (body) => api.post("/frs/events/delete", body).then((r) => r.data),
    onSuccess: (d) => { invalidate(); exitSelect(); toast.success(`Deleted ${d.deleted} event${d.deleted === 1 ? "" : "s"}`); },
    onError: (e) => toast.error(apiError(e)),
  });

  const askDeleteOne = (e) => setConfirm({
    title: "Delete event",
    message: `Delete this event for "${e.name || e.person_id || "Unknown"}"? Its face vector and crop are also removed.`,
    confirmLabel: "Delete",
    icon: "heroicons-outline:trash",
    onConfirm: () => { delOne.mutate(e.id, { onSuccess: () => { if (selected?.id === e.id) setSelected(null); } }); setConfirm(null); },
  });
  const askDeletePicked = () => setConfirm({
    title: "Delete selected events",
    message: `Permanently delete ${picked.size} selected event${picked.size === 1 ? "" : "s"} (with their face vectors and crops)?`,
    confirmLabel: `Delete ${picked.size}`,
    icon: "heroicons-outline:trash",
    onConfirm: () => { delBulk.mutate({ ids: [...picked] }); setConfirm(null); },
  });
  const askDeleteAll = () => setConfirm({
    title: "Delete ALL events",
    message: `This permanently deletes ALL ${total} FRS events, their face vectors and crops. This cannot be undone.`,
    confirmLabel: "Delete everything",
    icon: "heroicons-outline:exclamation-triangle",
    onConfirm: () => { delBulk.mutate({ all: true }); setConfirm(null); },
  });

  // Auto-refresh the grid ONLY while the user is on page 1 (the newest-first live
  // view). Once they page back into history, freeze the list so their place holds —
  // otherwise the constant Eocortex stream refetches + reshuffles the offset window
  // under them, which felt like "jumping back to page 1". pageRef keeps the live
  // handler reading the CURRENT page without re-opening the EventSource each page
  // change; a short debounce collapses bursts so a busy feed doesn't hammer the query.
  const pageRef = useRef(page);
  useEffect(() => { pageRef.current = page; }, [page]);
  const refreshTimer = useRef(null);

  // SSE: pop a toast for each NEW face the instant it lands + refresh the grid.
  const seenRef = useRef(new Set());
  const toastCooldownRef = useRef(false); // rate-limit the pop-up on a busy feed
  useEffect(() => {
    const token = tokens.access;
    if (!token) return undefined;
    const es = new EventSource(`${_sseBase()}/api/v1/frs/events/stream?token=${encodeURIComponent(token)}`);
    es.onmessage = (msg) => {
      let e;
      try { e = JSON.parse(msg.data); } catch { return; }
      if (!e?.id || seenRef.current.has(e.id)) return;
      seenRef.current.add(e.id);
      // Only the live (first) page auto-updates; history stays put. Debounced.
      if (pageRef.current === 0 && !refreshTimer.current) {
        refreshTimer.current = setTimeout(() => {
          refreshTimer.current = null;
          qc.invalidateQueries({ queryKey: ["frs-events"] });
        }, 1200);
      }
      // Rate-limit: on a busy Eocortex feed faces land many-per-second. Show at most
      // one pop-up every 2.5s so the notifications don't flood the screen. It renders
      // TOP-CENTER (not bottom-right) so it never sits on top of the pagination
      // controls, and carries an explicit ✕ so it can be dismissed at once.
      if (toastCooldownRef.current) return;
      toastCooldownRef.current = true;
      setTimeout(() => { toastCooldownRef.current = false; }, 2500);
      toast.custom(
        (tid) => (
          <div className="relative flex items-center gap-3 rounded-lg border border-card-border bg-card shadow-2xl p-2.5 pr-9 w-[330px]">
            <div
              onClick={() => { toast.dismiss(tid); setSelected(e); }}
              className="flex items-center gap-3 flex-1 min-w-0 cursor-pointer"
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
            </div>
            <button
              type="button"
              aria-label="Dismiss"
              onClick={(ev) => { ev.stopPropagation(); toast.dismiss(tid); }}
              className="absolute top-1.5 right-1.5 h-6 w-6 rounded-md text-muted hover:text-foreground hover:bg-hover transition flex items-center justify-center"
            >
              <Icon icon="heroicons-outline:x-mark" className="text-base" />
            </button>
          </div>
        ),
        { duration: 4000, position: "top-center" },
      );
    };
    return () => { es.close(); if (refreshTimer.current) { clearTimeout(refreshTimer.current); refreshTimer.current = null; } };
  }, [qc, router]);

  const allPicked = events.length > 0 && picked.size === events.length;

  return (
    <div className="flex flex-col min-h-0 h-full">
      <div className="flex items-center justify-between px-1 pb-3 gap-3">
        <div className="flex items-center gap-2">
          <span className="text-sm font-semibold text-foreground uppercase tracking-wider">{total} FRS EVENTS</span>
          <span className="inline-flex items-center gap-1 rounded-full border border-card-border bg-hover px-2 py-0.5 text-[10px] uppercase tracking-widest text-emerald-400">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" /> Live
          </span>
        </div>

        {/* actions */}
        {events.length > 0 && (
          selectMode ? (
            <div className="flex items-center gap-2">
              <span className="text-[11px] text-muted">{picked.size} selected</span>
              <button onClick={() => setPicked(allPicked ? new Set() : new Set(events.map((e) => e.id)))} className="text-[11px] text-muted hover:text-foreground transition">{allPicked ? "Clear all" : "Select all"}</button>
              <Button variant="danger" icon="heroicons-outline:trash" disabled={picked.size === 0 || delBulk.isPending} onClick={askDeletePicked} className="!py-1.5 !px-2.5 text-xs">Delete{picked.size ? ` (${picked.size})` : ""}</Button>
              <button onClick={askDeleteAll} className="text-[11px] text-red-400 hover:text-red-300 transition">Delete all</button>
              <Button variant="secondary" onClick={exitSelect} className="!py-1.5 !px-2.5 text-xs">Done</Button>
            </div>
          ) : (
            <div className="flex items-center gap-3">
              <span className="hidden md:inline text-[10px] uppercase tracking-widest text-muted">Select a face and press “Investigate” to trace it</span>
              <Button variant="secondary" icon="heroicons-outline:check-circle" onClick={() => setSelectMode(true)} className="!py-1.5 !px-2.5 text-xs">Select</Button>
            </div>
          )
        )}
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
            {events.map((e) => {
              const isPicked = picked.has(e.id);
              return (
                <article key={e.id} className={`group rounded-lg border bg-card overflow-hidden transition ${isPicked ? "border-foreground ring-2 ring-foreground" : "border-card-border hover:border-foreground/25"}`}>
                  <div
                    className={`relative aspect-square ${selectMode ? "cursor-pointer" : ""}`}
                    onClick={selectMode ? () => togglePick(e.id) : undefined}
                  >
                    <div className="h-full w-full bg-black/40 overflow-hidden flex items-center justify-center">
                      {e.crop_url ? <img src={fileUrl(e.crop_url)} alt="" loading="lazy" decoding="async" className="h-full w-full object-cover" /> : <Icon icon="heroicons-outline:user" className="text-2xl text-muted" />}
                    </div>

                    {/* select checkbox (select mode) */}
                    {selectMode ? (
                      <span className={`absolute top-1.5 left-1.5 h-5 w-5 rounded-md border flex items-center justify-center ${isPicked ? "bg-foreground border-foreground text-background" : "bg-black/55 border-white/60 text-transparent"}`}>
                        <Icon icon="heroicons-solid:check" className="text-[13px]" />
                      </span>
                    ) : (
                      <>
                        <span className="absolute top-1.5 left-1.5 rounded bg-black/55 backdrop-blur-sm px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wider text-white/90 group-hover:opacity-0 transition">FRS</span>
                        {/* hover trash — single delete */}
                        <button
                          type="button"
                          title="Delete event"
                          onClick={(ev) => { ev.stopPropagation(); askDeleteOne(e); }}
                          className="absolute top-1 left-1 h-6 w-6 rounded-md bg-black/60 backdrop-blur-sm text-white/80 hover:bg-red-600 hover:text-white opacity-0 group-hover:opacity-100 transition flex items-center justify-center"
                        >
                          <Icon icon="heroicons-outline:trash" className="text-[13px]" />
                        </button>
                      </>
                    )}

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
                    onClick={() => (selectMode ? togglePick(e.id) : setSelected(e))}
                    className="w-full px-2 py-1 text-[10px] font-semibold text-muted hover:text-background hover:bg-foreground transition flex items-center justify-center gap-1 border-t border-card-border"
                  >
                    <Icon icon={selectMode ? "heroicons-outline:check" : "heroicons-outline:eye"} className="text-[11px]" />{selectMode ? (isPicked ? "Selected" : "Select") : "View"}
                  </button>
                </article>
              );
            })}
          </div>
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between px-1 pt-3 shrink-0 border-t border-card-border mt-2">
          <span className="text-[11px] text-muted">
            Showing {total === 0 ? 0 : page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} of {total}
          </span>
          <div className="flex items-center gap-1.5">
            <button onClick={() => setPage(0)} disabled={page === 0} className="px-2 py-1 rounded-md text-[11px] text-muted hover:text-foreground hover:bg-hover disabled:opacity-40 disabled:pointer-events-none transition">« First</button>
            <button onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0} className="px-2.5 py-1 rounded-md text-xs border border-card-border text-foreground hover:bg-hover disabled:opacity-40 disabled:pointer-events-none transition">Prev</button>
            <span className="px-2 text-xs text-muted tabular-nums">Page {page + 1} / {totalPages}</span>
            <button onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))} disabled={page >= totalPages - 1} className="px-2.5 py-1 rounded-md text-xs border border-card-border text-foreground hover:bg-hover disabled:opacity-40 disabled:pointer-events-none transition">Next</button>
            <button onClick={() => setPage(totalPages - 1)} disabled={page >= totalPages - 1} className="px-2 py-1 rounded-md text-[11px] text-muted hover:text-foreground hover:bg-hover disabled:opacity-40 disabled:pointer-events-none transition">Last »</button>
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
              <div className="flex gap-2 mt-2">
                <button
                  type="button"
                  onClick={() => { const id = selected.id; setSelected(null); router.push(`/investigate?event=${id}`); }}
                  className="flex-1 rounded-md px-3 py-2 text-xs font-semibold bg-foreground text-background inline-flex items-center justify-center gap-2"
                >
                  <Icon icon="heroicons-outline:magnifying-glass-circle" />Investigate this face
                </button>
                <button
                  type="button"
                  onClick={() => askDeleteOne(selected)}
                  className="rounded-md px-3 py-2 text-xs font-semibold border border-red-500/40 text-red-400 hover:bg-red-500/10 inline-flex items-center justify-center gap-2"
                >
                  <Icon icon="heroicons-outline:trash" />Delete
                </button>
              </div>
            </div>
          </div>
        )}
      </Modal>

      {/* Themed confirm for all destructive actions */}
      <ConfirmDialog state={confirm} pending={delOne.isPending || delBulk.isPending} onClose={() => setConfirm(null)} />
    </div>
  );
}
