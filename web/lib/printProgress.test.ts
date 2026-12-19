import { describe, expect, it } from "vitest";

import {
  formatTimeLeft,
  remainingMinutesAfterElapsed,
  shouldShowPrintProgress,
} from "./printProgress";

describe("printProgress", () => {
  it("formats hours and minutes", () => {
    expect(formatTimeLeft(73)).toBe("1h 13m left");
    expect(formatTimeLeft(60)).toBe("1h left");
    expect(formatTimeLeft(5)).toBe("5m left");
  });

  it("shows progress only for active states with a percent", () => {
    expect(shouldShowPrintProgress("RUNNING", 42)).toBe(true);
    expect(shouldShowPrintProgress("IDLE", 42)).toBe(false);
    expect(shouldShowPrintProgress("RUNNING", null)).toBe(false);
    expect(shouldShowPrintProgress("RUNNING", undefined)).toBe(false);
  });

  it("counts down remaining minutes when enabled", () => {
    expect(remainingMinutesAfterElapsed(73, 0, false)).toBe(73);
    expect(remainingMinutesAfterElapsed(73, 60_000, true)).toBe(72);
  });
});