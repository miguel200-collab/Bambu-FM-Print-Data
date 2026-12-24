"use client";

import { PrinterCard } from "@/components/PrinterCard";
import { Reveal } from "@/components/Reveal";
import { usePrinterStatus } from "@/components/PrinterStatusProvider";
import { printerImage } from "@/lib/printerImages";

export function PrinterGrid() {
  const { status, printers } = usePrinterStatus();

  const online = status === "online";

  return (
    <section id="printers" className="section">
      <div className="section-head">
        <div>
          <span className="section-index mono">[ 01 ]</span>
          <span className="section-title">Printers</span>
        </div>
        <span className="section-meta">{status === "loading" ? "loading" : ""}</span>
      </div>

      {status === "loading" ? (
        <div className="center-note" aria-busy="true">
          <span className="loading-bar" aria-hidden="true" />
          Loading printer status…
        </div>
      ) : online ? (
        <div className="grid">
          {printers.map((p, i) => (
            <Reveal key={p.id} delay={Math.min(i, 4) * 0.05}>
              <PrinterCard printer={p} imageSrc={printerImage(p.model ?? p.name)} />
            </Reveal>
          ))}
        </div>
      ) : (
        <div className="center-note">
          Printer status is unavailable right now. Try again in a few minutes.
        </div>
      )}
    </section>
  );
}
