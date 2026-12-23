// personalPrintSession.ts — verify a personal print link token from API routes.

import {
  personalPrintLinkSecret,
  personalPrintLinksEnabled,
  verifyPersonalPrintToken,
  type Env,
  type PersonalPrintClaims,
} from "./personalPrintLinks";

export type PersonalSessionResult =
  | { ok: true; claims: PersonalPrintClaims; secret: string }
  | { ok: false; status: number; error: string };

export function requirePersonalPrintSession(
  token: unknown,
  env: Env = process.env,
  now?: number,
): PersonalSessionResult {
  if (!personalPrintLinksEnabled(env)) {
    return { ok: false, status: 501, error: "Personal print links are not enabled." };
  }
  const secret = personalPrintLinkSecret(env);
  if (!secret) {
    return { ok: false, status: 501, error: "Personal print links are not configured." };
  }
  const verified = verifyPersonalPrintToken(token, secret, now);
  if (!verified.ok) {
    const status = verified.reason === "expired" ? 410 : verified.reason === "malformed" ? 400 : 403;
    const error =
      verified.reason === "expired"
        ? "This link has expired. Request a new one from the site."
        : "This link is not valid.";
    return { ok: false, status, error };
  }
  return { ok: true, claims: verified.claims, secret };
}