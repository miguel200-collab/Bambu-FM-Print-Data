// GET /api/personal-prints?t=<signed> — list prints for the NetID bound to the link.

import { NextResponse } from "next/server";
import { STATION_OFFLINE_MESSAGE, type MyPrintsResponse } from "@/lib/labeling";
import { requirePersonalPrintSession } from "@/lib/personalPrintSession";
import {
  StationUnavailableError,
  stationErrorMessage,
  stationFetch,
} from "@/lib/stationServer";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const revalidate = 0;

export async function GET(req: Request) {
  const token = new URL(req.url).searchParams.get("t");
  const session = requirePersonalPrintSession(token);
  if (!session.ok) {
    return NextResponse.json({ error: session.error }, { status: session.status });
  }

  try {
    const res = await stationFetch(
      `/api/my-prints?netid=${encodeURIComponent(session.claims.netid)}`,
    );
    if (!res.ok) {
      const message = await stationErrorMessage(res, "Could not load your prints.");
      return NextResponse.json(
        { error: message },
        { status: res.status >= 400 && res.status < 500 ? res.status : 502 },
      );
    }
    const data = (await res.json()) as MyPrintsResponse;
    if (Array.isArray(data.prints)) {
      data.prints = data.prints.map((row) => {
        const { label_token: _removed, ...rest } = row as Record<string, unknown> & typeof row;
        return rest;
      });
    }
    return NextResponse.json(data);
  } catch (err) {
    if (err instanceof StationUnavailableError) {
      return NextResponse.json({ error: STATION_OFFLINE_MESSAGE }, { status: 503 });
    }
    return NextResponse.json({ error: "Could not load your prints." }, { status: 500 });
  }
}