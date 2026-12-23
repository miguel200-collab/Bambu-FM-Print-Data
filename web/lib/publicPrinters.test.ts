import { describe, expect, it } from "vitest";

import {
  FORBIDDEN_PUBLIC_PRINTER_KEYS,
  publicJobDisplayName,
  publicPrintersLeak,
  toPublicPrinters,
} from "./publicPrinters";

describe("publicPrinters", () => {
  it("strips NetID prefixes from display filenames", () => {
    expect(publicJobDisplayName("cd5678_bracket.gcode.3mf")).toBe("bracket");
    expect(publicJobDisplayName("part.gcode.3mf")).toBe("part");
  });

  it("redacts forbidden keys when converting station JSON", () => {
    const rows = toPublicPrinters([
      {
        name: "The Allee",
        serial: "SECRET",
        ip: "10.0.0.1",
        access_code: "nope",
        connected: true,
        state: "IDLE",
        subtask_name: "ab1234_benchy",
        camera_url: "http://lan/jpg",
        nozzle_temper: 210,
        bed_temper: 60,
        filament_type: "PLA",
      },
    ]);
    expect(publicPrintersLeak(rows)).toBe(false);
    for (const key of FORBIDDEN_PUBLIC_PRINTER_KEYS) {
      expect(rows[0]).not.toHaveProperty(key);
    }
    expect(rows[0].subtask_name).toBe("benchy");
    expect(rows[0].id).toBe("the_allee");
  });

  it("allows progress fields without leaking secrets or NetIDs", () => {
    const rows = toPublicPrinters([
      {
        id: "the_allee",
        name: "The Allee",
        connected: true,
        state: "RUNNING",
        subtask_name: "bracket",
        mc_percent: 50,
        mc_remaining_minutes: 30,
        nozzle_temper: 220,
        bed_temper: 60,
        filament_type: "PLA",
      },
    ]);
    expect(publicPrintersLeak(rows)).toBe(false);
    expect(rows[0].mc_percent).toBe(50);
    expect(rows[0].mc_remaining_minutes).toBe(30);
  });

  it("detects leaks in raw payloads", () => {
    expect(publicPrintersLeak([{ serial: "x", name: "p", connected: true }])).toBe(true);
    expect(publicPrintersLeak([{ name: "p", connected: true, subtask_name: "ab12_file" }])).toBe(
      true,
    );
  });
});