// /api/audit-queue — staff second-labeler list. Not a student NetID flow.

import { NextResponse } from "next/server";
import { auditKeyOk, auditLabelSecret, blindAuditJob } from "@/lib/auditAuth";
import { STATION_OFFLINE_MESSAGE } from "@/lib/labeling";
import {
  StationUnavailableError,
  stationErrorMessage,
  stationFetch,
} from "@/lib/stationServer";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const revalidate = 0;

export async function GET(req: Request) {
  const secret = auditLabelSecret();
  if (!secret) {
    return NextResponse.json({ error: "Audit labeling is not configured." }, { status: 503 });
  }
  const provided = req.headers.get("x-audit-key") ?? "";
  if (!auditKeyOk(provided, secret)) {
    return NextResponse.json({ error: "Audit key is not valid." }, { status: 401 });
  }

  try {
    const res = await stationFetch("/api/audit-queue");
    if (!res.ok) {
      const message = await stationErrorMessage(res, "Could not load the audit queue.");
      return NextResponse.json(
        { error: message },
        { status: res.status >= 400 && res.status < 500 ? res.status : 502 },
      );
    }
    const data = (await res.json()) as { window_days?: unknown; jobs?: unknown[] };
    const jobs = Array.isArray(data.jobs)
      ? data.jobs.map(blindAuditJob).filter((row) => row !== null)
      : [];
    return NextResponse.json({ window_days: data.window_days ?? 14, jobs });
  } catch (err) {
    if (err instanceof StationUnavailableError) {
      return NextResponse.json({ error: STATION_OFFLINE_MESSAGE }, { status: 503 });
    }
    return NextResponse.json({ error: "Could not load the audit queue." }, { status: 500 });
  }
}
