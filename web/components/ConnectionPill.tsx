"use client";

import { usePrinterStatus } from "@/components/PrinterStatusProvider";

export function ConnectionPill() {
  const { status, printers } = usePrinterStatus();

  if (status === "loading") {
    return (
      <span className="live" aria-busy="true">
        <span className="dot off" />
        Loading printer status…
      </span>
    );
  }

  const online = status === "online";
  const connectedCount = printers.filter((p) => p.connected).length;

  return (
    <span className="live">
      <span className={`dot${online ? "" : " off"}`} />
      {online
        ? `${connectedCount}/${printers.length} printers connected`
        : "Station offline"}
    </span>
  );
}