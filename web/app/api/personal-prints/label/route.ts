// POST /api/personal-prints/label — label a print using a personal history link.

import { NextResponse } from "next/server";
import { isJobId, isOutcome, STATION_OFFLINE_MESSAGE } from "@/lib/labeling";
import { requirePersonalPrintSession } from "@/lib/personalPrintSession";
import {
  StationUnavailableError,
  stationErrorMessage,
  stationFetch,
} from "@/lib/stationServer";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const revalidate = 0;

export async function POST(req: Request) {
  let body: Record<string, unknown>;
  try {
    body = (await req.json()) as Record<string, unknown>;
  } catch {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }

  const session = requirePersonalPrintSession(body.token);
  if (!session.ok) {
    return NextResponse.json({ error: session.error }, { status: session.status });
  }
  if (!isJobId(body.job_id) || !isOutcome(body.outcome)) {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }

  try {
    const res = await stationFetch("/api/label-webhook", {
      method: "POST",
      body: {
        job_id: body.job_id,
        outcome: body.outcome,
        source: "personal",
        netid: session.claims.netid,
        cancel_reason: body.cancel_reason,
        cancel_reason_text: body.cancel_reason_text,
      },
    });
    if (!res.ok) {
      const message = await stationErrorMessage(res, "Could not save your label.");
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
    return NextResponse.json({ error: "Could not save your label." }, { status: 500 });
  }
}