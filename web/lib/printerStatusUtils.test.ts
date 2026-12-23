import { describe, expect, it } from "vitest";
import type { PublicPrinterSnapshot } from "@/lib/publicPrinters";
import {
  printerSnapshotsEqual,
  stabilizePrinterSnapshots,
} from "@/lib/printerStatusUtils";

const base: PublicPrinterSnapshot = {
  id: "the_allee",
  name: "The Allee",
  connected: true,
  state: "RUNNING",
  subtask_name: "part",
  nozzle_temper: 215,
  bed_temper: 60,
  filament_type: "PLA",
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