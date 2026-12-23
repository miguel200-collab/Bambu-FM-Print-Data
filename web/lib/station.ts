// station.ts — talk to the station's FastAPI server (printer status + camera).

function stationApiUrl(): string {
  return (
    process.env.NEXT_PUBLIC_STATION_API_URL ??
    process.env.STATION_API_URL ??
    ""
  );
}

/** @deprecated Prefer reading env at call time; kept for tests that stub this export. */
export const STATION_API_URL = stationApiUrl();

/** Raw station row (server-side only — never send to the browser as-is). */
export interface PrinterSnapshot {
  name: string;
  serial?: string;
  ip?: string;
  id?: string;
  /** Optional model string from the station (e.g. "X1C"); falls back to `name`. */
  model?: string | null;
  connected: boolean;
  state: string | null;
  subtask_name: string | null;
  gcode_file?: string | null;
  nozzle_temper: number | null;
  bed_temper: number | null;
  filament_type: string | null;
  camera_url?: string | null;
  /** From Bambu MQTT `mc_percent` when the station is on a new enough build. */
  mc_percent?: number | null;
  /** From Bambu MQTT `mc_remaining_time` (minutes). */
  mc_remaining_minutes?: number | null;
}

export const STATION_FETCH_TIMEOUT_MS = 4000;

export async function fetchPrinters(): Promise<PrinterSnapshot[]> {
  const base = stationApiUrl();
  if (!base) return [];
  const res = await fetch(`${base}/api/printers`, {
    cache: "no-store",
    signal: AbortSignal.timeout(STATION_FETCH_TIMEOUT_MS),
  });
  if (!res.ok) throw new Error(`station /api/printers failed: ${res.status}`);
  return (await res.json()) as PrinterSnapshot[];
}

export function cameraUrl(serial: string): string {
  return `${stationApiUrl()}/api/printer/${encodeURIComponent(serial)}/camera`;
}