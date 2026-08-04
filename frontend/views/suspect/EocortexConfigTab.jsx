"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Icon } from "@iconify/react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Badge, Button, Card, ConfirmDialog, EmptyState, Input, Modal, Select, Spinner, Toggle } from "@/web/kit";
import { api, apiError } from "@/web/api";
import { KVEditor, toDict, toRows } from "./eocortexShared";

const EMPTY_NVR = { server_id: "", name: "", ip: "", port: "", username: "", password: "", enabled: true, extraRows: [] };
const EMPTY_CH = { nvr_id: "", channel_name: "", gvd_vms_urid: "", channel_id: "", enabled: true, extraRows: [] };

// ── Eocortex Config page — NVR + Channel tree (camera mapping under a Server). ──
export default function EocortexConfigTab() {
  const qc = useQueryClient();
  const { data: nvrs = [], isLoading } = useQuery({ queryKey: ["eocortex-nvrs"], queryFn: () => api.get("/frs/eocortex/nvrs").then((r) => r.data) });
  const { data: servers = [] } = useQuery({ queryKey: ["eocortex-servers"], queryFn: () => api.get("/frs/eocortex/servers").then((r) => r.data) });

  const [expanded, setExpanded] = useState(() => new Set());
  const toggleExpand = (id) => setExpanded((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const seededRef = useRef(false);
  useEffect(() => { if (!seededRef.current && nvrs.length) { setExpanded(new Set(nvrs.map((n) => n.id))); seededRef.current = true; } }, [nvrs]);

  const [nvrForm, setNvrForm] = useState(null);
  const [chForm, setChForm] = useState(null);
  const [confirm, setConfirm] = useState(null);
  const invalidate = () => qc.invalidateQueries({ queryKey: ["eocortex-nvrs"] });

  const saveNvr = useMutation({
    mutationFn: (f) => {
      const body = { server_id: f.server_id, name: f.name, ip: f.ip, port: f.port, username: f.username, password: f.password, extra: toDict(f.extraRows), enabled: f.enabled };
      return f.id ? api.put(`/frs/eocortex/nvrs/${f.id}`, body) : api.post("/frs/eocortex/nvrs", body);
    },
    onSuccess: (_r, f) => { setNvrForm(null); invalidate(); toast.success(f.id ? "NVR updated" : "NVR added"); },
    onError: (e) => toast.error(apiError(e)),
  });
  const delNvr = useMutation({ mutationFn: (id) => api.delete(`/frs/eocortex/nvrs/${id}`), onSuccess: () => { invalidate(); toast.success("NVR removed"); }, onError: (e) => toast.error(apiError(e)) });

  const saveCh = useMutation({
    mutationFn: (f) => {
      const body = { nvr_id: f.nvr_id, channel_name: f.channel_name, gvd_vms_urid: f.gvd_vms_urid, channel_id: f.channel_id, extra: toDict(f.extraRows), enabled: f.enabled };
      return f.id ? api.put(`/frs/eocortex/channels/${f.id}`, body) : api.post("/frs/eocortex/channels", body);
    },
    onSuccess: (_r, f) => { setChForm(null); invalidate(); toast.success(f.id ? "Channel updated" : "Channel added"); },
    onError: (e) => toast.error(apiError(e)),
  });
  const delCh = useMutation({ mutationFn: (id) => api.delete(`/frs/eocortex/channels/${id}`), onSuccess: () => { invalidate(); toast.success("Channel removed"); }, onError: (e) => toast.error(apiError(e)) });

  const openNewNvr = () => setNvrForm({ ...EMPTY_NVR, server_id: servers[0]?.id ?? "" });
  const openEditNvr = (n) => setNvrForm({ id: n.id, server_id: n.server_id, name: n.name, ip: n.ip || "", port: n.port || "", username: n.username || "", password: "", enabled: n.enabled, extraRows: toRows(n.extra) });
  const openNewCh = (nvrId) => setChForm({ ...EMPTY_CH, nvr_id: nvrId || (nvrs[0]?.id ?? "") });
  const openEditCh = (c) => setChForm({ id: c.id, nvr_id: c.nvr_id, channel_name: c.channel_name, gvd_vms_urid: c.gvd_vms_urid || "", channel_id: c.channel_id || "", enabled: c.enabled, extraRows: toRows(c.extra) });

  const serverName = (id) => servers.find((s) => s.id === id)?.name || "—";
  const serverOptions = servers.map((s) => ({ value: s.id, label: `${s.name} (${s.ip})` }));
  const nvrOptions = nvrs.map((n) => ({ value: n.id, label: n.name }));

  return (
    <div className="flex flex-col min-h-0 h-full">
      <div className="flex items-center justify-between px-1 pb-3 shrink-0">
        <div>
          <h1 className="text-sm font-semibold text-foreground">Eocortex Config — NVRs &amp; Channels</h1>
          <p className="text-xs text-muted">{nvrs.length} NVR · {nvrs.reduce((a, n) => a + n.channels.length, 0)} channels · map each VMS channel to a gvd_vms_urid</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="secondary" icon="heroicons-outline:video-camera" onClick={() => openNewCh()} disabled={!nvrs.length}>Add channel</Button>
          <Button variant="primary" icon="heroicons-outline:plus" onClick={openNewNvr} disabled={!servers.length}>Add NVR</Button>
        </div>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto space-y-2.5 pr-1">
        {isLoading ? (
          <div className="flex justify-center py-14"><Spinner /></div>
        ) : !servers.length ? (
          <EmptyState icon="heroicons-outline:server-stack" title="No Eocortex servers yet" subtitle="Add a server in Settings ▸ Eocortex Server first, then add its NVRs and channels here." />
        ) : nvrs.length === 0 ? (
          <EmptyState icon="heroicons-outline:rectangle-stack" title="No NVRs yet" subtitle="Add an NVR under a server, then add its channels — each channel maps a VMS channel_id to a gvd_vms_urid." />
        ) : (
          nvrs.map((n) => {
            const open = expanded.has(n.id);
            return (
              <Card key={n.id} className="p-0 overflow-hidden">
                {/* NVR row */}
                <div className="flex items-start justify-between gap-3 p-3.5">
                  <div className="min-w-0 flex items-start gap-2">
                    <button onClick={() => toggleExpand(n.id)} className="mt-0.5 p-0.5 rounded text-muted hover:text-foreground transition" title={open ? "Collapse" : "Expand"}>
                      <Icon icon={open ? "heroicons-outline:chevron-down" : "heroicons-outline:chevron-right"} />
                    </button>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Icon icon="heroicons-outline:rectangle-stack" className="text-muted" />
                        <span className="text-sm font-semibold text-foreground truncate">{n.name}</span>
                        <Badge color="green">{serverName(n.server_id)}</Badge>
                        {!n.enabled && <Badge color="neutral">Disabled</Badge>}
                        <Badge color="neutral">{n.channels.length} ch</Badge>
                      </div>
                      <div className="text-xs text-muted mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5">
                        {n.ip && <span className="inline-flex items-center gap-1"><Icon icon="heroicons-outline:globe-alt" className="text-[11px]" />{n.ip}{n.port ? `:${n.port}` : ""}</span>}
                        {n.username && <span>user {n.username}</span>}
                        {Object.entries(n.extra || {}).map(([k, v]) => <span key={k}>{k}: {String(v)}</span>)}
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button onClick={() => openNewCh(n.id)} className="p-1.5 rounded-md text-muted hover:text-sky-400 hover:bg-hover transition" title="Add channel"><Icon icon="heroicons-outline:plus-circle" /></button>
                    <button onClick={() => openEditNvr(n)} className="p-1.5 rounded-md text-muted hover:text-foreground hover:bg-hover transition" title="Edit NVR"><Icon icon="heroicons-outline:pencil-square" /></button>
                    <button onClick={() => setConfirm({ title: "Delete NVR", message: `Delete "${n.name}" and its ${n.channels.length} channel(s)?`, confirmLabel: "Delete NVR", icon: "heroicons-outline:trash", onConfirm: () => { delNvr.mutate(n.id); setConfirm(null); } })} className="p-1.5 rounded-md text-muted hover:text-red-400 hover:bg-hover transition" title="Delete NVR"><Icon icon="heroicons-outline:trash" /></button>
                  </div>
                </div>

                {/* channels */}
                {open && (
                  <div className="border-t border-card-border bg-black/10 px-3.5 py-2">
                    {n.channels.length === 0 ? (
                      <div className="flex items-center justify-between py-1.5">
                        <span className="text-xs text-muted italic pl-6">No channels yet.</span>
                        <button onClick={() => openNewCh(n.id)} className="text-[11px] text-sky-400 hover:text-sky-300 inline-flex items-center gap-1"><Icon icon="heroicons-outline:plus" className="text-[11px]" />Add channel</button>
                      </div>
                    ) : (
                      <div className="divide-y divide-card-border/60">
                        {n.channels.map((c) => (
                          <div key={c.id} className="flex items-center justify-between gap-3 py-2 pl-6">
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 flex-wrap">
                                <Icon icon="heroicons-outline:video-camera" className="text-muted text-[13px]" />
                                <span className="text-sm text-foreground truncate">{c.channel_name}</span>
                                {c.channel_id && <Badge color="neutral">ch {c.channel_id}</Badge>}
                                {!c.enabled && <Badge color="neutral">off</Badge>}
                              </div>
                              <div className="text-[11px] text-muted mt-0.5 flex flex-wrap gap-x-3">
                                {c.gvd_vms_urid && <span>urid {c.gvd_vms_urid}</span>}
                                {Object.entries(c.extra || {}).map(([k, v]) => <span key={k}>{k}: {String(v)}</span>)}
                              </div>
                            </div>
                            <div className="flex items-center gap-1 shrink-0">
                              <button onClick={() => openEditCh(c)} className="p-1.5 rounded-md text-muted hover:text-foreground hover:bg-hover transition" title="Edit channel"><Icon icon="heroicons-outline:pencil-square" className="text-[13px]" /></button>
                              <button onClick={() => setConfirm({ title: "Delete channel", message: `Delete channel "${c.channel_name}"?`, confirmLabel: "Delete", icon: "heroicons-outline:trash", onConfirm: () => { delCh.mutate(c.id); setConfirm(null); } })} className="p-1.5 rounded-md text-muted hover:text-red-400 hover:bg-hover transition" title="Delete channel"><Icon icon="heroicons-outline:trash" className="text-[13px]" /></button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </Card>
            );
          })
        )}
      </div>

      {/* ── NVR modal ── */}
      <Modal open={!!nvrForm} onClose={() => setNvrForm(null)} title={nvrForm?.id ? "Edit NVR" : "Add NVR"}
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setNvrForm(null)}>Cancel</Button>
            <Button variant="primary" disabled={!nvrForm?.server_id || !nvrForm?.name || saveNvr.isPending} onClick={() => saveNvr.mutate(nvrForm)}>{saveNvr.isPending ? "Saving…" : nvrForm?.id ? "Save" : "Add NVR"}</Button>
          </div>
        }>
        {nvrForm && (
          <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2"><Select label="Eocortex Server" value={nvrForm.server_id} onChange={(e) => setNvrForm({ ...nvrForm, server_id: e.target.value })} options={serverOptions} placeholder="Select server" /></div>
            <div className="col-span-2"><Input label="NVR name" value={nvrForm.name} onChange={(e) => setNvrForm({ ...nvrForm, name: e.target.value })} placeholder="NVR-Lobby" /></div>
            <Input label="IP" value={nvrForm.ip} onChange={(e) => setNvrForm({ ...nvrForm, ip: e.target.value })} placeholder="optional" />
            <Input label="Port" value={nvrForm.port} onChange={(e) => setNvrForm({ ...nvrForm, port: e.target.value })} placeholder="optional" />
            <Input label="Username" value={nvrForm.username} onChange={(e) => setNvrForm({ ...nvrForm, username: e.target.value })} placeholder="optional" />
            <Input label="Password" type="password" value={nvrForm.password} onChange={(e) => setNvrForm({ ...nvrForm, password: e.target.value })} hint={nvrForm.id ? "leave blank to keep current" : "optional"} />
            <KVEditor rows={nvrForm.extraRows} onChange={(rows) => setNvrForm({ ...nvrForm, extraRows: rows })} />
            <div className="col-span-2 flex items-center justify-between rounded-md border border-card-border px-3 py-2.5">
              <span className="text-sm text-foreground">Enabled</span>
              <Toggle checked={nvrForm.enabled} onChange={() => setNvrForm({ ...nvrForm, enabled: !nvrForm.enabled })} />
            </div>
          </div>
        )}
      </Modal>

      {/* ── Channel modal ── */}
      <Modal open={!!chForm} onClose={() => setChForm(null)} title={chForm?.id ? "Edit channel" : "Add channel"}
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setChForm(null)}>Cancel</Button>
            <Button variant="primary" disabled={!chForm?.nvr_id || !chForm?.channel_name || saveCh.isPending} onClick={() => saveCh.mutate(chForm)}>{saveCh.isPending ? "Saving…" : chForm?.id ? "Save" : "Add channel"}</Button>
          </div>
        }>
        {chForm && (
          <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2"><Select label="NVR" value={chForm.nvr_id} onChange={(e) => setChForm({ ...chForm, nvr_id: e.target.value })} options={nvrOptions} placeholder="Select NVR" /></div>
            <div className="col-span-2"><Input label="Channel name" value={chForm.channel_name} onChange={(e) => setChForm({ ...chForm, channel_name: e.target.value })} placeholder="Main Entrance" /></div>
            <Input label="Channel ID" value={chForm.channel_id} onChange={(e) => setChForm({ ...chForm, channel_id: e.target.value })} hint="Eocortex ChannelId" />
            <Input label="GVD VMS URID" value={chForm.gvd_vms_urid} onChange={(e) => setChForm({ ...chForm, gvd_vms_urid: e.target.value })} />
            <KVEditor rows={chForm.extraRows} onChange={(rows) => setChForm({ ...chForm, extraRows: rows })} />
            <div className="col-span-2 flex items-center justify-between rounded-md border border-card-border px-3 py-2.5">
              <span className="text-sm text-foreground">Enabled</span>
              <Toggle checked={chForm.enabled} onChange={() => setChForm({ ...chForm, enabled: !chForm.enabled })} />
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog state={confirm} pending={delNvr.isPending || delCh.isPending} onClose={() => setConfirm(null)} />
    </div>
  );
}
