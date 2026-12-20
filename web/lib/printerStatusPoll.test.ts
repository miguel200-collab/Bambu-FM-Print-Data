import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PrinterStatusPoller } from "@/lib/printerStatusPoll";
import type { PrinterSnapshot } from "@/lib/station";
import { PRINTER_STATUS_POLL_MS } from "@/lib/printerStatusUtils";

const SAMPLE: PrinterSnapshot[] = [
  {
    name: "Test",
    serial: "ABC",
    ip: "10.0.0.1",
    connected: true,
    state: "IDLE",
    subtask_name: null,
    gcode_file: null,
    nozzle_temper: null,
    bed_temper: null,
    filament_type: null,
    camera_url: null,
  },
];

function deferred<T>(): { promise: Promise<T>; resolve: (v: T) => void } {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

describe("PrinterStatusPoller", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("polls on the 9 s interval and issues one fetch per tick", async () => {
    const fetchPrinters = vi.fn(async () => SAMPLE);
    let visibility: DocumentVisibilityState = "visible";
    const intervalCallbacks: Array<() => void> = [];
    const poller = new PrinterStatusPoller(
      {
        pollMs: PRINTER_STATUS_POLL_MS,
        fetchPrinters,
        getVisibility: () => visibility,
        onVisibilityChange: () => () => undefined,
        setInterval: (handler, ms) => {
          expect(ms).toBe(PRINTER_STATUS_POLL_MS);
          intervalCallbacks.push(handler);
          return intervalCallbacks.length;
        },
        clearInterval: () => undefined,
      },
      { onResult: () => undefined, onError: () => undefined },
    );

    poller.start();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(1);

    intervalCallbacks[0]?.();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(2);

    vi.advanceTimersByTime(PRINTER_STATUS_POLL_MS);
    intervalCallbacks[0]?.();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(3);
  });

  it("does not poll while hidden and refetches once when visible", async () => {
    const fetchPrinters = vi.fn(async () => SAMPLE);
    let visibility: DocumentVisibilityState = "visible";
    const visibilityHandler: { run: (() => void) | null } = { run: null };
    const intervalCallbacks: Array<() => void> = [];

    const poller = new PrinterStatusPoller(
      {
        pollMs: PRINTER_STATUS_POLL_MS,
        fetchPrinters,
        getVisibility: () => visibility,
        onVisibilityChange: (handler) => {
          visibilityHandler.run = handler;
          return () => {
            visibilityHandler.run = null;
          };
        },
        setInterval: (handler) => {
          intervalCallbacks.push(handler);
          return intervalCallbacks.length;
        },
        clearInterval: () => undefined,
      },
      { onResult: () => undefined, onError: () => undefined },
    );

    poller.start();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(1);

    visibility = "hidden";
    visibilityHandler.run?.();
    intervalCallbacks[0]?.();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(1);

    visibility = "visible";
    visibilityHandler.run?.();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(2);
  });

  it("ignores stale replies and does not start a fetch while one is in flight", async () => {
    const first = deferred<PrinterSnapshot[]>();
    const fetchPrinters = vi
      .fn()
      .mockImplementationOnce(() => first.promise)
      .mockImplementation(async () => [{ ...SAMPLE[0], state: "RUNNING" }]);

    const results: PrinterSnapshot[][] = [];
    const intervalCallbacks: Array<() => void> = [];

    const poller = new PrinterStatusPoller(
      {
        pollMs: PRINTER_STATUS_POLL_MS,
        fetchPrinters,
        getVisibility: () => "visible",
        onVisibilityChange: () => () => undefined,
        setInterval: (handler) => {
          intervalCallbacks.push(handler);
          return 1;
        },
        clearInterval: () => undefined,
      },
      {
        onResult: (printers) => results.push(printers),
        onError: () => undefined,
      },
    );

    poller.start();
    await Promise.resolve();
    expect(fetchPrinters).toHaveBeenCalledTimes(1);

    intervalCallbacks[0]?.();
    await Promise.resolve();
    expect(fetchPrinters).toHaveBeenCalledTimes(1);

    first.resolve([{ ...SAMPLE[0], state: "STALE" }]);
    await vi.runOnlyPendingTimersAsync();
    expect(results).toHaveLength(1);
    expect(results[0][0]?.state).toBe("STALE");

    intervalCallbacks[0]?.();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(2);
    expect(results.at(-1)?.[0]?.state).toBe("RUNNING");
  });

  it("drops late replies after stop invalidates the sequence", async () => {
    const first = deferred<PrinterSnapshot[]>();
    const fetchPrinters = vi
      .fn()
      .mockImplementationOnce(() => first.promise)
      .mockImplementation(async () => SAMPLE);

    const results: PrinterSnapshot[][] = [];
    const poller = new PrinterStatusPoller(
      {
        pollMs: PRINTER_STATUS_POLL_MS,
        fetchPrinters,
        getVisibility: () => "visible",
        onVisibilityChange: () => () => undefined,
        setInterval: () => 1,
        clearInterval: () => undefined,
      },
      {
        onResult: (printers) => results.push(printers),
        onError: () => undefined,
      },
    );

    poller.start();
    await Promise.resolve();
    poller.stop();
    first.resolve([{ ...SAMPLE[0], state: "LATE" }]);
    await vi.runOnlyPendingTimersAsync();
    expect(results).toHaveLength(0);
  });
});