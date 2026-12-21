/**
 * @vitest-environment jsdom
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { ConnectionPill } from "@/components/ConnectionPill";
import { PrinterGrid } from "@/components/PrinterGrid";
import { UploadForm } from "@/components/UploadForm";
import { PrinterStatusProvider } from "@/components/PrinterStatusProvider";
import type { PrinterSnapshot } from "@/lib/station";

const SAMPLE: PrinterSnapshot[] = [
  {
    name: "The Allee",
    serial: "01S00C123456789",
    ip: "10.0.0.3",
    connected: true,
    state: "IDLE",
    subtask_name: null,
    gcode_file: null,
    nozzle_temper: 25,
    bed_temper: 25,
    filament_type: "PLA",
    camera_url: null,
    mc_percent: null,
    mc_remaining_minutes: null,
  },
];

function HomeShell() {
  return createElement(
    PrinterStatusProvider,
    null,
    createElement(ConnectionPill),
    createElement(PrinterGrid),
    createElement(UploadForm),
  );
}

async function flushEffects(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
  });
}

describe("shared printer status", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("server and client first renders show loading, not Station offline", () => {
    const html = renderToStaticMarkup(createElement(HomeShell));
    expect(html).toContain("Loading printer status");
    expect(html).toContain("Loading live printer status");
    expect(html).not.toContain("Station offline");
  });

  it("grid and pill share one /api/printers fetch per 9 s tick", async () => {
    const fetchMock = vi.fn(async () =>
      Response.json(SAMPLE, { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(createElement(HomeShell));
    await flushEffects();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/printers", expect.objectContaining({ cache: "no-store" }));

    await act(async () => {
      vi.advanceTimersByTime(8999);
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      vi.advanceTimersByTime(1);
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);

    await act(async () => {
      vi.advanceTimersByTime(9000);
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("fills the upload target dropdown from the shared printer list", async () => {
    const fetchMock = vi.fn(async () =>
      Response.json(SAMPLE, { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(createElement(HomeShell));
    await flushEffects();
    const select = screen.getByLabelText("Target printer") as HTMLSelectElement;
    expect(select.options.length).toBe(2);
    expect(select.options[1]?.text).toBe("The Allee — IDLE");
  });
});