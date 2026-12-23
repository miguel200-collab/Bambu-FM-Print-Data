import { createHmac } from "node:crypto";
import { describe, expect, it } from "vitest";
import {
  PERSONAL_LINK_PURPOSE,
  buildPersonalPrintsUrl,
  personalPrintLinkSecret,
  personalPrintLinkTtlSeconds,
  signPersonalPrintToken,
  verifyPersonalPrintToken,
} from "./personalPrintLinks";

const BASE_SECRET = "0123456789abcdef-base-secret";
const NOW = 1_800_000_000;

function derivedSecret(): string {
  return createHmac("sha256", BASE_SECRET).update(PERSONAL_LINK_PURPOSE).digest("base64url");
}

describe("personal print tokens", () => {
  it("round-trips with derived secret", () => {
    const secret = derivedSecret();
    const token = signPersonalPrintToken("ab123", secret, NOW, 3600);
    const r = verifyPersonalPrintToken(token, secret, NOW + 10);
    expect(r.ok && r.claims.netid).toBe("ab123");
  });

  it("rejects tampered, expired, and wrong-netid scope via payload edits", () => {
    const secret = derivedSecret();
    const token = signPersonalPrintToken("ab123", secret, NOW, 3600);
    const [payload, sig] = token.split(".");
    expect(verifyPersonalPrintToken(token, secret, NOW + 3601)).toEqual({
      ok: false,
      reason: "expired",
    });
    const evil = Buffer.from(JSON.stringify({ n: "cd456", exp: NOW + 9999, v: 1 })).toString("base64url");
    expect(verifyPersonalPrintToken(`${evil}.${sig}`, secret, NOW)).toEqual({
      ok: false,
      reason: "bad-signature",
    });
    expect(verifyPersonalPrintToken(`${payload}.bad`, secret, NOW).ok).toBe(false);
  });

  it("derives from LABEL_LINK_SECRET when PERSONAL_PRINT_LINK_SECRET is unset", () => {
    expect(personalPrintLinkSecret({ LABEL_LINK_SECRET: BASE_SECRET })).toBe(derivedSecret());
    expect(personalPrintLinkSecret({ PERSONAL_PRINT_LINK_SECRET: "override-secret-value" })).toBe(
      "override-secret-value",
    );
  });

  it("builds /my-prints?t= URL", () => {
    expect(buildPersonalPrintsUrl("https://site.example/", "tok.en")).toBe(
      "https://site.example/my-prints?t=tok.en",
    );
  });

  it("honours PERSONAL_PRINT_LINK_TTL_DAYS", () => {
    expect(personalPrintLinkTtlSeconds({ PERSONAL_PRINT_LINK_TTL_DAYS: "3" })).toBe(3 * 86400);
  });
});