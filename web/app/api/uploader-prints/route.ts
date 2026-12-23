// POST /api/uploader-prints — prints this browser may label (token-gated listing).

import { NextResponse } from "next/server";
import { normalizeNetId, STATION_OFFLINE_MESSAGE } from "@/lib/labeling";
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

  const netid = normalizeNetId(body.netid);
  if (!netid) {
    return NextResponse.json({ error: "Enter your NetID." }, { status: 400 });
  }

  const rawTokens = body.label_tokens;
  const labelTokens = Array.isArray(rawTokens)
    ? rawTokens.filter((t): t is string => typeof t === "string" && t.trim().length > 0)
    : [];

  try {
    const res = await stationFetch("/api/uploader-prints", {
      method: "POST",
      body: { netid, label_tokens: labelTokens },
    });
    if (!res.ok) {
      const message = await stationErrorMessage(res, "Could not load your prints.");
      return NextResponse.json(
        { error: message },
        { status: res.status >= 400 && res.status < 500 ? res.status : 502 },
      );
    }
    const data = (await res.json()) as { prints?: unknown[] };
    if (Array.isArray(data.prints)) {
      data.prints = data.prints.map((row) => {
        if (row && typeof row === "object") {
          const { label_token: _removed, ...rest } = row as Record<string, unknown>;
          return rest;
        }
        return row;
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