import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PrinterStatusPoller } from "@/lib/printerStatusPoll";
import type { PrinterSnapshot } from "@/lib/station";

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
        fetchPrinters,
        getVisibility: () => visibility,
        onVisibilityChange: () => () => undefined,
        setInterval: (handler, ms) => {
          expect(ms).toBe(9000);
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

    vi.advanceTimersByTime(9000);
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

  it("drops a pre-stop reply after the poller starts again", async () => {
    const first = deferred<PrinterSnapshot[]>();
    const second = deferred<PrinterSnapshot[]>();
    const fetchPrinters = vi
      .fn()
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise);

    const results: PrinterSnapshot[][] = [];
    const poller = new PrinterStatusPoller(
      {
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
    poller.start();
    await Promise.resolve();
    expect(fetchPrinters).toHaveBeenCalledTimes(2);

    first.resolve([{ ...SAMPLE[0], state: "LATE" }]);
    await vi.runOnlyPendingTimersAsync();
    expect(results).toHaveLength(0);

    second.resolve([{ ...SAMPLE[0], state: "FRESH" }]);
    await vi.runOnlyPendingTimersAsync();
    expect(results).toHaveLength(1);
    expect(results[0][0]?.state).toBe("FRESH");
  });

  it("clears the interval and visibility listener on stop", async () => {
    const fetchPrinters = vi.fn(async () => SAMPLE);
    let visibility: DocumentVisibilityState = "visible";
    const visibilityHandler: { run: (() => void) | null } = { run: null };
    const clearInterval = vi.fn();
    const removeVisibility = vi.fn(() => {
      visibilityHandler.run = null;
    });
    const intervalCallbacks: Array<() => void> = [];

    const poller = new PrinterStatusPoller(
      {
        fetchPrinters,
        getVisibility: () => visibility,
        onVisibilityChange: (handler) => {
          visibilityHandler.run = handler;
          return removeVisibility;
        },
        setInterval: (handler, ms) => {
          expect(ms).toBe(9000);
          intervalCallbacks.push(handler);
          return 7;
        },
        clearInterval,
      },
      { onResult: () => undefined, onError: () => undefined },
    );

    poller.start();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(1);

    poller.stop();
    expect(clearInterval).toHaveBeenCalledWith(7);
    expect(removeVisibility).toHaveBeenCalledTimes(1);

    intervalCallbacks[0]?.();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(1);

    visibility = "hidden";
    visibilityHandler.run?.();
    visibility = "visible";
    visibilityHandler.run?.();
    await vi.runOnlyPendingTimersAsync();
    expect(fetchPrinters).toHaveBeenCalledTimes(1);
  });
});
