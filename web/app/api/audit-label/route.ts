// /api/audit-label — staff second label. Never writes the student label.

import { NextResponse } from "next/server";
import { auditKeyOk, auditLabelSecret, auditLabelerId } from "@/lib/auditAuth";
import { isJobId, isOutcome, STATION_OFFLINE_MESSAGE } from "@/lib/labeling";
import {
  StationUnavailableError,
  stationErrorMessage,
  stationFetch,
} from "@/lib/stationServer";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const revalidate = 0;

export async function POST(req: Request) {
  const secret = auditLabelSecret();
  if (!secret) {
    return NextResponse.json({ error: "Audit labeling is not configured." }, { status: 503 });
  }
  const provided = req.headers.get("x-audit-key") ?? "";
  if (!auditKeyOk(provided, secret)) {
    return NextResponse.json({ error: "Audit key is not valid." }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }
  const { job_id, outcome, cancel_reason, cancel_reason_text } = (body ?? {}) as Record<
    string,
    unknown
  >;
  if (!isJobId(job_id)) return NextResponse.json({ error: "Invalid print." }, { status: 400 });
  if (!isOutcome(outcome)) return NextResponse.json({ error: "Invalid outcome." }, { status: 400 });

  try {
    const res = await stationFetch("/api/audit-label-webhook", {
      method: "POST",
      body: {
        job_id,
        outcome,
        labeler_id: auditLabelerId(),
        cancel_reason,
        cancel_reason_text,
      },
    });
    if (!res.ok) {
      const message = await stationErrorMessage(res, "Could not save the audit label.");
      return NextResponse.json(
        { error: message },
        { status: res.status >= 400 && res.status < 500 ? res.status : 502 },
      );
    }
    return NextResponse.json(await res.json());
  } catch (err) {
    if (err instanceof StationUnavailableError) {
      return NextResponse.json({ error: STATION_OFFLINE_MESSAGE }, { status: 503 });
    }
    return NextResponse.json({ error: "Could not save the audit label." }, { status: 500 });
  }
}
