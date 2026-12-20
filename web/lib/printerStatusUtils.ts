import type { PrinterSnapshot } from "@/lib/station";

export type PrinterFleetStatus = "loading" | "online" | "offline";

export const PRINTER_STATUS_POLL_MS = 9000;

export function printerSnapshotsEqual(a: PrinterSnapshot, b: PrinterSnapshot): boolean {
  return (
    a.name === b.name &&
    a.serial === b.serial &&
    a.ip === b.ip &&
    a.model === b.model &&
    a.connected === b.connected &&
    a.state === b.state &&
    a.subtask_name === b.subtask_name &&
    a.gcode_file === b.gcode_file &&
    a.nozzle_temper === b.nozzle_temper &&
    a.bed_temper === b.bed_temper &&
    a.filament_type === b.filament_type &&
    a.camera_url === b.camera_url &&
    a.mc_percent === b.mc_percent &&
    a.mc_remaining_minutes === b.mc_remaining_minutes
  );
}

/** Keep object identity for unchanged printers so PrintProgress does not reset every tick. */
export function stabilizePrinterSnapshots(
  prev: PrinterSnapshot[],
  next: PrinterSnapshot[],
): PrinterSnapshot[] {
  if (prev.length === 0) return next;
  const bySerial = new Map(prev.map((p) => [p.serial, p]));
  return next.map((p) => {
    const old = bySerial.get(p.serial);
    if (old && printerSnapshotsEqual(old, p)) return old;
    return p;
  });
}

export function fleetStatusFromPrinters(printers: PrinterSnapshot[]): Exclude<PrinterFleetStatus, "loading"> {
  return printers.length > 0 ? "online" : "offline";
}