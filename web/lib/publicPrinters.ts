// publicPrinters.ts — shape of printer status safe to send to browsers.

const NETID_PREFIX_RE = /^[a-z]{2,4}[0-9]{1,5}_/i;

/** Drop a leading Cornell NetID prefix from an inbox or subtask filename stem. */
export function publicJobDisplayName(name: string | null | undefined): string | null {
  if (!name || !name.trim()) return null;
  const stem = stripJobExtension(name);
  const display = stem.replace(NETID_PREFIX_RE, "");
  return display || stem;
}

function stripJobExtension(name: string): string {
  const lower = name.toLowerCase();
  for (const ext of [".gcode.3mf", ".3mf.gcode", ".3mf", ".gcode"]) {
    if (lower.endsWith(ext)) return name.slice(0, name.length - ext.length);
  }
  return name;
}

export function printerSlug(printerName: string): string {
  const cleaned = printerName
    .trim()
    .replace(/[^a-zA-Z0-9-._]+/g, "_")
    .replace(/^_+|_+$/g, "");
  const slug = (cleaned || "anon").toLowerCase();
  return slug.replace(/^\.+$/, "anon");
}

/** Fields that must never appear in a browser-facing /api/printers payload. */
export const FORBIDDEN_PUBLIC_PRINTER_KEYS = [
  "serial",
  "ip",
  "access_code",
  "camera_url",
  "gcode_file",
] as const;

export interface PublicPrinterSnapshot {
  id: string;
  name: string;
  connected: boolean;
  state: string | null;
  subtask_name: string | null;
  nozzle_temper: number | null;
  bed_temper: number | null;
  filament_type: string | null;
  model?: string | null;
  mc_percent?: number | null;
  mc_remaining_minutes?: number | null;
}

/** Defense-in-depth sanitizer when proxying station JSON to the browser. */
export function toPublicPrinter(raw: Record<string, unknown>): PublicPrinterSnapshot {
  const name = typeof raw.name === "string" ? raw.name : "Printer";
  const id =
    typeof raw.id === "string" && raw.id
      ? raw.id
      : printerSlug(name);
  return {
    id,
    name,
    connected: Boolean(raw.connected),
    state: typeof raw.state === "string" ? raw.state : raw.state == null ? null : String(raw.state),
    subtask_name: publicJobDisplayName(
      typeof raw.subtask_name === "string" ? raw.subtask_name : null,
    ),
    nozzle_temper: typeof raw.nozzle_temper === "number" ? raw.nozzle_temper : null,
    bed_temper: typeof raw.bed_temper === "number" ? raw.bed_temper : null,
    filament_type: typeof raw.filament_type === "string" ? raw.filament_type : null,
    model: typeof raw.model === "string" ? raw.model : null,
    mc_percent: typeof raw.mc_percent === "number" ? raw.mc_percent : null,
    mc_remaining_minutes:
      typeof raw.mc_remaining_minutes === "number" ? raw.mc_remaining_minutes : null,
  };
}

export function toPublicPrinters(raw: unknown): PublicPrinterSnapshot[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((row) => toPublicPrinter((row ?? {}) as Record<string, unknown>));
}

/** True when any string value looks like a NetID prefix leak or forbidden key is present. */
export function publicPrintersLeak(data: unknown): boolean {
  if (!Array.isArray(data)) return true;
  for (const row of data) {
    if (!row || typeof row !== "object") return true;
    const obj = row as Record<string, unknown>;
    for (const key of FORBIDDEN_PUBLIC_PRINTER_KEYS) {
      if (key in obj && obj[key] != null && obj[key] !== "") return true;
    }
    for (const value of Object.values(obj)) {
      if (typeof value === "string" && NETID_PREFIX_RE.test(value)) return true;
    }
  }
  return false;
}