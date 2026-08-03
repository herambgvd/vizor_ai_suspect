"use client";

// Suspect-Search operations overview — the authenticated home view. Driven by the
// dashboard rollup (GET /suspect/summary): headline totals of indexed subjects, an
// hourly detection timeline, the top garment/object colours, a per-camera breakdown
// and the most recent sightings. Polls ~5s via TanStack Query.

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Icon } from "@iconify/react";
import Link from "next/link";

import { PageHeader, Spinner } from "@/web/kit";
import { api, fileUrl } from "@/web/api";
import { useAuth } from "@/web/auth";

import { fmt, fmtTime } from "./shared";

// Fixed categorical colours for the object classes — assigned in order, never cycled.
const OBJ = {
  person: { label: "Person", color: "#3b82f6", icon: "heroicons-solid:user" },
  bag: { label: "Bag", color: "#f59e0b", icon: "heroicons-solid:shopping-bag" },
  suitcase: { label: "Suitcase", color: "#8b5cf6", icon: "heroicons-solid:briefcase" },
};
const OBJ_ORDER = ["person", "bag", "suitcase"];

function KpiCard({ icon, color, label, value, sublabel, loading }) {
  return (
    <div className="rounded-xl border border-card-border bg-card p-4 flex items-center gap-3.5">
      <div className="h-12 w-12 rounded-full bg-hover flex items-center justify-center shrink-0" style={{ color }}>
        <Icon icon={icon} className="text-xl" />
      </div>
      <div className="min-w-0">
        {loading
          ? <div className="h-7 w-12 rounded bg-hover animate-pulse" />
          : <div className="text-2xl font-semibold text-foreground leading-tight tabular-nums">{value ?? "—"}</div>}
        <div className="text-[13px] font-medium text-foreground truncate">{label}</div>
        {sublabel && <div className="text-[11px] text-muted truncate">{sublabel}</div>}
      </div>
    </div>
  );
}

// Hourly stacked-bar timeline of detections, split by object class.
function Timeline({ data, loading }) {
  const max = useMemo(() => Math.max(1, ...(data || []).map((d) => d.total || 0)), [data]);
  if (loading) return <div className="h-40 flex items-center justify-center"><Spinner /></div>;
  if (!data?.length) return <div className="h-40 flex items-center justify-center text-sm text-muted">No activity in this window.</div>;
  const tick = Math.max(1, Math.round(data.length / 8));
  return (
    <div>
      <div className="flex items-end gap-[3px] h-40">
        {data.map((d, i) => {
          const label = `${new Date(d.hour).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · ${d.total} (${d.person}P ${d.bag}B ${d.suitcase}S)`;
          return (
            <div key={d.hour} className="flex-1 h-full flex flex-col justify-end gap-[2px] group" title={label}>
              {OBJ_ORDER.map((ot) => {
                const v = d[ot] || 0;
                if (!v) return null;
                return <div key={ot} style={{ height: `${(v / max) * 100}%`, backgroundColor: OBJ[ot].color }}
                  className="w-full rounded-[2px] min-h-[2px] opacity-85 group-hover:opacity-100 transition" />;
              })}
            </div>
          );
        })}
      </div>
      <div className="flex justify-between mt-2 text-[10px] text-muted tabular-nums">
        {data.filter((_, i) => i % tick === 0).map((d) => (
          <span key={d.hour}>{new Date(d.hour).toLocaleTimeString([], { hour: "2-digit" })}</span>
        ))}
      </div>
    </div>
  );
}

export default function SuspectDashboard() {
  const { user } = useAuth();

  const sumQ = useQuery({
    queryKey: ["suspect-summary", 24],
    queryFn: () => api.get("/suspect/summary", { params: { since_hours: 24 } }).then((r) => r.data),
    refetchInterval: 5000,
  });
  const camsQ = useQuery({
    queryKey: ["suspect-cameras"],
    queryFn: () => api.get("/suspect/cameras").then((r) => r.data),
    refetchInterval: 15000,
  });

  const s = sumQ.data || {};
  const totals = s.totals || { detections: 0, person: 0, bag: 0, suitcase: 0, accessories: 0 };
  const timeline = s.timeline || [];
  const colors = s.colors || [];
  const rows = s.cameras || [];
  const recent = s.recent || [];
  const loading = sumQ.isLoading;

  const cameras = camsQ.data || [];
  const camsOnline = cameras.filter((c) => c.status === "online").length;
  const camsIndexing = cameras.filter((c) => c.index_enabled).length;
  const colorMax = Math.max(1, ...colors.map((c) => c.count));

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Welcome, ${user?.full_name || user?.email || "operator"}`}
        subtitle="Suspect search — subjects indexed for appearance search (last 24 hours)."
      />

      {/* KPI row */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard icon="heroicons-outline:identification" color="#60a5fa" label="Detections indexed"
          value={totals.detections} sublabel="last 24h" loading={loading} />
        <KpiCard icon="heroicons-solid:user" color={OBJ.person.color} label="People"
          value={totals.person} sublabel="persons indexed (24h)" loading={loading} />
        <KpiCard icon="heroicons-outline:shopping-bag" color={OBJ.bag.color} label="Accessories"
          value={totals.accessories} sublabel={`${totals.bag} bags · ${totals.suitcase} suitcases`} loading={loading} />
        <KpiCard icon="heroicons-outline:video-camera" color="#34d399" label="Cameras online"
          value={`${camsOnline} / ${cameras.length}`} sublabel={`${camsIndexing} indexing`} loading={camsQ.isLoading} />
      </div>

      {/* Timeline + colours */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 rounded-xl border border-card-border bg-card p-4">
          <div className="flex items-center gap-2 mb-4">
            <Icon icon="heroicons-outline:chart-bar" className="text-blue-400" />
            <h2 className="text-sm font-semibold text-foreground">Detection activity</h2>
            <div className="ml-auto flex items-center gap-3">
              {OBJ_ORDER.map((ot) => (
                <span key={ot} className="inline-flex items-center gap-1.5 text-[11px] text-muted">
                  <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: OBJ[ot].color }} />{OBJ[ot].label}
                </span>
              ))}
              {sumQ.isFetching && <Spinner className="h-3 w-3" />}
            </div>
          </div>
          <Timeline data={timeline} loading={loading} />
        </div>

        <div className="rounded-xl border border-card-border bg-card p-4 flex flex-col">
          <div className="flex items-center gap-2 mb-4">
            <Icon icon="heroicons-outline:swatch" className="text-blue-400" />
            <h2 className="text-sm font-semibold text-foreground">Top colours</h2>
            <span className="ml-auto text-[11px] text-muted">garments &amp; objects</span>
          </div>
          {loading ? (
            <div className="flex-1 flex items-center justify-center"><Spinner /></div>
          ) : colors.length === 0 ? (
            <div className="flex-1 flex items-center justify-center text-sm text-muted">No colour data yet.</div>
          ) : (
            <div className="space-y-2.5">
              {colors.map((c) => (
                <div key={c.name} className="flex items-center gap-2.5">
                  <span className="h-4 w-4 rounded-sm border border-card-border shrink-0" style={{ backgroundColor: c.hex || "#666" }} />
                  <span className="text-xs text-foreground capitalize w-14 shrink-0 truncate">{c.name}</span>
                  <div className="flex-1 h-2 rounded-full bg-hover overflow-hidden">
                    <div className="h-full rounded-full" style={{ width: `${(c.count / colorMax) * 100}%`, backgroundColor: c.hex || "#666" }} />
                  </div>
                  <span className="text-[11px] text-muted tabular-nums w-8 text-right shrink-0">{c.count}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Recent sightings */}
      <div className="rounded-xl border border-card-border bg-card p-4">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-foreground">Recent sightings</h2>
          <Link href="/search" className="text-xs text-muted hover:text-foreground transition">Search archive →</Link>
        </div>
        {loading ? (
          <div className="flex justify-center py-8"><Spinner /></div>
        ) : recent.length === 0 ? (
          <div className="flex flex-col items-center justify-center text-muted py-8 gap-2">
            <Icon icon="heroicons-outline:magnifying-glass" className="text-3xl" />
            <span className="text-sm">No sightings yet — enable indexing on a camera.</span>
          </div>
        ) : (
          <div className="grid grid-cols-4 sm:grid-cols-6 lg:grid-cols-8 xl:grid-cols-10 gap-2">
            {recent.map((r) => (
              <Link key={r.id} href="/search" className="group rounded-lg border border-card-border bg-hover/40 overflow-hidden">
                <div className="aspect-[4/5] bg-black/40 overflow-hidden flex items-center justify-center">
                  {r.thumbnail_url
                    ? <img src={fileUrl(r.thumbnail_url)} alt="" className="h-full w-full object-cover transition group-hover:scale-105" />
                    : <Icon icon="heroicons-outline:user" className="text-2xl text-muted" />}
                </div>
                <div className="px-1.5 py-1">
                  <div className="text-[10px] text-foreground truncate capitalize">{r.object_type}</div>
                  <div className="text-[9px] text-muted truncate">{r.camera_name} · {fmtTime(r.timestamp)}</div>
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>

      {/* Per-camera breakdown */}
      <div className="rounded-xl border border-card-border bg-card overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-card-border">
          <h2 className="text-sm font-semibold text-foreground">Per-camera breakdown</h2>
          <Link href="/cameras" className="text-xs text-muted hover:text-foreground transition">Manage →</Link>
        </div>
        {loading ? (
          <div className="flex justify-center py-14"><Spinner /></div>
        ) : rows.length === 0 ? (
          <div className="flex flex-col items-center justify-center text-muted py-12 gap-2">
            <Icon icon="heroicons-outline:video-camera-slash" className="text-3xl" />
            <span className="text-sm">No cameras yet.</span>
            <Link href="/cameras" className="text-xs text-blue-400 hover:underline">Add a camera →</Link>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="text-[11px] uppercase tracking-wider text-muted border-b border-card-border">
                  <th className="px-4 py-2.5 font-medium">Camera</th>
                  <th className="px-3 py-2.5 font-medium">Indexing</th>
                  {OBJ_ORDER.map((ot) => (
                    <th key={ot} className="px-3 py-2.5 font-medium text-right">
                      <span className="inline-flex items-center gap-1 justify-end" title={OBJ[ot].label}>
                        <Icon icon={OBJ[ot].icon} style={{ color: OBJ[ot].color }} />
                        <span className="hidden xl:inline">{OBJ[ot].label}</span>
                      </span>
                    </th>
                  ))}
                  <th className="px-3 py-2.5 font-medium text-right">Total</th>
                  <th className="px-4 py-2.5 font-medium text-right">Last seen</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => {
                  const online = c.status === "online";
                  return (
                    <tr key={c.camera_id} className="border-b border-card-border last:border-0 hover:bg-hover transition">
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className={`h-2 w-2 rounded-full shrink-0 ${online ? "bg-green-500" : c.status === "error" ? "bg-red-500" : "bg-slate-500"}`} />
                          <span className="text-foreground truncate">{c.camera_name || "—"}</span>
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        {c.index_enabled
                          ? <span className="inline-flex items-center gap-1 text-[11px] text-green-500"><Icon icon="heroicons-solid:bolt" className="text-[11px]" />on</span>
                          : <span className="text-[11px] text-muted">off</span>}
                      </td>
                      {OBJ_ORDER.map((ot) => {
                        const n = c[ot] || 0;
                        return (
                          <td key={ot} className="px-3 py-2.5 text-right tabular-nums">
                            <span style={n ? { color: OBJ[ot].color } : undefined} className={n ? "font-medium" : "text-muted"}>{n}</span>
                          </td>
                        );
                      })}
                      <td className="px-3 py-2.5 text-right tabular-nums font-medium text-foreground">{c.total || 0}</td>
                      <td className="px-4 py-2.5 text-right text-[11px] text-muted whitespace-nowrap">{c.last_at ? fmt(c.last_at) : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
