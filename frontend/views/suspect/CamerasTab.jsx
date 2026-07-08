"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Icon } from "@iconify/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { Badge, Button, ConfirmDialog, EmptyState, Input, Modal, Select, Spinner, Toggle } from "@/web/kit";
import { api, apiError, fileUrl } from "@/web/api";

import { CAM_ANALYZE_RES, CAM_HWACCEL, CAM_STATUS_COLOR } from "./shared";

const round = (n) => Math.round(n * 1000) / 1000;
const arr = (v) => (Array.isArray(v) ? v : []);

// ── ROI editor ────────────────────────────────────────────────────────────────
// A polygon over the camera's reference snapshot, stored as normalised (0..1)
// [[x,y],...] so it's resolution-independent. Only detections whose foot point is
// inside are indexed (empty = the whole frame). Click to add a corner, drag to move,
// Undo/Clear from the toolbar.
function RoiEditor({ value, onChange, bg }) {
  const points = arr(value);
  const wrapRef = useRef(null);
  const [dragIdx, setDragIdx] = useState(null);
  const color = "#38bdf8";

  const toNorm = (e) => {
    const box = wrapRef.current?.getBoundingClientRect();
    if (!box || !box.width || !box.height) return null;
    return [
      round(Math.min(1, Math.max(0, (e.clientX - box.left) / box.width))),
      round(Math.min(1, Math.max(0, (e.clientY - box.top) / box.height))),
    ];
  };
  const addPoint = (e) => { if (dragIdx === null) { const p = toNorm(e); if (p) onChange([...points, p]); } };

  useEffect(() => {
    if (dragIdx === null) return;
    const move = (e) => { const p = toNorm(e); if (p) onChange(points.map((q, i) => (i === dragIdx ? p : q))); };
    const up = () => setDragIdx(null);
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
  }, [dragIdx, points, onChange]); // eslint-disable-line react-hooks/exhaustive-deps

  const poly = points.map((p) => `${p[0] * 100},${p[1] * 100}`).join(" ");
  return (
    <div>
      <div className="flex items-center justify-between mb-1.5">
        <span className="text-xs font-medium text-muted">Region of interest — {points.length} point{points.length === 1 ? "" : "s"} {points.length === 0 ? "(whole frame)" : ""}</span>
        <div className="flex items-center gap-1.5">
          <button type="button" onClick={() => onChange(points.slice(0, -1))} disabled={!points.length}
            className="text-xs px-2 py-1 rounded border border-card-border text-muted hover:text-foreground disabled:opacity-40">Undo</button>
          <button type="button" onClick={() => onChange([])} disabled={!points.length}
            className="text-xs px-2 py-1 rounded border border-card-border text-red-500 hover:text-red-400 disabled:opacity-40">Clear</button>
        </div>
      </div>
      <div ref={wrapRef} onClick={addPoint}
        className="relative aspect-video w-full overflow-hidden rounded-lg border border-card-border bg-black/40 cursor-crosshair select-none"
        style={bg ? { backgroundImage: `url(${bg})`, backgroundSize: "cover", backgroundPosition: "center" } : undefined}>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
          {points.length > 1 && <polygon points={poly} fill={`${color}2e`} stroke={color} strokeWidth="0.4" />}
          {points.map((p, i) => (
            <circle key={i} cx={p[0] * 100} cy={p[1] * 100} r="1.4" fill={color} stroke="#fff" strokeWidth="0.3"
              className="cursor-move" onMouseDown={(e) => { e.stopPropagation(); setDragIdx(i); }} onClick={(e) => e.stopPropagation()} />
          ))}
        </svg>
        {!bg && (
          <div className="absolute inset-0 flex items-center justify-center pointer-events-none px-4 text-center">
            <span className="text-xs text-muted">Test the camera to capture a reference frame, then click to draw the region.</span>
          </div>
        )}
      </div>
      <p className="text-[11px] text-muted mt-1">Only people/objects inside the region are indexed. Leave empty to index the whole frame.</p>
    </div>
  );
}

// Server camera → editable draft. Indexing (`index_enabled`) is included so a
// pristine pane always mirrors the DB, but it is persisted by its OWN immediate PUT
// (see toggleIndex) — never bundled into a config save that could carry a stale value.
function draftOf(c) {
  return {
    name: c.name || "", rtsp_url: c.rtsp_url || "", location: c.location || "",
    hw_accel: c.hw_accel || "none",
    index_enabled: !!c.index_enabled, enabled: !!c.enabled,
    person_conf: c.person_conf ?? 0.4,
    fps: c.fps ?? 10,
    analyze_width: c.analyze_width ?? 0,
    roi: Array.isArray(c.roi) ? c.roi : [],
  };
}

// Small labelled toggle row used inside the config groups.
function ToggleRow({ title, desc, checked, onChange }) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-md border border-card-border px-3 py-2.5">
      <div className="min-w-0">
        <div className="text-sm font-medium text-foreground">{title}</div>
        {desc && <div className="text-xs text-muted mt-0.5">{desc}</div>}
      </div>
      <Toggle checked={checked} onChange={onChange} />
    </div>
  );
}

// ── Right pane: the selected camera's configuration ───────────────────────────
function CameraConfigPanel({ camera, qc, onDeleted }) {
  const [draft, setDraft] = useState(() => draftOf(camera));
  const [confirmDel, setConfirmDel] = useState(false);
  // Snapshot (JSON) of the SERVER state the current draft was last seeded from.
  // Lets us tell a pristine pane (safe to adopt fresh server values) apart from one
  // with unsaved edits — so background polling never clobbers an in-flight edit, yet
  // an idle pane always tracks the server's real value (e.g. index_enabled).
  const seededRef = useRef(JSON.stringify(draftOf(camera)));
  const reseed = (c) => { const s = draftOf(c); seededRef.current = JSON.stringify(s); setDraft(s); };

  // Re-seed from the server when a DIFFERENT camera is selected OR the server value
  // changes while the pane is pristine — guarantees the draft never holds a STALE
  // `index_enabled` (or any field) that a later save would wrongly persist.
  useEffect(() => {
    const server = draftOf(camera);
    const serverStr = JSON.stringify(server);
    if (serverStr === seededRef.current) return; // server unchanged since last seed
    setDraft((cur) => {
      const pristine = JSON.stringify(cur) === seededRef.current;
      seededRef.current = serverStr;
      return pristine ? server : cur; // keep unsaved edits; otherwise track the server
    });
  }, [camera]); // eslint-disable-line react-hooks/exhaustive-deps

  const patch = useMutation({
    mutationFn: (b) => api.put(`/suspect/cameras/${camera.id}`, b),
    // Re-seed the draft from the SERVER's response so the pane mirrors exactly what
    // was persisted — no field can drift to a stale value a later save reverts.
    onSuccess: (r) => { toast.success("Camera saved"); if (r?.data) reseed(r.data); qc.invalidateQueries({ queryKey: ["suspect-cameras"] }); },
    onError: (e) => toast.error(apiError(e)),
  });
  // "Indexing" is toggled via its OWN immediate PUT — never bundled into a config
  // save. A config save can't carry a stale index_enabled, and the toggle persists
  // the instant it's flipped (re-seeding the draft from the server response).
  const toggleIndex = useMutation({
    mutationFn: (v) => api.put(`/suspect/cameras/${camera.id}`, { index_enabled: v }),
    onSuccess: (r) => { if (r?.data) reseed(r.data); qc.invalidateQueries({ queryKey: ["suspect-cameras"] }); toast.success(r?.data?.index_enabled ? "Indexing on" : "Indexing off"); },
    onError: (e) => toast.error(apiError(e)),
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/suspect/cameras/${camera.id}`),
    onSuccess: () => { toast.success("Camera deleted"); qc.invalidateQueries({ queryKey: ["suspect-cameras"] }); onDeleted(); },
    onError: (e) => toast.error(apiError(e)),
  });
  const test = useMutation({
    mutationFn: () => api.post(`/suspect/cameras/${camera.id}/test`),
    onSuccess: (r) => { r.data.status === "online" ? toast.success("Camera reachable — frame captured") : toast.error(r.data.last_error || "Camera unreachable"); qc.invalidateQueries({ queryKey: ["suspect-cameras"] }); },
    onError: (e) => toast.error(apiError(e)),
  });

  const set = (k, v) => setDraft((d) => ({ ...d, [k]: v }));
  const base = draftOf(camera);
  const dirty = JSON.stringify(draft) !== JSON.stringify(base);
  const valid = draft.name.trim() && draft.rtsp_url.trim();
  const RESTART_KEYS = ["rtsp_url", "fps", "person_conf", "hw_accel", "analyze_width", "index_enabled", "roi"];
  const willRestart = draft.index_enabled && dirty && RESTART_KEYS.some((k) => JSON.stringify(draft[k]) !== JSON.stringify(base[k]));

  function save() {
    if (!valid) return;
    patch.mutate({
      name: draft.name.trim(), rtsp_url: draft.rtsp_url.trim(), location: draft.location || null,
      hw_accel: draft.hw_accel, enabled: draft.enabled,
      person_conf: Number(draft.person_conf), fps: Number(draft.fps),
      analyze_width: Number(draft.analyze_width),
      roi: Array.isArray(draft.roi) ? draft.roi : [],
    });
  }

  return (
    <div className="rounded-xl border border-card-border bg-card flex flex-col h-full overflow-hidden">
      {/* header */}
      <div className="flex items-center justify-between gap-3 border-b border-card-border p-4 shrink-0">
        <div className="min-w-0">
          <div className="font-semibold text-foreground truncate">{camera.name}</div>
          <div className="flex items-center gap-2 mt-0.5">
            <Badge color={CAM_STATUS_COLOR[camera.status] || "slate"}>{camera.status}</Badge>
            <Badge color={camera.index_enabled ? "green" : "slate"}>{camera.index_enabled ? "Indexing on" : "Indexing off"}</Badge>
            {camera.last_error && <span className="text-xs text-red-500 truncate max-w-[240px]" title={camera.last_error}>{camera.last_error}</span>}
          </div>
        </div>
        <Button variant="secondary" icon="heroicons-outline:signal" disabled={test.isPending} onClick={() => test.mutate()}>
          {test.isPending ? "Testing…" : "Test"}
        </Button>
      </div>

      <div className="p-4 grid grid-cols-1 xl:grid-cols-2 gap-x-6 gap-y-5 flex-1 overflow-y-auto">
        {/* left inner column: all settings */}
        <div className="space-y-5">
          <section className="space-y-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Source</h4>
            <Input label="Name" value={draft.name} onChange={(e) => set("name", e.target.value)} />
            <Input label="RTSP URL" value={draft.rtsp_url} onChange={(e) => set("rtsp_url", e.target.value)} placeholder="rtsp://user:pass@host:554/stream" />
            <Input label="Location" value={draft.location} onChange={(e) => set("location", e.target.value)} placeholder="Main lobby" />
          </section>

          <section className="space-y-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Indexing</h4>
            <ToggleRow title="Index this camera" desc="Detect people and objects, and add their attributes to the search archive." checked={draft.index_enabled} onChange={(v) => { set("index_enabled", v); toggleIndex.mutate(v); }} />
          </section>

          <section className="space-y-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Detection quality</h4>
            <Input label="Detection confidence" type="number" step="0.05" min="0.1" max="0.9" value={draft.person_conf} onChange={(e) => set("person_conf", e.target.value)}
              hint="Confidence floor for indexed detections. Lower catches far/small subjects (more false positives)." />
          </section>

          <section className="space-y-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Stream</h4>
            <div className="grid grid-cols-2 gap-3">
              <Input label="Analyze FPS" type="number" step="1" min="1" max="15" value={draft.fps} onChange={(e) => set("fps", e.target.value)}
                hint="Frames analysed per second. Higher = more captures, more CPU." />
              <Select label="Decode" options={CAM_HWACCEL} value={draft.hw_accel} onChange={(e) => set("hw_accel", e.target.value)} />
            </div>
            <Select label="Analyze resolution" options={CAM_ANALYZE_RES} value={String(draft.analyze_width)} onChange={(e) => set("analyze_width", Number(e.target.value))} />
            <p className="text-xs text-muted">
              High-resolution cameras are downscaled for analysis to save CPU — with Decode = NVDEC the resize runs on the GPU.
              720p–1080p keeps full accuracy for room-scale views.
            </p>
          </section>

          <div className="flex items-center justify-between rounded-md border border-card-border px-3 py-2.5">
            <div><span className="text-sm font-medium text-foreground">Camera enabled</span><div className="text-xs text-muted">Disable to stop streaming without deleting.</div></div>
            <Toggle checked={draft.enabled} onChange={(v) => set("enabled", v)} />
          </div>
        </div>

        {/* right inner column: ROI on the reference frame (pinned to the top) */}
        <div className="space-y-4">
          <section className="space-y-2">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Region of interest</h4>
            <RoiEditor value={draft.roi} onChange={(v) => set("roi", v)} bg={camera.snapshot_url ? fileUrl(camera.snapshot_url) : null} />
          </section>

          {willRestart && (
            <div className="flex items-start gap-2 rounded-md bg-amber-500/10 border border-amber-500/30 px-3 py-2 text-xs text-amber-600 dark:text-amber-400">
              <Icon icon="heroicons-outline:arrow-path" className="mt-0.5 shrink-0" />
              Changing stream or detection parameters restarts this camera's worker (a few seconds of downtime) so the new settings take effect.
            </div>
          )}
        </div>
      </div>

      {/* actions */}
      <div className="flex items-center justify-between border-t border-card-border p-4 shrink-0">
        <Button variant="ghost" className="text-red-500 hover:text-red-400" icon="heroicons-outline:trash" onClick={() => setConfirmDel(true)}>Delete</Button>
        <Button variant="primary" disabled={!dirty || !valid || patch.isPending} onClick={save}>{patch.isPending ? "Saving…" : "Save changes"}</Button>
      </div>

      <ConfirmDialog
        state={confirmDel ? { title: "Delete camera", message: <>Delete <strong>{camera.name}</strong>? This removes the camera and stops its worker.</>, confirmLabel: "Delete camera", onConfirm: () => remove.mutate() } : null}
        onClose={() => setConfirmDel(false)} pending={remove.isPending} />
    </div>
  );
}

// ── Cameras tab: master–detail split ──────────────────────────────────────────
const EMPTY_CREATE = { name: "", rtsp_url: "", location: "" };

export default function CamerasTab() {
  const qc = useQueryClient();
  const [openCreate, setOpenCreate] = useState(false);
  const [createForm, setCreateForm] = useState(EMPTY_CREATE);
  const [selectedId, setSelectedId] = useState(null);
  const [search, setSearch] = useState("");

  // Keep the list fresh so the detail pane's index_enabled can't silently go stale
  // against the DB (a pristine pane re-seeds from these fresh values).
  const cams = useQuery({
    queryKey: ["suspect-cameras"],
    queryFn: () => api.get("/suspect/cameras").then((r) => r.data),
    refetchInterval: 15000,
    refetchOnWindowFocus: true,
  });
  const list = cams.data || [];
  const online = list.filter((c) => c.status === "online").length;
  const indexing = list.filter((c) => c.index_enabled).length;

  // Keep a valid selection: default to the first camera; clear if it vanishes.
  useEffect(() => {
    if (!list.length) { if (selectedId) setSelectedId(null); return; }
    if (!list.some((c) => c.id === selectedId)) setSelectedId(list[0].id);
  }, [list, selectedId]);
  const selected = useMemo(() => list.find((c) => c.id === selectedId) || null, [list, selectedId]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? list.filter((c) => `${c.name} ${c.location || ""}`.toLowerCase().includes(q)) : list;
  }, [list, search]);

  const create = useMutation({
    mutationFn: (b) => api.post("/suspect/cameras", b),
    onSuccess: (r) => {
      toast.success("Camera added — configure it to turn indexing on");
      qc.invalidateQueries({ queryKey: ["suspect-cameras"] });
      setOpenCreate(false); setCreateForm(EMPTY_CREATE);
      if (r?.data?.id) setSelectedId(r.data.id);
    },
    onError: (e) => toast.error(apiError(e)),
  });
  const createValid = createForm.name.trim() && createForm.rtsp_url.trim();

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <div className="text-sm text-muted">
          Cameras · {list.length}
          {list.length > 0 && <> · <span className="text-green-500">{online} online</span> · <span className="text-foreground">{indexing} indexing</span></>}
        </div>
        <Button variant="success" icon="heroicons-outline:plus" onClick={() => { setCreateForm(EMPTY_CREATE); setOpenCreate(true); }}>Add camera</Button>
      </div>

      {cams.isLoading ? (
        <div className="flex justify-center py-20"><Spinner /></div>
      ) : list.length === 0 ? (
        <EmptyState icon="heroicons-outline:video-camera" title="No cameras yet" subtitle="Add an RTSP source, then configure it and turn indexing on." action={<Button variant="success" icon="heroicons-outline:plus" onClick={() => setOpenCreate(true)}>Add camera</Button>} />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-[2fr_8fr] gap-4 lg:h-[calc(100vh-200px)]">
          {/* LEFT — camera list */}
          <div className="rounded-xl border border-card-border bg-card overflow-hidden flex flex-col lg:h-full min-h-[280px]">
            <div className="p-2.5 border-b border-card-border shrink-0">
              <div className="relative">
                <Icon icon="heroicons-outline:magnifying-glass" className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted text-sm" />
                <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search cameras"
                  className="w-full rounded-md border border-field bg-transparent pl-8 pr-2 py-1.5 text-sm text-foreground placeholder:text-muted outline-none transition focus:border-muted" />
              </div>
            </div>
            <div className="flex-1 overflow-y-auto">
              {filtered.length === 0 ? (
                <div className="px-3 py-8 text-center text-xs text-muted">No cameras match “{search}”.</div>
              ) : filtered.map((c) => {
                const sel = c.id === selectedId;
                return (
                  <button key={c.id} onClick={() => setSelectedId(c.id)}
                    className={`w-full text-left flex gap-3 items-center px-3 py-2.5 border-b border-card-border/60 transition ${sel ? "bg-primary/10" : "hover:bg-hover/50"}`}>
                    <div className="relative h-11 w-16 shrink-0 rounded-md overflow-hidden bg-black/40 flex items-center justify-center">
                      {c.snapshot_url ? <img src={fileUrl(c.snapshot_url)} alt="" className="h-full w-full object-cover" />
                        : <Icon icon="heroicons-outline:video-camera-slash" className="text-muted" />}
                      <span className={`absolute bottom-0.5 left-0.5 h-1.5 w-1.5 rounded-full ${c.status === "online" ? "bg-green-500" : c.status === "error" ? "bg-red-500" : "bg-slate-500"}`} />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className={`text-sm truncate ${sel ? "font-semibold text-foreground" : "text-foreground"}`}>{c.name}</div>
                      <div className="text-xs text-muted truncate">{c.location || "—"}</div>
                    </div>
                    {c.index_enabled
                      ? <Icon icon="heroicons-solid:circle-stack" className="text-green-500 text-sm shrink-0" title="Indexing on" />
                      : <span className="text-[10px] text-muted shrink-0">off</span>}
                  </button>
                );
              })}
            </div>
          </div>

          {/* RIGHT — selected camera config */}
          <div className="lg:h-full min-h-0">
            {selected ? (
              <CameraConfigPanel key={selected.id} camera={selected} qc={qc} onDeleted={() => setSelectedId(null)} />
            ) : (
              <div className="rounded-xl border border-dashed border-card-border lg:h-full flex flex-col items-center justify-center p-16 text-center text-sm text-muted">
                <Icon icon="heroicons-outline:cog-6-tooth" className="text-3xl mx-auto mb-2 opacity-60" />
                Select a camera to configure its parameters.
              </div>
            )}
          </div>
        </div>
      )}

      {/* Simple onboarding — params live in the detail pane. */}
      <Modal open={openCreate} onClose={() => setOpenCreate(false)} title="Add camera"
        footer={<><Button variant="secondary" onClick={() => setOpenCreate(false)}>Cancel</Button><Button variant="success" disabled={!createValid || create.isPending} onClick={() => create.mutate({ name: createForm.name.trim(), rtsp_url: createForm.rtsp_url.trim(), location: createForm.location || null })}>{create.isPending ? "Adding…" : "Add camera"}</Button></>}>
        <div className="space-y-4">
          <Input label="Name" value={createForm.name} onChange={(e) => setCreateForm({ ...createForm, name: e.target.value })} placeholder="e.g. Lobby entrance" autoFocus />
          <Input label="RTSP URL" value={createForm.rtsp_url} onChange={(e) => setCreateForm({ ...createForm, rtsp_url: e.target.value })} placeholder="rtsp://user:pass@host:554/stream" />
          <Input label="Location" value={createForm.location} onChange={(e) => setCreateForm({ ...createForm, location: e.target.value })} placeholder="Main lobby" />
          <p className="text-xs text-muted">The camera is added with indexing <strong>off</strong>. Configure parameters in the detail pane, then turn indexing on.</p>
        </div>
      </Modal>
    </div>
  );
}
