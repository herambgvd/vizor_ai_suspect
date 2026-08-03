"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Icon } from "@iconify/react";

import { api, apiError, fileUrl } from "@/web/api";
import { Select } from "@/web/kit";

import {
  ACCESSORIES, BOTTOM_TYPES, DEFAULT_BOTTOM_RGB, DEFAULT_TOP_RGB,
  fmtTime, OBJECT_TYPES, PALETTE, TOP_TYPES,
} from "./shared";

// ── Person silhouette — click upper/lower to select; fill shows the chosen colour.
function Silhouette({ region, onRegion, topFill, bottomFill }) {
  const ring = (r) => (region === r ? "var(--foreground)" : "var(--card-border)");
  const base = "var(--hover)";
  return (
    <svg viewBox="0 0 120 220" className="h-full w-auto" role="img" aria-label="Suspect silhouette">
      <circle cx="60" cy="26" r="18" fill={base} stroke="var(--card-border)" strokeWidth="2" />
      <g onClick={() => onRegion("top")} style={{ cursor: "pointer" }}>
        <path d="M60 46 C44 46 36 52 32 62 L22 104 L34 110 L42 86 L42 132 L78 132 L78 86 L86 110 L98 104 L88 62 C84 52 76 46 60 46 Z"
          fill={topFill || base} stroke={ring("top")} strokeWidth={region === "top" ? 3 : 2} />
      </g>
      <g onClick={() => onRegion("bottom")} style={{ cursor: "pointer" }}>
        <path d="M42 132 L42 206 L56 206 L60 150 L64 206 L78 206 L78 132 Z"
          fill={bottomFill || base} stroke={ring("bottom")} strokeWidth={region === "bottom" ? 3 : 2} />
      </g>
    </svg>
  );
}

function Badge({ children, swatch }) {
  return (
    <span className="inline-flex items-center gap-1 rounded border border-card-border bg-hover px-2 py-0.5 text-[10px] uppercase tracking-wider text-muted">
      {swatch ? <span className="h-2.5 w-2.5 rounded-full border border-card-border" style={{ backgroundColor: swatch }} /> : null}
      {children}
    </span>
  );
}

const L = "block text-[10px] uppercase tracking-wider text-muted mb-1";
const FIELD = "h-8 w-full rounded-md border border-card-border bg-hover/40 px-2.5 text-xs text-foreground outline-none transition focus:border-foreground/30 focus:bg-hover";

export default function SearchTab() {
  const [file, setFile] = useState(null);
  const [objectType, setObjectType] = useState("person");
  const [region, setRegion] = useState("top");
  const [showMore, setShowMore] = useState(false);

  const [topType, setTopType] = useState("any");
  const [topUseColor, setTopUseColor] = useState(false);
  const [topRgb, setTopRgb] = useState(DEFAULT_TOP_RGB);
  const [bottomType, setBottomType] = useState("any");
  const [bottomUseColor, setBottomUseColor] = useState(false);
  const [bottomRgb, setBottomRgb] = useState(DEFAULT_BOTTOM_RGB);
  const [accessories, setAccessories] = useState(() => new Set());

  const [confidence, setConfidence] = useState(72);   // whole-number percent (0–100)
  const [selectedCams, setSelectedCams] = useState(() => new Set());
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  const [results, setResults] = useState([]);
  const [searched, setSearched] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [job, setJob] = useState(null);
  const [detail, setDetail] = useState(null);   // result opened in the detail modal

  const cams = useQuery({ queryKey: ["suspect-cameras"], queryFn: () => api.get("/suspect/cameras").then((r) => r.data) });
  const cameras = cams.data || [];

  const previewUrl = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => { if (previewUrl) URL.revokeObjectURL(previewUrl); }, [previewUrl]);

  const isPerson = objectType === "person";
  const topFill = topUseColor ? topRgb : null;
  const bottomFill = bottomUseColor ? bottomRgb : null;
  const camIds = useMemo(() => Array.from(selectedCams).join(","), [selectedCams]);

  const hasAttr = useMemo(() => {
    if (isPerson && (topType !== "any" || bottomType !== "any" || topUseColor || bottomUseColor || accessories.size > 0)) return true;
    return !!(camIds || from || to);
  }, [isPerson, topType, bottomType, topUseColor, bottomUseColor, accessories, camIds, from, to]);

  const toggleAcc = (k) => setAccessories((p) => { const n = new Set(p); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const toggleCam = (id) => setSelectedCams((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const paint = (hex) => { if (region === "top") { setTopRgb(hex); setTopUseColor(true); } else { setBottomRgb(hex); setBottomUseColor(true); } };

  function buildForm() {
    const f = new FormData();
    if (file) f.append("reference", file);
    f.append("object_type", objectType);
    f.append("min_confidence", String((Number(confidence) || 0) / 100));
    if (camIds) f.append("camera_ids", camIds);
    if (from) f.append("start_time", from);
    if (to) f.append("end_time", to);
    if (isPerson) {
      if (topType !== "any") f.append("top_type", topType);
      if (bottomType !== "any") f.append("bottom_type", bottomType);
      if (topUseColor) f.append("top_rgb", topRgb);
      if (bottomUseColor) f.append("bottom_rgb", bottomRgb);
      if (accessories.size) f.append("accessories", Array.from(accessories).join(","));
    }
    return f;
  }

  async function submit(e) {
    e.preventDefault();
    setError("");
    // A plain search with no filters is valid — it returns the full event list
    // (most-recent detections of the selected object type), like a normal event log.
    try {
      setLoading(true); setSearched(true);
      const r = await api.post("/suspect/search", buildForm());
      setResults(r.data.items || []);
    } catch (err) { setError(apiError(err)); } finally { setLoading(false); }
  }

  async function findSimilar(res) {
    setError("");
    try {
      setLoading(true); setSearched(true);
      const f = new FormData();
      f.append("object_type", res.object_type || objectType);
      f.append("min_confidence", String((Number(confidence) || 0) / 100));
      if (camIds) f.append("camera_ids", camIds);
      const r = await api.post(`/suspect/results/${res.id}/search-similar`, f);
      setResults(r.data.items || []);
    } catch (err) { setError(apiError(err)); } finally { setLoading(false); }
  }

  async function runIndex() {
    setError("");
    try {
      const f = new FormData();
      f.append("object_types", "person,bag,suitcase");
      if (camIds) f.append("camera_ids", camIds);
      if (from) f.append("start_time", from);
      if (to) f.append("end_time", to);
      const r = await api.post("/suspect/jobs/index", f);
      setJob(r.data);
    } catch (err) { setError(apiError(err)); }
  }

  function reset() {
    setFile(null); setRegion("top"); setShowMore(false);
    setTopType("any"); setTopUseColor(false); setTopRgb(DEFAULT_TOP_RGB);
    setBottomType("any"); setBottomUseColor(false); setBottomRgb(DEFAULT_BOTTOM_RGB);
    setAccessories(new Set());
    setConfidence(72); setSelectedCams(new Set()); setFrom(""); setTo("");
    setResults([]); setSearched(false); setError(""); setJob(null);
  }

  const matchCount = results.length;
  const chip = (on) => on ? "border-foreground bg-hover text-foreground" : "border-card-border bg-hover/40 text-muted hover:text-foreground";

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[320px_1fr_300px] gap-3 h-full min-h-0">
      {/* ══ LEFT — BUILD A SUSPECT ══ */}
      <form onSubmit={submit} className="rounded-xl border border-card-border bg-card flex flex-col min-h-0">
        <div className="px-3 py-2.5 border-b border-card-border flex items-center gap-2"><Icon icon="heroicons-outline:magnifying-glass" className="text-blue-400" /><span className="text-[11px] font-semibold uppercase tracking-widest text-foreground">Build a suspect</span></div>
        <div className="flex-1 min-h-0 overflow-y-auto p-3 space-y-3">
          {/* object */}
          <div>
            <span className={L}>Object</span>
            <div className="grid grid-cols-2 gap-1.5">
              {OBJECT_TYPES.map((o) => <button key={o.key} type="button" onClick={() => setObjectType(o.key)} className={`h-7 rounded-md border text-xs transition ${chip(objectType === o.key)}`}>{o.label}</button>)}
            </div>
          </div>
          {/* silhouette + palette */}
          <div style={{ display: isPerson ? undefined : "none" }}>
            <div className="flex items-center justify-between mb-1">
              <span className={L}>Paint region</span>
              <div className="flex gap-1">{["top", "bottom"].map((r) => <button key={r} type="button" onClick={() => setRegion(r)} className={`rounded border px-2 py-0.5 text-[10px] uppercase tracking-wider transition ${chip(region === r)}`}>{r}</button>)}</div>
            </div>
            <div className="rounded-md border border-card-border bg-hover/40 p-2 flex justify-center"><div className="h-[150px]"><Silhouette region={region} onRegion={setRegion} topFill={topFill} bottomFill={bottomFill} /></div></div>
            <div className="mt-1.5 grid grid-cols-8 gap-1">
              {PALETTE.map((c) => { const active = region === "top" ? (topUseColor ? topRgb : null) : (bottomUseColor ? bottomRgb : null); const sel = active && active.toLowerCase() === c.hex.toLowerCase(); return <button key={c.name} type="button" title={c.name} onClick={() => paint(c.hex)} className="aspect-square rounded" style={{ backgroundColor: c.hex, border: sel ? "2px solid var(--foreground)" : "1px solid var(--card-border)" }} />; })}
            </div>
            <div className="mt-1.5 grid grid-cols-2 gap-1.5">
              {[{ key: "top", use: topUseColor, setUse: setTopUseColor, rgb: topRgb, setRgb: setTopRgb }, { key: "bottom", use: bottomUseColor, setUse: setBottomUseColor, rgb: bottomRgb, setRgb: setBottomRgb }].map((c) => (
                <div key={c.key} className="rounded-md border border-card-border bg-hover/40 px-2 py-1.5 flex items-center gap-2">
                  <input type="color" value={c.rgb} onChange={(e) => { c.setRgb(e.target.value); c.setUse(true); }} className="h-6 w-7 rounded border-0 bg-transparent p-0 cursor-pointer" />
                  <span className={`text-[9px] uppercase tracking-wider flex-1 ${c.use ? "text-foreground" : "text-muted"}`}>{c.key}{c.use ? "" : " any"}</span>
                  {c.use && <button type="button" onClick={() => c.setUse(false)} className="text-[9px] uppercase tracking-wider text-muted hover:text-foreground">clear</button>}
                </div>
              ))}
            </div>
          </div>
          {/* garment types */}
          <div className="grid grid-cols-2 gap-1.5" style={{ display: isPerson ? undefined : "none" }}>
            <div><span className={L}>Top type</span><Select options={TOP_TYPES.map((t) => ({ value: t, label: t === "any" ? "Any" : t[0].toUpperCase() + t.slice(1) }))} value={topType} onChange={(e) => setTopType(e.target.value)} /></div>
            <div><span className={L}>Bottom type</span><Select options={BOTTOM_TYPES.map((t) => ({ value: t, label: t === "any" ? "Any" : t[0].toUpperCase() + t.slice(1) }))} value={bottomType} onChange={(e) => setBottomType(e.target.value)} /></div>
          </div>
          {/* accessories */}
          <div style={{ display: isPerson ? undefined : "none" }}>
            <span className={L}>Accessories</span>
            <div className="flex flex-wrap gap-1.5">{ACCESSORIES.map((a) => <button key={a.key} type="button" onClick={() => toggleAcc(a.key)} className={`inline-flex h-7 items-center gap-1.5 rounded border px-2.5 text-[11px] transition ${chip(accessories.has(a.key))}`}><Icon icon={a.icon} className="text-sm" />{a.label}</button>)}</div>
          </div>
          {/* min confidence — always visible (a required search control, not a "more filter") */}
          <div>
            <span className={L}>Min confidence</span>
            <div className="relative">
              <input
                className={`${FIELD} pr-7`}
                type="number" min="0" max="100" step="1" inputMode="numeric"
                value={confidence}
                onChange={(e) => {
                  const v = e.target.value;
                  setConfidence(v === "" ? "" : Math.max(0, Math.min(100, Math.round(Number(v)))));
                }}
                onBlur={(e) => { if (e.target.value === "") setConfidence(0); }}
              />
              <span className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[11px] text-muted pointer-events-none">%</span>
            </div>
          </div>
          {/* more filters */}
          <button type="button" onClick={() => setShowMore((v) => !v)} className="w-full flex items-center justify-between rounded-md border border-card-border bg-hover/40 px-2.5 h-8 text-[10px] uppercase tracking-widest text-muted">
            <span>More filters{(file || selectedCams.size > 0 || from || to) ? " · set" : ""}</span>
            <Icon icon="heroicons-outline:chevron-down" className={`transition ${showMore ? "rotate-180" : ""}`} />
          </button>
          <div className="space-y-3" style={{ display: showMore ? "block" : "none" }}>
            <div>
              <span className={L}>Reference image (optional)</span>
              <div className="flex items-center gap-2">
                <label className="inline-flex h-9 flex-1 items-center justify-center gap-2 rounded-md border border-card-border bg-hover/40 px-3 text-xs text-foreground cursor-pointer"><Icon icon="heroicons-outline:arrow-up-tray" />{file ? "Replace" : "Choose"}<input type="file" accept="image/*" className="hidden" onChange={(e) => setFile(e.target.files?.[0] || null)} /></label>
                {file && <button type="button" onClick={() => setFile(null)} className="h-9 rounded-md border border-card-border bg-hover/40 px-2 text-[11px] text-muted">Remove</button>}
              </div>
              {previewUrl && <div className="mt-2 h-20 rounded-md border border-card-border overflow-hidden"><img src={previewUrl} alt="ref" className="h-full w-full object-contain" /></div>}
            </div>
            <div>
              <span className={L}>Cameras</span>
              <div className="min-h-9 rounded-md border border-card-border bg-hover/40 p-1.5 flex flex-wrap gap-1.5">
                {cameras.length === 0 ? <span className="text-[11px] text-muted">No cameras</span> : cameras.map((c) => <button key={c.id} type="button" onClick={() => toggleCam(c.id)} className={`rounded border px-2 py-1 text-[11px] transition ${chip(selectedCams.has(c.id))}`}>{c.name}</button>)}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <label><span className={L}>From</span><input className={FIELD} type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
              <label><span className={L}>To</span><input className={FIELD} type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)} /></label>
            </div>
          </div>
          {error && <div className="rounded-md border border-red-500/40 bg-red-500/10 p-2 text-[11px] text-red-400">{error}</div>}
        </div>
        <div className="shrink-0 border-t border-card-border p-2.5 flex gap-2">
          <button type="submit" disabled={loading} className="flex-1 inline-flex items-center justify-center gap-2 rounded-md h-10 text-[13px] font-semibold uppercase tracking-widest bg-foreground text-background disabled:opacity-50">{loading ? <Icon icon="heroicons-outline:arrow-path" className="animate-spin" /> : <Icon icon="heroicons-outline:magnifying-glass" />}{loading ? "Searching" : "Search"}</button>
          <button type="button" onClick={reset} className="inline-flex items-center justify-center gap-2 rounded-md h-10 px-3 border border-card-border bg-hover/40 text-xs text-foreground" title="Reset"><Icon icon="heroicons-outline:arrow-uturn-left" /></button>
        </div>
      </form>

      {/* ══ CENTER — RESULTS ══ */}
      <section className="rounded-xl border border-card-border bg-card flex flex-col min-h-0">
        <div className="px-4 py-2.5 border-b border-card-border flex items-center justify-between gap-3">
          <span className="text-xs font-semibold uppercase tracking-widest text-foreground">{searched ? `${matchCount} match${matchCount === 1 ? "" : "es"}` : "Search results"}</span>
          {searched && !loading && <span className="text-[10px] uppercase tracking-widest text-muted">Press “Find similar” on a result to refine</span>}
        </div>
        <div className="flex-1 overflow-y-auto p-4">
          {loading ? (
            <div className="h-full flex flex-col items-center justify-center gap-3"><Icon icon="heroicons-outline:arrow-path" className="text-4xl animate-spin text-blue-400" /><div className="text-xs uppercase tracking-widest text-muted">Searching…</div></div>
          ) : !searched ? (
            <div className="h-full flex flex-col items-center justify-center gap-3 text-center px-6"><Icon icon="heroicons-outline:magnifying-glass" className="text-6xl text-card-border" /><div className="text-sm uppercase tracking-widest text-muted">Press Search to browse events</div><div className="text-xs max-w-md text-muted">Search with no filters to list every recent event, or build a suspect — garment type &amp; colour, accessories, cameras and time — to narrow it down.</div></div>
          ) : results.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center gap-3 text-center"><Icon icon="heroicons-outline:video-camera" className="text-5xl text-card-border" /><div className="text-xs uppercase tracking-widest text-muted">No matches found</div><div className="text-xs text-muted">Try widening the colour, time range or confidence — or index the archive.</div></div>
          ) : (
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-2">
              {results.map((r) => (
                <article key={r.id} className="group rounded-lg border border-card-border bg-card overflow-hidden hover:border-foreground/25 transition">
                  <div className="relative aspect-[3/4]">
                    <button type="button" onClick={() => setDetail(r)} title="View detail" className="block h-full w-full bg-black/40 overflow-hidden flex items-center justify-center cursor-pointer">
                      {r.thumbnail_url ? <img src={fileUrl(r.thumbnail_url)} alt="" className="h-full w-full object-cover transition group-hover:scale-[1.03]" /> : <Icon icon="heroicons-outline:user" className="text-2xl text-muted" />}
                    </button>
                    {/* object type — top-left */}
                    <span className="absolute top-1.5 left-1.5 rounded bg-black/55 backdrop-blur-sm px-1.5 py-0.5 text-[9px] font-medium uppercase tracking-wider text-white/90 capitalize">{r.object_type}</span>
                    {/* confidence — top-right */}
                    <span className="absolute top-1.5 right-1.5 rounded bg-black/55 backdrop-blur-sm px-1.5 py-0.5 text-[10px] font-semibold text-white tabular-nums">{r.confidence != null ? `${Math.round(r.confidence * 100)}%` : "—"}</span>
                    {/* camera + time + garment-colour dots + accessories — bottom gradient */}
                    <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/40 to-transparent px-2 pb-1.5 pt-6 pointer-events-none">
                      <div className="flex items-center gap-1.5">
                        <span className="min-w-0 flex-1"><span className="block text-[11px] font-medium text-white truncate">{r.camera_name || "Camera"}</span><span className="block text-[9px] text-white/70 truncate">{fmtTime(r.timestamp)}</span></span>
                        <span className="flex items-center gap-1 shrink-0">
                          {r.top_hex && <span className="h-3 w-3 rounded-full border border-white/40 shadow" style={{ backgroundColor: r.top_hex }} title="top" />}
                          {r.bottom_hex && <span className="h-3 w-3 rounded-full border border-white/40 shadow" style={{ backgroundColor: r.bottom_hex }} title="bottom" />}
                          {!r.top_hex && !r.bottom_hex && r.dominant_hex && <span className="h-3 w-3 rounded-full border border-white/40 shadow" style={{ backgroundColor: r.dominant_hex }} title="colour" />}
                          {(r.accessories || []).includes("bag") && <Icon icon="heroicons-solid:shopping-bag" className="text-white/85 text-[11px]" title="bag" />}
                        </span>
                      </div>
                    </div>
                  </div>
                  {/* action */}
                  <button type="button" onClick={() => findSimilar(r)} className="w-full px-2 py-1 text-[10px] font-semibold text-muted hover:text-background hover:bg-foreground transition flex items-center justify-center gap-1 border-t border-card-border">
                    <Icon icon="heroicons-outline:sparkles" className="text-[11px]" />Find similar
                  </button>
                </article>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* ══ RIGHT — CONTEXT ══ */}
      <aside className="rounded-xl border border-card-border bg-card flex flex-col min-h-0">
        <div className="flex-1 overflow-y-auto p-3 space-y-4">
          <div>
            <div className="text-[9px] uppercase tracking-widest text-muted mb-2">Active filters</div>
            <div className="flex flex-wrap gap-1.5">
              {!isPerson && <Badge>{objectType}</Badge>}
              {isPerson && topType !== "any" && <Badge>top: {topType}</Badge>}
              {isPerson && topUseColor && <Badge swatch={topRgb}>top colour</Badge>}
              {isPerson && bottomType !== "any" && <Badge>bottom: {bottomType}</Badge>}
              {isPerson && bottomUseColor && <Badge swatch={bottomRgb}>bottom colour</Badge>}
              {isPerson && Array.from(accessories).map((a) => <Badge key={a}>{a}</Badge>)}
              {(from || to) && <Badge>time range</Badge>}
              {selectedCams.size > 0 && <Badge>{selectedCams.size} cam</Badge>}
              {file && <Badge>reference image</Badge>}
              {!hasAttr && !file && <span className="text-xs text-muted">No filters — Search returns all recent {objectType} events. Add attributes, cameras or a time range to narrow it.</span>}
            </div>
          </div>
          <div className="rounded-lg border border-card-border bg-hover/40 p-3">
            <div className="flex items-center gap-1.5 text-[9px] uppercase tracking-widest text-muted mb-2"><Icon icon="heroicons-outline:map-pin" /> Movement trajectory</div>
            {results.length === 0 ? <div className="text-xs text-muted">No route until matches are available.</div> : (
              <div className="space-y-3">
                {results.slice(0, 12).map((r, i) => (
                  <div key={`${r.id}-route`} className="flex gap-3">
                    <div className="flex flex-col items-center"><div className="h-6 w-6 rounded-full text-[11px] flex items-center justify-center bg-foreground text-background">{i + 1}</div>{i < Math.min(results.length, 12) - 1 && <div className="h-8 w-px bg-card-border" />}</div>
                    <div className="min-w-0"><div className="text-xs text-foreground truncate">{r.camera_name || "Camera"}</div><div className="text-[11px] text-muted truncate">{r.timestamp}</div></div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
        <div className="border-t border-card-border p-3 space-y-2">
          <div className="flex items-center gap-1.5 text-[9px] uppercase tracking-widest text-muted"><Icon icon="heroicons-outline:circle-stack" /> Index archive</div>
          <div className="text-[11px] text-muted">Background pass that indexes the archive so attribute search has data.</div>
          <div className="flex gap-2">
            <button type="button" onClick={runIndex} className="flex-1 inline-flex items-center justify-center gap-2 rounded-md h-8 border border-card-border bg-hover/40 text-[11px] text-foreground"><Icon icon="heroicons-outline:circle-stack" />Index</button>
          </div>
          {job && <div className="text-[10px] uppercase tracking-wider text-muted">{job.status} · {Math.round((job.progress || 0) * 100)}%{job.message ? ` · ${job.message}` : ""}</div>}
        </div>
      </aside>

      {/* ══ DETAIL MODAL ══ */}
      {detail && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={() => setDetail(null)}>
          <div className="w-full max-w-3xl max-h-[90vh] overflow-hidden rounded-xl border border-card-border bg-card flex flex-col" onClick={(e) => e.stopPropagation()}>
            <div className="px-4 py-2.5 border-b border-card-border flex items-center justify-between gap-3 shrink-0">
              <span className="text-xs font-semibold uppercase tracking-widest text-foreground capitalize">{detail.object_type || "Detection"} detail</span>
              <button type="button" onClick={() => setDetail(null)} className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-card-border bg-hover/40 text-muted hover:text-foreground"><Icon icon="heroicons-outline:x-mark" /></button>
            </div>
            <div className="flex-1 min-h-0 overflow-y-auto grid grid-cols-1 sm:grid-cols-[1fr_260px] gap-0">
              <div className="bg-black/50 flex items-center justify-center p-3 min-h-[300px]">
                {(detail.snapshot_url || detail.thumbnail_url)
                  ? <img src={fileUrl(detail.snapshot_url || detail.thumbnail_url)} alt="" className="max-h-[70vh] w-auto object-contain rounded-md" />
                  : <Icon icon="heroicons-outline:user" className="text-6xl text-muted" />}
              </div>
              <div className="p-4 space-y-4 border-l border-card-border">
                <div>
                  <div className={L}>Camera</div>
                  <div className="text-sm text-foreground">{detail.camera_name || "—"}</div>
                  <div className="text-[11px] text-muted mt-0.5">{detail.timestamp || "—"}</div>
                </div>
                <div>
                  <div className={L}>Confidence</div>
                  <div className="text-sm text-foreground tabular-nums">{detail.confidence != null ? `${Math.round(detail.confidence * 100)}%` : "—"}</div>
                </div>
                <div>
                  <div className={L}>Attributes</div>
                  <div className="flex flex-wrap gap-1.5">
                    <Badge>{detail.object_type}</Badge>
                    {(detail.top_type || detail.top_hex) && <Badge swatch={detail.top_hex || undefined}>{detail.top_type || "top"}</Badge>}
                    {(detail.bottom_type || detail.bottom_hex) && <Badge swatch={detail.bottom_hex || undefined}>{detail.bottom_type || "bottom"}</Badge>}
                    {detail.dominant_hex && <Badge swatch={detail.dominant_hex}>colour</Badge>}
                    {(detail.accessories || []).map((a) => <Badge key={a}>{a}</Badge>)}
                  </div>
                </div>
                <button type="button" onClick={() => { const r = detail; setDetail(null); findSimilar(r); }} className="w-full rounded-md px-3 py-2 text-xs font-semibold bg-foreground text-background inline-flex items-center justify-center gap-2"><Icon icon="heroicons-outline:sparkles" />Find similar</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
