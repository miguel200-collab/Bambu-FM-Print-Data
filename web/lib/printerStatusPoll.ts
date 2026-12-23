import type { PublicPrinterSnapshot } from "@/lib/publicPrinters";
import { PRINTER_STATUS_POLL_MS } from "@/lib/printerStatusUtils";

export interface PrinterStatusPollDeps {
  pollMs?: number;
  fetchPrinters: () => Promise<PublicPrinterSnapshot[]>;
  getVisibility: () => DocumentVisibilityState;
  onVisibilityChange: (handler: () => void) => () => void;
  setInterval: (handler: () => void, ms: number) => number;
  clearInterval: (id: number) => void;
}

export interface PrinterStatusPollCallbacks {
  onResult: (printers: PublicPrinterSnapshot[]) => void;
  onError: () => void;
}

export class PrinterStatusPoller {
  private requestSeq = 0;
  private inFlight = false;
  private intervalId: number | null = null;
  private stopped = true;
  private pendingVisibleRefetch = false;
  private removeVisibilityListener: (() => void) | null = null;

  constructor(
    private readonly deps: PrinterStatusPollDeps,
    private readonly callbacks: PrinterStatusPollCallbacks,
  ) {}

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    this.removeVisibilityListener = this.deps.onVisibilityChange(() => this.onVisibilityChange());
    this.armInterval();
    void this.runFetch("initial");
  }

  stop(): void {
    this.stopped = true;
    this.disarmInterval();
    this.removeVisibilityListener?.();
    this.removeVisibilityListener = null;
    this.pendingVisibleRefetch = false;
    this.requestSeq += 1;
    this.inFlight = false;
  }

  private onVisibilityChange(): void {
    if (this.stopped) return;
    if (this.deps.getVisibility() === "hidden") {
      this.disarmInterval();
      return;
    }
    this.pendingVisibleRefetch = true;
    if (!this.inFlight) {
      this.pendingVisibleRefetch = false;
      void this.runFetch("visible");
    }
    this.armInterval();
  }

  private armInterval(): void {
    if (this.stopped) return;
    if (this.deps.getVisibility() === "hidden") return;
    this.disarmInterval();
    const ms = this.deps.pollMs ?? PRINTER_STATUS_POLL_MS;
    this.intervalId = this.deps.setInterval(() => {
      void this.runFetch("interval");
    }, ms);
  }

  private disarmInterval(): void {
    if (this.intervalId != null) {
      this.deps.clearInterval(this.intervalId);
      this.intervalId = null;
    }
  }

  private async runFetch(_reason: "initial" | "visible" | "interval"): Promise<void> {
    if (this.stopped) return;
    if (this.deps.getVisibility() === "hidden") return;
    if (this.inFlight) return;

    const seq = ++this.requestSeq;
    this.inFlight = true;
    try {
      const printers = await this.deps.fetchPrinters();
      if (this.stopped || seq !== this.requestSeq) return;
      this.callbacks.onResult(printers);
    } catch {
      if (this.stopped || seq !== this.requestSeq) return;
      this.callbacks.onError();
    } finally {
      this.inFlight = false;
      if (this.pendingVisibleRefetch && !this.stopped && this.deps.getVisibility() !== "hidden") {
        this.pendingVisibleRefetch = false;
        void this.runFetch("visible");
      }
    }
  }
}