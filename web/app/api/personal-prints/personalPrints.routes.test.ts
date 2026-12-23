import { createHmac } from "node:crypto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET } from "./route";
import { POST as POST_LABEL } from "./label/route";
import { POST as POST_DL } from "./download/route";
import { PERSONAL_LINK_PURPOSE, signPersonalPrintToken } from "@/lib/personalPrintLinks";

const fetchMock = vi.fn();
const BASE = "0123456789abcdef-base-secret";
const SECRET = createHmac("sha256", BASE).update(PERSONAL_LINK_PURPOSE).digest("base64url");
const JOB_A = "123e4567-e89b-42d3-a456-426614174000";
const JOB_B = "223e4567-e89b-42d3-a456-426614174001";
const NOW = 1_800_000_000;

function tokenFor(netid: string): string {
  return signPersonalPrintToken(netid, SECRET, NOW, 3600);
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("PERSONAL_PRINT_LINKS_ENABLED", "true");
  vi.stubEnv("LABEL_LINK_SECRET", BASE);
  vi.stubEnv("STATION_API_URL", "https://station.example");
  vi.stubEnv("STATION_WEBHOOK_SECRET", "shh");
  vi.spyOn(Date, "now").mockReturnValue(NOW * 1000);
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("personal print API auth", () => {
  it("GET 403/410 on bad or expired personal token", async () => {
    const good = tokenFor("ab123");
    const expired = signPersonalPrintToken("ab123", SECRET, NOW - 7200, 60);
    expect((await GET(new Request(`http://x/api/personal-prints?t=${good}`))).status).not.toBe(403);
    expect((await GET(new Request("http://x/api/personal-prints?t=bad.token"))).status).toBe(403);
    expect((await GET(new Request(`http://x/api/personal-prints?t=${expired}`))).status).toBe(410);
  });

  it("label uses netid from token — station receives personal source for A only", async () => {
    fetchMock.mockResolvedValue(Response.json({ ok: true }));
    const tok = tokenFor("ab123");
    const res = await POST_LABEL(
      new Request("http://x", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ token: tok, job_id: JOB_A, outcome: "succeeded" }),
      }),
    );
    expect(res.status).toBe(200);
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(String(init?.body))).toMatchObject({
      source: "personal",
      netid: "ab123",
      job_id: JOB_A,
    });
  });

  it("download mints station URL, not a Vercel blob", async () => {
    fetchMock.mockResolvedValue(
      Response.json({ token: "dl.tok", filename: "f.gcode.3mf" }, { status: 200 }),
    );
    const res = await POST_DL(
      new Request("http://x", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ token: tokenFor("ab123"), job_id: JOB_A }),
      }),
    );
    const body = await res.json();
    expect(body.download_url).toBe("https://station.example/api/archive-download?d=dl.tok");
    expect(body.download_url).not.toContain("vercel");
  });

  it("rejects personal token A labeling/downloading B via station 403", async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ detail: "that print is not yours" }, { status: 403 }));
    const res = await POST_LABEL(
      new Request("http://x", {
        method: "POST",
        body: JSON.stringify({ token: tokenFor("ab123"), job_id: JOB_B, outcome: "failed" }),
      }),
    );
    expect(res.status).toBe(403);
  });
});