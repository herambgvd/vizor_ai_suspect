"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Icon } from "@iconify/react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Badge, Button, Card, ConfirmDialog, EmptyState, Input, Modal, Spinner, Toggle } from "@/web/kit";
import { api, apiError, tokens } from "@/web/api";
import { KVEditor, toDict, toRows } from "./eocortexShared";

function _sseBase() {
  const host = typeof window !== "undefined" ? window.location.hostname : "localhost";
  return process.env.NEXT_PUBLIC_API_URL ?? `http://${host}:8000`;
}

const STATUS = {
  connected: { color: "green", label: "Connected" },
  connecting: { color: "amber", label: "Connecting" },
  error: { color: "red", label: "Error" },
  offline: { color: "neutral", label: "Offline" },
};
const EMPTY = { name: "", ip: "", port: "8080", username: "root", password: "", enabled: true, extraRows: [] };
const fmtTime = (ts) => { if (!ts) return ""; const d = new Date(ts); return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString(); };
const logColor = (lvl) => (lvl === "error" ? "text-red-400" : lvl === "warning" ? "text-amber-400" : "text-sky-300/80");

// ── Eocortex Server page — the VMS connections the connector live-listens to. ──
export default function EocortexTab() {
  const qc = useQueryClient();
  const { data: servers = [], isLoading } = useQuery({
    queryKey: ["eocortex-servers"],
    queryFn: () => api.get("/frs/eocortex/servers").then((r) => r.data),
    refetchInterval: 4000, // live status
  });

  const [form, setForm] = useState(null); // {id?, ...EMPTY}
  const [confirm, setConfirm] = useState(null);
  const invalidate = () => qc.invalidateQueries({ queryKey: ["eocortex-servers"] });

  const save = useMutation({
    mutationFn: (f) => {
      const body = { name: f.name, ip: f.ip, port: f.port, username: f.username, password: f.password, extra: toDict(f.extraRows), enabled: f.enabled };
      return f.id ? api.put(`/frs/eocortex/servers/${f.id}`, body) : api.post("/frs/eocortex/servers", body);
    },
    onSuccess: (_r, f) => { setForm(null); invalidate(); toast.success(f.id ? "Server updated" : "Server added"); },
    onError: (e) => toast.error(apiError(e)),
  });
  const del = useMutation({ mutationFn: (id) => api.delete(`/frs/eocortex/servers/${id}`), onSuccess: () => { invalidate(); toast.success("Server removed"); }, onError: (e) => toast.error(apiError(e)) });
  const toggle = useMutation({ mutationFn: (id) => api.post(`/frs/eocortex/servers/${id}/toggle`), onSuccess: invalidate, onError: (e) => toast.error(apiError(e)) });

  const openNew = () => setForm({ ...EMPTY });
  const openEdit = (s) => setForm({ id: s.id, name: s.name, ip: s.ip, port: s.port, username: s.username, password: "", enabled: s.enabled, extraRows: toRows(s.extra) });

  // live logs
  const [logs, setLogs] = useState([]);
  const [paused, setPaused] = useState(false);
  const logRef = useRef(null);
  useEffect(() => {
    api.get("/frs/eocortex/logs", { params: { limit: 200 } }).then((r) => setLogs(r.data || [])).catch(() => {});
    const token = tokens.access;
    if (!token) return undefined;
    const es = new EventSource(`${_sseBase()}/api/v1/frs/eocortex/logs/stream?token=${encodeURIComponent(token)}`);
    es.onmessage = (msg) => { try { const e = JSON.parse(msg.data); setLogs((prev) => [...prev.slice(-499), e]); } catch { /* ignore */ } };
    return () => es.close();
  }, []);
  useEffect(() => { if (!paused && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight; }, [logs, paused]);

  return (
    <div className="grid grid-cols-1 xl:grid-cols-[1fr_440px] gap-4 h-full min-h-0">
      {/* ── LEFT: servers ── */}
      <div className="flex flex-col min-h-0">
        <div className="flex items-center justify-between px-1 pb-3 shrink-0">
          <div>
            <h1 className="text-sm font-semibold text-foreground">Eocortex Servers</h1>
            <p className="text-xs text-muted">{servers.length} VMS · the connector runs one live listener per enabled server</p>
          </div>
          <Button variant="primary" icon="heroicons-outline:plus" onClick={openNew}>Add server</Button>
        </div>
        <div className="flex-1 min-h-0 overflow-y-auto space-y-2.5 pr-1">
          {isLoading ? (
            <div className="flex justify-center py-14"><Spinner /></div>
          ) : servers.length === 0 ? (
            <EmptyState icon="heroicons-outline:server-stack" title="No Eocortex servers" subtitle="Add your VMS servers — the connector starts a live listener for each enabled one. Map cameras in Eocortex Config." />
          ) : (
            servers.map((s) => {
              const st = STATUS[s.status] || STATUS.offline;
              return (
                <Card key={s.id} className="p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Icon icon="heroicons-outline:server" className="text-muted" />
                        <span className="text-sm font-semibold text-foreground truncate">{s.name}</span>
                        <Badge color={st.color}>{st.label}</Badge>
                        {!s.enabled && <Badge color="neutral">Disabled</Badge>}
                      </div>
                      <div className="text-xs text-muted mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5">
                        <span className="inline-flex items-center gap-1"><Icon icon="heroicons-outline:globe-alt" className="text-[11px]" />{s.ip}:{s.port}</span>
                        <span>user {s.username}</span>
                        <span>events {s.events_count}</span>
                        <span>last {fmtTime(s.last_event_at) || "—"}</span>
                        {s.status === "error" && s.last_error && <span className="text-red-400 truncate max-w-[300px]" title={s.last_error}>{s.last_error}</span>}
                      </div>
                      {Object.keys(s.extra || {}).length > 0 && (
                        <div className="flex flex-wrap gap-1 mt-1.5">
                          {Object.entries(s.extra).map(([k, v]) => <span key={k} className="text-[10px] rounded bg-hover px-1.5 py-0.5 text-muted">{k}: {String(v)}</span>)}
                        </div>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <Toggle checked={s.enabled} onChange={() => toggle.mutate(s.id)} />
                      <button onClick={() => openEdit(s)} className="p-1.5 rounded-md text-muted hover:text-foreground hover:bg-hover transition" title="Edit"><Icon icon="heroicons-outline:pencil-square" /></button>
                      <button onClick={() => setConfirm({ title: "Delete server", message: `Delete "${s.name}" and its NVRs/channels? Its live listener stops.`, confirmLabel: "Delete server", icon: "heroicons-outline:trash", onConfirm: () => { del.mutate(s.id); setConfirm(null); } })} className="p-1.5 rounded-md text-muted hover:text-red-400 hover:bg-hover transition" title="Delete"><Icon icon="heroicons-outline:trash" /></button>
                    </div>
                  </div>
                </Card>
              );
            })
          )}
        </div>
      </div>

      {/* ── RIGHT: live logs ── */}
      <Card className="flex flex-col min-h-0 h-full overflow-hidden">
        <div className="flex items-center justify-between px-3 py-2.5 border-b border-card-border shrink-0">
          <div className="flex items-center gap-2">
            <Icon icon="heroicons-outline:command-line" className="text-blue-400" />
            <span className="text-xs font-semibold uppercase tracking-widest text-foreground">Live logs</span>
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
          </div>
          <div className="flex items-center gap-3">
            <button onClick={() => setPaused((p) => !p)} className="text-[11px] text-muted hover:text-foreground transition">{paused ? "Resume" : "Pause"}</button>
            <button onClick={() => setLogs([])} className="text-[11px] text-muted hover:text-foreground transition">Clear</button>
          </div>
        </div>
        <div ref={logRef} className="flex-1 min-h-0 overflow-y-auto p-3 font-mono text-[11px] leading-relaxed bg-black/20 space-y-0.5">
          {logs.length === 0 ? (
            <div className="text-muted">No logs yet — waiting for connector activity…</div>
          ) : (
            logs.map((e, i) => (
              <div key={i} className="flex gap-2 whitespace-nowrap">
                <span className="text-muted/50 shrink-0">{fmtTime(e.ts)}</span>
                <span className={`shrink-0 uppercase w-11 ${logColor(e.level)}`}>{e.level}</span>
                <span className="text-foreground/60 shrink-0">[{e.server}]</span>
                <span className={`${logColor(e.level)} whitespace-pre-wrap`}>{e.message}</span>
              </div>
            ))
          )}
        </div>
      </Card>

      {/* ── Add / Edit modal ── */}
      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? "Edit Eocortex server" : "Add Eocortex server"}
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setForm(null)}>Cancel</Button>
            <Button variant="primary" disabled={!form?.name || !form?.ip || save.isPending} onClick={() => save.mutate(form)}>{save.isPending ? "Saving…" : form?.id ? "Save" : "Add server"}</Button>
          </div>
        }>
        {form && (
          <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2"><Input label="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Eocortex-HQ" /></div>
            <Input label="IP" value={form.ip} onChange={(e) => setForm({ ...form, ip: e.target.value })} placeholder="192.168.1.45" />
            <Input label="Port" value={form.port} onChange={(e) => setForm({ ...form, port: e.target.value })} placeholder="8080" />
            <Input label="Username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} placeholder="root" />
            <Input label="Password" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} hint={form.id ? "leave blank to keep current" : undefined} />
            <KVEditor rows={form.extraRows} onChange={(rows) => setForm({ ...form, extraRows: rows })} />
            <div className="col-span-2 flex items-center justify-between rounded-md border border-card-border px-3 py-2.5">
              <span className="text-sm text-foreground">Enabled <span className="text-xs text-muted">— connector listens when on</span></span>
              <Toggle checked={form.enabled} onChange={() => setForm({ ...form, enabled: !form.enabled })} />
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog state={confirm} pending={del.isPending} onClose={() => setConfirm(null)} />
    </div>
  );
}
