/**
 * Bridge to the separate FloodSim 3D app (browser shallow-water solver),
 * embedded in an iframe and driven through its postMessage API.
 * See FloodSim's INTEGRATION.md and src/embed/postMessageBridge.ts.
 */

export type BoundingBox = {
  west: number;
  south: number;
  east: number;
  north: number;
};

export type HydrographShape = "rising_falling" | "flash_flood" | "constant";

export type FloodSimStats = {
  maxDepth: number;
  meanDepth: number;
  floodedAreaKm2: number;
  totalWaterVolumeM3: number;
  massConservationErrorPct: number;
  affectedBuildingsCount: number;
  affectedRoadsKm: number;
};

export type DataSource = {
  kind: "remote" | "synthetic" | "mixed" | "unknown" | "derived";
  label: string;
  details?: string;
};

export type DataSources = { terrain: DataSource; infrastructure: DataSource };

/** Synthetic, mixed or unknown inputs are not a real terrain/asset inventory. */
export function isProvisional(source: DataSource) {
  return ["synthetic", "mixed", "unknown"].includes(source.kind);
}

export type FloodSimStatus = {
  status: string;
  stage: string;
  percent: number;
  presetId: string | null;
  bounds: BoundingBox | null;
  gridSize: number;
  durationSeconds: number;
  inflows: { label?: string; baseDischarge: number; peakDischarge: number }[];
  frames: number;
  /** Older FloodSim versions do not report sources. */
  sources?: DataSources | null;
};

/** Messages FloodSim posts to its parent window. */
export type FloodSimMessage = {
  source: "FloodSim";
  type: "ready" | "progress" | "status" | "configured" | "finished" | "error";
  payload?: Record<string, unknown>;
  stats?: FloodSimStats;
  error?: string;
};

/** One atomic run request (FloodSim `configure` message). */
export type ConfigureRequest = {
  type: "configure";
  requestId: string;
  presetId?: string;
  bounds?: BoundingBox;
  gridSize?: 256 | 512;
  peakDischarge?: number;
  hydrographPreset?: HydrographShape;
  config?: {
    duration?: number;
    outputInterval?: number;
    manningsN?: number;
    rainfall?: { intensityMmPerHour: number; durationSeconds: number };
  };
  run?: boolean;
};

export type FloodSimCommand =
  | ConfigureRequest
  | { type: "play" | "pause" | "reset" | "getStatus" | "run" };

export const FLOODSIM_URL =
  import.meta.env.VITE_FLOODSIM_URL || "http://127.0.0.1:5173/";

/** FloodSim's own demo areas inside Pakistan. */
export const FLOODSIM_PRESETS = [
  { id: "nowshera_kabul", label: "Nowshera · Kabul River", stationId: "nowshera" },
  { id: "swat_river", label: "Swat River · Mingora/Kabal", stationId: null },
  { id: "indus_sukkur", label: "Indus near Sukkur", stationId: "sukkur" },
] as const;

/** 1 lakh cusecs = 100,000 ft³/s. */
export const M3S_PER_LAKH_CUSEC = 100_000 * 0.028316846592;

export function lakhCusecToM3s(lakh: number) {
  return lakh * M3S_PER_LAKH_CUSEC;
}

/** A square box of `sizeKm` per side, centred on a point. */
export function boxAround(lat: number, lon: number, sizeKm: number): BoundingBox {
  const half = sizeKm / 2;
  const dLat = half / 110.574;
  const dLon = half / (111.32 * Math.cos((lat * Math.PI) / 180));
  const round = (v: number) => Math.round(v * 1e5) / 1e5;
  return {
    west: round(lon - dLon),
    south: round(lat - dLat),
    east: round(lon + dLon),
    north: round(lat + dLat),
  };
}

/** The iframe URL, locking FloodSim's bridge to this page's origin. */
export function floodSimFrameUrl(base: string, presetId: string, origin: string) {
  const url = new URL(base, origin);
  url.searchParams.set("preset", presetId);
  url.searchParams.set("parentOrigin", origin);
  return url.toString();
}

export function originOf(url: string, base: string) {
  try {
    return new URL(url, base).origin;
  } catch {
    return "";
  }
}

export function isFloodSimMessage(data: unknown): data is FloodSimMessage {
  return (
    !!data &&
    typeof data === "object" &&
    (data as { source?: unknown }).source === "FloodSim" &&
    typeof (data as { type?: unknown }).type === "string"
  );
}
