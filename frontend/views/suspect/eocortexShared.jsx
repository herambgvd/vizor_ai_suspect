"use client";

import { Icon } from "@iconify/react";

// dict ↔ [{k,v}] rows for the "other fields" key/value editor
export const toRows = (obj) => Object.entries(obj || {}).map(([k, v]) => ({ k, v: String(v) }));
export const toDict = (rows) => Object.fromEntries((rows || []).filter((r) => r.k.trim()).map((r) => [r.k.trim(), r.v]));

// Repeatable key/value "other fields" editor. `rows` = [{k,v}]; onChange(rows).
export function KVEditor({ rows, onChange, label = "Other fields" }) {
  const set = (i, patch) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="col-span-2">
      <div className="flex items-center justify-between mb-1">
        <span className="text-xs font-medium text-muted">{label}</span>
        <button type="button" onClick={() => onChange([...rows, { k: "", v: "" }])} className="text-[11px] text-sky-400 hover:text-sky-300 inline-flex items-center gap-1">
          <Icon icon="heroicons-outline:plus" className="text-[11px]" /> Add field
        </button>
      </div>
      {rows.length === 0 ? (
        <p className="text-[11px] text-muted/70 italic">No extra fields.</p>
      ) : (
        <div className="space-y-1.5">
          {rows.map((r, i) => (
            <div key={i} className="flex gap-1.5 items-center">
              <input value={r.k} onChange={(e) => set(i, { k: e.target.value })} placeholder="key" className="flex-1 min-w-0 rounded-md border border-card-border bg-transparent px-2 py-1.5 text-sm" />
              <input value={r.v} onChange={(e) => set(i, { v: e.target.value })} placeholder="value" className="flex-1 min-w-0 rounded-md border border-card-border bg-transparent px-2 py-1.5 text-sm" />
              <button type="button" onClick={() => onChange(rows.filter((_, j) => j !== i))} className="p-1.5 rounded-md text-muted hover:text-red-400 hover:bg-hover shrink-0"><Icon icon="heroicons-outline:x-mark" /></button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
