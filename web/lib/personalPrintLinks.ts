// personalPrintLinks.ts — signed links that open ONE student's print history.
// Separate from per-print label links (labelLinks.ts): scope is a NetID, not a job.
//
// SERVER-ONLY: uses node:crypto and reads secrets.

import { createHmac, timingSafeEqual } from "node:crypto";
import { labelLinkSecret } from "./labelLinks";
import type { Env } from "./labelLinks";
export type { Env } from "./labelLinks";
import { normalizeNetId } from "./labeling";

export const DEFAULT_PERSONAL_LINK_TTL_DAYS = 7;
export const PERSONAL_LINK_PURPOSE = "makerlab-personal-print-v1";

const MIN_SECRET_LENGTH = 16;
const MAX_TOKEN_LENGTH = 4096;

export interface PersonalPrintClaims {
  netid: string;
  exp: number;
}

export type PersonalVerifyResult =
  | { ok: true; claims: PersonalPrintClaims }
  | { ok: false; reason: "malformed" | "bad-signature" | "expired" };

const nowSeconds = () => Math.floor(Date.now() / 1000);

function mac(secret: string, data: string): Buffer {
  return createHmac("sha256", secret).update(data).digest();
}

function assertSecret(secret: string): void {
  if (typeof secret !== "string" || secret.length < MIN_SECRET_LENGTH) {
    throw new Error(`personal print link secret must be at least ${MIN_SECRET_LENGTH} characters`);
  }
}

/** Derive a dedicated MAC key from LABEL_LINK_SECRET unless PERSONAL_PRINT_LINK_SECRET is set. */
export function personalPrintLinkSecret(env: Env = process.env): string | null {
  const explicit = env.PERSONAL_PRINT_LINK_SECRET;
  if (explicit && explicit.length >= MIN_SECRET_LENGTH) return explicit;
  const base = labelLinkSecret(env);
  if (!base) return null;
  return createHmac("sha256", base).update(PERSONAL_LINK_PURPOSE).digest("base64url");
}

export function personalPrintLinkTtlSeconds(env: Env = process.env): number {
  const raw = env.PERSONAL_PRINT_LINK_TTL_DAYS;
  const days = raw ? Number.parseInt(raw, 10) : DEFAULT_PERSONAL_LINK_TTL_DAYS;
  if (!Number.isFinite(days) || days < 1 || days > 90) {
    return DEFAULT_PERSONAL_LINK_TTL_DAYS * 24 * 60 * 60;
  }
  return days * 24 * 60 * 60;
}

export function personalPrintLinksEnabled(env: Env = process.env): boolean {
  return env.PERSONAL_PRINT_LINKS_ENABLED === "true";
}

export function signPersonalPrintToken(
  netid: string,
  secret: string,
  now: number = nowSeconds(),
  ttlSeconds?: number,
  env?: Env,
): string {
  assertSecret(secret);
  const normalized = normalizeNetId(netid);
  if (!normalized) throw new Error("netid is required");
  const ttl = ttlSeconds ?? personalPrintLinkTtlSeconds(env);
  const payload = Buffer.from(
    JSON.stringify({ n: normalized, exp: now + ttl, v: 1 }),
  ).toString("base64url");
  return `${payload}.${mac(secret, payload).toString("base64url")}`;
}

export function verifyPersonalPrintToken(
  token: unknown,
  secret: string,
  now: number = nowSeconds(),
): PersonalVerifyResult {
  assertSecret(secret);
  if (typeof token !== "string" || token.length > MAX_TOKEN_LENGTH) {
    return { ok: false, reason: "malformed" };
  }
  const parts = token.split(".");
  if (parts.length !== 2 || !parts[0] || !parts[1]) return { ok: false, reason: "malformed" };
  const [payload, signature] = parts;

  const expected = mac(secret, payload);
  const given = Buffer.from(signature, "base64url");
  if (given.length !== expected.length || !timingSafeEqual(given, expected)) {
    return { ok: false, reason: "bad-signature" };
  }

  let raw: { n?: unknown; exp?: unknown; v?: unknown };
  try {
    raw = JSON.parse(Buffer.from(payload, "base64url").toString("utf-8"));
  } catch {
    return { ok: false, reason: "malformed" };
  }
  const netid = normalizeNetId(raw.n);
  if (!netid || raw.v !== 1 || typeof raw.exp !== "number" || !Number.isFinite(raw.exp)) {
    return { ok: false, reason: "malformed" };
  }
  if (now >= raw.exp) return { ok: false, reason: "expired" };

  return { ok: true, claims: { netid, exp: raw.exp } };
}

export function buildPersonalPrintsUrl(baseUrl: string, token: string): string {
  return `${baseUrl.replace(/\/+$/, "")}/my-prints?t=${encodeURIComponent(token)}`;
}

export { REQUEST_LINK_NEUTRAL_MESSAGE } from "./personalPrintMessages";