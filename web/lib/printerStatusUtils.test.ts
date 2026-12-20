import { describe, expect, it } from "vitest";
import type { PrinterSnapshot } from "@/lib/station";
import {
  printerSnapshotsEqual,
  stabilizePrinterSnapshots,
} from "@/lib/printerStatusUtils";

const base: PrinterSnapshot = {
  name: "The Allee",
  serial: "S1",
  ip: "10.0.0.2",
  connected: true,
  state: "RUNNING",
  subtask_name: "part.gcode.3mf",
  gcode_file: null,
  nozzle_temper: 215,
  bed_temper: 60,
  filament_type: "PLA",
  camera_url: null,
  mc_percent: 10,
  mc_remaining_minutes: 90,
};

describe("stabilizePrinterSnapshots", () => {
  it("reuses object identity when telemetry is unchanged", () => {
    const prev = [base];
    const next = [{ ...base }];
    expect(printerSnapshotsEqual(prev[0], next[0])).toBe(true);
    const merged = stabilizePrinterSnapshots(prev, next);
    expect(merged[0]).toBe(prev[0]);
  });

  it("uses a new object when mc_percent changes", () => {
    const prev = [base];
    const next = [{ ...base, mc_percent: 11 }];
    const merged = stabilizePrinterSnapshots(prev, next);
    expect(merged[0]).not.toBe(prev[0]);
    expect(merged[0].mc_percent).toBe(11);
  });
});