// uploadLabelToken.ts — mint and validate per-upload label tokens (server-only mint).

import { randomBytes } from "node:crypto";

const TOKEN_RE = /^[A-Za-z0-9_-]{32,128}$/;

export function mintUploadLabelToken(): string {
  return randomBytes(32).toString("base64url");
}

export function isUploadLabelToken(value: unknown): value is string {
  return typeof value === "string" && TOKEN_RE.test(value);
}

export function labelTokenFromClientPayload(clientPayload: string | null): string | null {
  if (!clientPayload) return null;
  try {
    const raw = JSON.parse(clientPayload) as { label_token?: unknown };
    return isUploadLabelToken(raw.label_token) ? raw.label_token : null;
  } catch {
    return null;
  }
}