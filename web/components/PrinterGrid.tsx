"use client";

import { PrinterCard } from "@/components/PrinterCard";
import { usePrinterStatus } from "@/components/PrinterStatusProvider";
import { printerImage } from "@/lib/printerImages";

export function PrinterGrid() {
  const { status, printers } = usePrinterStatus();

  const online = status === "online";
  const connectedCount = printers.filter((p) => p.connected).length;

  return (
    <section id="printers" className="section">
      <div className="section-head">
        <div>
          <span className="section-index mono">[ 01 ]</span>
          <span className="section-title">Printers</span>
        </div>
        <span className="section-meta">
          {status === "loading"
            ? "loading"
            : online
              ? `${connectedCount} live`
              : "offline"}
        </span>
      </div>

      {status === "loading" ? (
        <div className="center-note" aria-busy="true">
          Loading live printer status from the MakerLAB station…
        </div>
      ) : online ? (
        <div className="grid">
          {printers.map((p) => (
            <PrinterCard
              key={p.serial}
              printer={p}
              imageSrc={printerImage(p.model ?? p.name)}
            />
          ))}
        </div>
      ) : (
        <div className="center-note">
          The station is not reachable right now. Printer status will appear here
          once the dedicated laptop is online.
        </div>
      )}
    </section>
  );
}