import { PrintProgress } from "@/components/PrintProgress";
import { StatusBadge } from "@/components/StatusBadge";
import { printerImageAlt } from "@/lib/printerImages";
import type { PublicPrinterSnapshot } from "@/lib/publicPrinters";

interface Props {
  printer: PublicPrinterSnapshot;
  /** Static photo for this printer's model (see lib/printerImages.ts). */
  imageSrc: string;
}

function fmtTemp(t: number | null): string {
  return t == null ? "—" : `${t.toFixed(0)}°C`;
}

export function PrinterCard({ printer, imageSrc }: Props) {
  const state = (printer.state || (printer.connected ? "IDLE" : "OFFLINE")).toUpperCase();
  const alt = printerImageAlt(printer.model ?? printer.name);

  return (
    <article className="card">
      <div className="card-head">
        <div className="card-name">{printer.name}</div>
        <StatusBadge state={state} connected={printer.connected} />
      </div>

      <div className="printer-photo">
        <img className="printer-image" src={imageSrc} alt={alt} />
      </div>

      <PrintProgress
        state={printer.state}
        mc_percent={printer.mc_percent}
        mc_remaining_minutes={printer.mc_remaining_minutes}
      />

      {printer.connected ? (
        <div className="metrics">
          <div className="metric">
            <span className="metric-label">Nozzle</span>
            <span className="metric-value mono">{fmtTemp(printer.nozzle_temper)}</span>
          </div>
          <div className="metric">
            <span className="metric-label">Bed</span>
            <span className="metric-value mono">{fmtTemp(printer.bed_temper)}</span>
          </div>
          <div className="metric">
            <span className="metric-label">Filament</span>
            <span className="metric-value">{printer.filament_type ?? "—"}</span>
          </div>
          <div className="metric">
            <span className="metric-label">File</span>
            <span className="metric-value mono" title={printer.subtask_name ?? ""}>
              {printer.subtask_name ?? "—"}
            </span>
          </div>
        </div>
      ) : null}
    </article>
  );
}
