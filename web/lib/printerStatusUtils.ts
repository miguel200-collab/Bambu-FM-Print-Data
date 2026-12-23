import type { PublicPrinterSnapshot } from "@/lib/publicPrinters";

export type PrinterFleetStatus = "loading" | "online" | "offline";

export const PRINTER_STATUS_POLL_MS = 9000;

export function printerSnapshotsEqual(
  a: PublicPrinterSnapshot,
  b: PublicPrinterSnapshot,
): boolean {
  return (
    a.id === b.id &&
    a.name === b.name &&
    a.model === b.model &&
    a.connected === b.connected &&
    a.state === b.state &&
    a.subtask_name === b.subtask_name &&
    a.nozzle_temper === b.nozzle_temper &&
    a.bed_temper === b.bed_temper &&
    a.filament_type === b.filament_type &&
    a.mc_percent === b.mc_percent &&
    a.mc_remaining_minutes === b.mc_remaining_minutes
  );
}

/** Keep object identity for unchanged printers so PrintProgress does not reset every tick. */
export function stabilizePrinterSnapshots(
  prev: PublicPrinterSnapshot[],
  next: PublicPrinterSnapshot[],
): PublicPrinterSnapshot[] {
  if (prev.length === 0) return next;
  const byId = new Map(prev.map((p) => [p.id, p]));
  return next.map((p) => {
    const old = byId.get(p.id);
    if (old && printerSnapshotsEqual(old, p)) return old;
    return p;
  });
}

export function fleetStatusFromPrinters(
  printers: PublicPrinterSnapshot[],
): Exclude<PrinterFleetStatus, "loading"> {
  return printers.length > 0 ? "online" : "offline";
}