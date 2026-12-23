// POST /api/personal-prints/download — mint a short-lived station download URL.
// The browser fetches the file directly from the tunnel (never via this route's body).

import { NextResponse } from "next/server";
import { isJobId, STATION_OFFLINE_MESSAGE } from "@/lib/labeling";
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
  if (!isJobId(body.job_id)) {
    return NextResponse.json({ error: "Invalid print." }, { status: 400 });
  }

  const stationBase = process.env.STATION_API_URL;
  if (!stationBase) {
    return NextResponse.json({ error: STATION_OFFLINE_MESSAGE }, { status: 503 });
  }

  try {
    const res = await stationFetch("/api/archive-download-token", {
      method: "POST",
      body: { netid: session.claims.netid, job_id: body.job_id },
    });
    if (!res.ok) {
      const message = await stationErrorMessage(res, "Could not prepare download.");
      return NextResponse.json(
        { error: message },
        { status: res.status >= 400 && res.status < 500 ? res.status : 502 },
      );
    }
    const data = (await res.json()) as { token?: string; filename?: string };
    if (!data.token) {
      return NextResponse.json({ error: "Could not prepare download." }, { status: 502 });
    }
    const base = stationBase.replace(/\/+$/, "");
    return NextResponse.json({
      download_url: `${base}/api/archive-download?d=${encodeURIComponent(data.token)}`,
      filename: data.filename ?? null,
    });
  } catch (err) {
    if (err instanceof StationUnavailableError) {
      return NextResponse.json({ error: STATION_OFFLINE_MESSAGE }, { status: 503 });
    }
    return NextResponse.json({ error: "Could not prepare download." }, { status: 500 });
  }
}