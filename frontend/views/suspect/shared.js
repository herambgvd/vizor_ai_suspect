// Shared suspect-search UI helpers + constants.

export const CAM_STATUS_COLOR = { online: "green", offline: "slate", error: "red", connecting: "amber" };
export const CAM_HWACCEL = [
  { value: "none", label: "CPU (software)" },
  { value: "nvdec", label: "NVDEC (GPU)" },
];

// Max width frames are downscaled to for analysis (0 = native). Values are strings
// so they bind cleanly to a <select>; the caller converts back to Number on save.
export const CAM_ANALYZE_RES = [
  { value: "0", label: "Native (full resolution)" },
  { value: "1920", label: "1080p (1920 wide) — recommended" },
  { value: "1280", label: "720p (1280 wide) — lowest CPU" },
  { value: "960", label: "960 wide — very low CPU" },
];

// Search vocabularies — mirror the backend attribute enums.
export const OBJECT_TYPES = [
  { key: "person", label: "Person" },
  { key: "bag", label: "Bag" },
  { key: "suitcase", label: "Suitcase" },
];
export const TOP_TYPES = ["any", "shirt", "top", "sweater", "jacket", "coat", "dress"];
export const BOTTOM_TYPES = ["any", "pants", "shorts", "skirt"];
export const ACCESSORIES = [
  { key: "bag", label: "Bag", icon: "heroicons-outline:shopping-bag" },
  { key: "hat", label: "Hat", icon: "heroicons-outline:academic-cap" },
];

// Quick clothing-colour palette the operator paints the silhouette with.
export const PALETTE = [
  { name: "black", hex: "#000000" }, { name: "white", hex: "#ffffff" },
  { name: "gray", hex: "#808080" }, { name: "red", hex: "#e11d48" },
  { name: "maroon", hex: "#800000" }, { name: "orange", hex: "#f97316" },
  { name: "yellow", hex: "#eab308" }, { name: "green", hex: "#16a34a" },
  { name: "olive", hex: "#808000" }, { name: "teal", hex: "#0d9488" },
  { name: "blue", hex: "#2563eb" }, { name: "navy", hex: "#1e3a5f" },
  { name: "purple", hex: "#7c3aed" }, { name: "pink", hex: "#ec4899" },
  { name: "brown", hex: "#854d0e" }, { name: "beige", hex: "#d9c5a0" },
];
export const DEFAULT_TOP_RGB = "#3b82f6";
export const DEFAULT_BOTTOM_RGB = "#1f2937";

export function pct(v) { return v == null ? "—" : `${Math.round(v * 100)}%`; }
export function fmt(ts) { if (!ts) return "—"; const d = new Date(ts); return Number.isNaN(d.getTime()) ? String(ts) : d.toLocaleString(); }
export function fmtTime(ts) { if (!ts) return "—"; const d = new Date(ts); return Number.isNaN(d.getTime()) ? String(ts) : d.toLocaleTimeString(); }
