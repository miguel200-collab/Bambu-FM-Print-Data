// printProgress.ts — format and visibility rules for the live print progress bar.

const ACTIVE_FOR_PROGRESS = new Set(["RUNNING", "PREPARE", "PAUSE"]);

export function shouldShowPrintProgress(
  state: string | null | undefined,
  mcPercent: number | null | undefined,
): boolean {
  const upper = (state ?? "").toUpperCase();
  if (!ACTIVE_FOR_PROGRESS.has(upper)) return false;
  return typeof mcPercent === "number" && !Number.isNaN(mcPercent);
}

/** Human-readable time left, e.g. "1h 13m left". */
export function formatTimeLeft(totalMinutes: number): string {
  const mins = Math.max(0, Math.ceil(totalMinutes));
  if (mins <= 0) return "0m left";
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  if (h > 0 && m > 0) return `${h}h ${m}m left`;
  if (h > 0) return `${h}h left`;
  return `${m}m left`;
}

/** Count down remaining minutes between station polls (RUNNING only). */
export function remainingMinutesAfterElapsed(
  baselineMinutes: number,
  elapsedMs: number,
  countdown: boolean,
): number {
  if (!countdown || elapsedMs <= 0) return baselineMinutes;
  return Math.max(0, baselineMinutes - elapsedMs / 60_000);
}

export function clampPercent(p: number): number {
  return Math.max(0, Math.min(100, Math.round(p)));
}