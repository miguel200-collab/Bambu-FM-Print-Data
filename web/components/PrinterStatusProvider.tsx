"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import type { PublicPrinterSnapshot } from "@/lib/publicPrinters";
import { PrinterStatusPoller } from "@/lib/printerStatusPoll";
import {
  fleetStatusFromPrinters,
  stabilizePrinterSnapshots,
  type PrinterFleetStatus,
} from "@/lib/printerStatusUtils";

export interface PrinterStatusValue {
  status: PrinterFleetStatus;
  printers: PublicPrinterSnapshot[];
}

const PrinterStatusContext = createContext<PrinterStatusValue | null>(null);

async function fetchPrintersFromApi(): Promise<PublicPrinterSnapshot[]> {
  const res = await fetch("/api/printers", { cache: "no-store" });
  if (!res.ok) throw new Error(`GET /api/printers failed: ${res.status}`);
  return (await res.json()) as PublicPrinterSnapshot[];
}

export function PrinterStatusProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<PrinterFleetStatus>("loading");
  const [printers, setPrinters] = useState<PublicPrinterSnapshot[]>([]);

  const applyPrinters = useCallback((next: PublicPrinterSnapshot[]) => {
    setPrinters((prev) => stabilizePrinterSnapshots(prev, next));
    setStatus(fleetStatusFromPrinters(next));
  }, []);

  const applyOffline = useCallback(() => {
    setPrinters([]);
    setStatus("offline");
  }, []);

  useEffect(() => {
    const poller = new PrinterStatusPoller(
      {
        fetchPrinters: fetchPrintersFromApi,
        getVisibility: () => document.visibilityState,
        onVisibilityChange: (handler) => {
          document.addEventListener("visibilitychange", handler);
          return () => document.removeEventListener("visibilitychange", handler);
        },
        setInterval: (handler, ms) => window.setInterval(handler, ms),
        clearInterval: (id) => window.clearInterval(id),
      },
      {
        onResult: applyPrinters,
        onError: applyOffline,
      },
    );
    poller.start();
    return () => poller.stop();
  }, [applyOffline, applyPrinters]);

  const value = useMemo(() => ({ status, printers }), [status, printers]);

  return (
    <PrinterStatusContext.Provider value={value}>{children}</PrinterStatusContext.Provider>
  );
}

export function usePrinterStatus(): PrinterStatusValue {
  const ctx = useContext(PrinterStatusContext);
  if (!ctx) {
    throw new Error("usePrinterStatus must be used within PrinterStatusProvider");
  }
  return ctx;
}