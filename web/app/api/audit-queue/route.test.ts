import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET } from "./route";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("STATION_API_URL", "https://station.example");
  vi.stubEnv("STATION_WEBHOOK_SECRET", "shh");
  vi.stubEnv("AUDIT_LABEL_SECRET", "audit-secret");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const get = (key?: string) =>
  GET(
    new Request("http://site/api/audit-queue", {
      headers: key ? { "x-audit-key": key } : {},
    }),
  );

describe("GET /api/audit-queue", () => {
  it("returns 503 when the audit secret is empty", async () => {
    vi.stubEnv("AUDIT_LABEL_SECRET", "");
    const res = await get("audit-secret");
    expect(res.status).toBe(503);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects a missing or wrong audit key and never uses a NetID", async () => {
    expect((await get()).status).toBe(401);
    expect((await get("ab123")).status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("strips hidden fields even if the station sent them", async () => {
    fetchMock.mockResolvedValue(
      Response.json({
        window_days: 14,
        jobs: [
          {
            job_id: "123e4567-e89b-42d3-a456-426614174000",
            filename: "benchy",
            printer_name: "The Allee",
            start_time: "2026-10-01T10:00:00+00:00",
            end_time: "2026-10-01T11:00:00+00:00",
            photos: [],
            user_label: 1,
            cancel_reason: "warping",
            final_state: "CANCELED",
            progress_pct_at_end: 42,
          },
        ],
      }),
    );
    const res = await get("audit-secret");
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.jobs).toEqual([
      {
        job_id: "123e4567-e89b-42d3-a456-426614174000",
        filename: "benchy",
        printer_name: "The Allee",
        start_time: "2026-10-01T10:00:00+00:00",
        photos: [],
      },
    ]);
    expect(JSON.stringify(body)).not.toContain("warping");
    expect(JSON.stringify(body)).not.toContain("CANCELED");
    expect(JSON.stringify(body)).not.toContain("end_time");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://station.example/api/audit-queue");
    expect(init.headers["x-station-key"]).toBe("shh");
  });
});
