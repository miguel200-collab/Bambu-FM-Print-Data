"use client";

import { ProgressBar } from "@tremor/react";
import { useEffect, useState } from "react";
import {
  clampPercent,
  formatTimeLeft,
  remainingMinutesAfterElapsed,
  shouldShowPrintProgress,
} from "@/lib/printProgress";

interface Props {
  state: string | null;
  mc_percent?: number | null;
  mc_remaining_minutes?: number | null;
}

export function PrintProgress({ state, mc_percent, mc_remaining_minutes }: Props) {
  const [syncedAt, setSyncedAt] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    setSyncedAt(Date.now());
    setNow(Date.now());
  }, [state, mc_percent, mc_remaining_minutes]);

  const upper = (state ?? "").toUpperCase();
  const countdown = upper === "RUNNING";

  useEffect(() => {
    if (!countdown || mc_remaining_minutes == null) return;
    const id = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, [countdown, mc_remaining_minutes, syncedAt]);

  if (!shouldShowPrintProgress(state, mc_percent)) {
    return null;
  }

  const percent = clampPercent(mc_percent as number);
  const baseline =
    typeof mc_remaining_minutes === "number" && !Number.isNaN(mc_remaining_minutes)
      ? mc_remaining_minutes
      : null;
  const elapsedMs = countdown ? now - syncedAt : 0;
  const displayRemaining =
    baseline == null
      ? null
      : remainingMinutesAfterElapsed(baseline, elapsedMs, countdown);

  return (
    <div className="print-progress" aria-label={`Print ${percent}% complete`}>
      <div
        className="print-progress-track"
        role="progressbar"
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <ProgressBar value={percent} color="emerald" className="print-progress-tremor" />
      </div>
      <div className="print-progress-meta mono">
        <span>{percent}%</span>
        {displayRemaining != null ? <span>{formatTimeLeft(displayRemaining)}</span> : null}
      </div>
    </div>
  );
}