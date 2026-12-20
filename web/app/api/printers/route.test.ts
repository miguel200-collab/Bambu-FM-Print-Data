import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

describe("GET /api/printers", () => {
  beforeEach(() => {
    process.env.STATION_API_URL = "http://station.test";
    process.env.NEXT_PUBLIC_STATION_API_URL = "http://station.test";
  });

  afterEach(() => {
    vi.resetModules();
    vi.unstubAllGlobals();
    delete process.env.STATION_API_URL;
    delete process.env.NEXT_PUBLIC_STATION_API_URL;
  });

  it("returns [] when the station fetch hangs past the 4 s timeout", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init?: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () => {
              reject(new DOMException("The operation was aborted.", "AbortError"));
            });
          }),
      ),
    );

    const { GET } = await import("@/app/api/printers/route");
    const res = await GET();
    expect(res.status).toBe(200);
    await expect(res.json()).resolves.toEqual([]);
  });
});