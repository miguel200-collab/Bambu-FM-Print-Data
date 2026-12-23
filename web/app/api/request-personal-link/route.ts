// POST /api/request-personal-link — email a signed personal print history link.
// Always returns the same neutral message (no oracle for whether the NetID exists).

import { NextResponse } from "next/server";
import { isCornellNetId } from "@/lib/cornellNetid";
import { buildPersonalPrintLinkEmail, sendViaResend } from "@/lib/email";
import {
  buildPersonalPrintsUrl,
  personalPrintLinkSecret,
  personalPrintLinksEnabled,
  personalPrintLinkTtlSeconds,
  REQUEST_LINK_NEUTRAL_MESSAGE,
  signPersonalPrintToken,
} from "@/lib/personalPrintLinks";
import { clientIp, consumeRateLimit, type RateLimitStore } from "@/lib/simpleRateLimit";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const revalidate = 0;

const NETID_WINDOW_MS = 60 * 60 * 1000;
const IP_WINDOW_MS = 60 * 60 * 1000;
const NETID_LIMIT = 5;
const IP_LIMIT = 30;

const netidBuckets: RateLimitStore = new Map();
const ipBuckets: RateLimitStore = new Map();

const neutral = () => NextResponse.json({ message: REQUEST_LINK_NEUTRAL_MESSAGE });

export async function POST(req: Request) {
  if (!personalPrintLinksEnabled()) {
    return NextResponse.json({ error: "Personal print links are not enabled." }, { status: 501 });
  }

  let body: Record<string, unknown>;
  try {
    body = (await req.json()) as Record<string, unknown>;
  } catch {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }

  const netid = typeof body.netid === "string" ? body.netid.trim().toLowerCase() : "";
  if (!isCornellNetId(netid)) {
    return NextResponse.json({ error: "Enter a valid Cornell NetID." }, { status: 400 });
  }

  const ip = clientIp(req);
  if (
    !consumeRateLimit(netidBuckets, `netid:${netid}`, NETID_LIMIT, NETID_WINDOW_MS) ||
    !consumeRateLimit(ipBuckets, `ip:${ip}`, IP_LIMIT, IP_WINDOW_MS)
  ) {
    return neutral();
  }

  const secret = personalPrintLinkSecret();
  if (!secret) {
    return neutral();
  }

  const token = signPersonalPrintToken(netid, secret);
  const base = process.env.PUBLIC_SITE_URL || new URL(req.url).origin;
  const link = buildPersonalPrintsUrl(base, token);
  const ttlDays = Math.round(personalPrintLinkTtlSeconds() / 86400);

  const apiKey = process.env.RESEND_API_KEY;
  const from = process.env.EMAIL_FROM;
  if (apiKey && from) {
    const email = buildPersonalPrintLinkEmail({ link, days: ttlDays });
    const to = `${netid}@${process.env.EMAIL_DOMAIN || "cornell.edu"}`;
    try {
      await sendViaResend({ apiKey, from, to, ...email });
    } catch {
      /* same neutral response — do not log netid or link */
    }
  }

  return neutral();
}