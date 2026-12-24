import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST } from "./route";

const fetchMock = vi.fn();
const JOB = "123e4567-e89b-42d3-a456-426614174000";

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("STATION_API_URL", "https://station.example");
  vi.stubEnv("STATION_WEBHOOK_SECRET", "shh");
  vi.stubEnv("AUDIT_LABEL_SECRET", "audit-secret");
  vi.stubEnv("AUDIT_LABELER_ID", "audit-1");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const post = (body: unknown, key = "audit-secret") =>
  POST(
    new Request("http://site/api/audit-label", {
      method: "POST",
      headers: { "content-type": "application/json", "x-audit-key": key },
      body: JSON.stringify(body),
    }),
  );

describe("POST /api/audit-label", () => {
  it("returns 503 when the audit secret is empty", async () => {
    vi.stubEnv("AUDIT_LABEL_SECRET", "");
    const res = await post({ job_id: JOB, outcome: "succeeded" });
    expect(res.status).toBe(503);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards the configured labeler id and never a NetID from the browser", async () => {
    fetchMock.mockResolvedValue(Response.json({ ok: true, job_id: JOB, audit_label: 0 }));
    const res = await post({
      job_id: JOB,
      outcome: "failed",
      cancel_reason: "warping",
      netid: "ab123",
      labeler_id: "ab123",
    });
    expect(res.status).toBe(200);
    const payload = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(payload).toEqual({
      job_id: JOB,
      outcome: "failed",
      labeler_id: "audit-1",
      cancel_reason: "warping",
      cancel_reason_text: undefined,
    });
    expect(payload.netid).toBeUndefined();
  });
});
