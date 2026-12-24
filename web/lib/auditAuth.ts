// Server-only gate for the second-labeler pages. The browser sends the staff
// secret; this module compares it and never logs the value.

import { timingSafeEqual } from "node:crypto";

export function auditLabelSecret(): string | null {
  const value = process.env.AUDIT_LABEL_SECRET;
  if (!value || !value.trim()) return null;
  return value;
}

export function auditLabelerId(): string {
  const value = (process.env.AUDIT_LABELER_ID ?? "audit-1").trim();
  return value || "audit-1";
}

export function auditKeyOk(provided: string, secret: string): boolean {
  const a = Buffer.from(provided);
  const b = Buffer.from(secret);
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}

export const BLIND_AUDIT_FIELDS = [
  "job_id",
  "filename",
  "printer_name",
  "start_time",
  "end_time",
  "photos",
] as const;

export function blindAuditJob(row: unknown): Record<string, unknown> | null {
  if (!row || typeof row !== "object") return null;
  const src = row as Record<string, unknown>;
  return {
    job_id: src.job_id,
    filename: src.filename ?? null,
    printer_name: src.printer_name ?? null,
    start_time: src.start_time ?? null,
    end_time: src.end_time ?? null,
    photos: Array.isArray(src.photos) ? src.photos : [],
  };
}
