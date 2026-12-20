import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

describe("fetchPrinters", () => {
  beforeEach(() => {
    process.env.STATION_API_URL = "http://station.test";
    process.env.NEXT_PUBLIC_STATION_API_URL = "http://station.test";
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.resetModules();
    delete process.env.STATION_API_URL;
    delete process.env.NEXT_PUBLIC_STATION_API_URL;
  });

  it("aborts a hung station fetch within the 4 s timeout", async () => {
    const fetchMock = vi.fn(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("The operation was aborted.", "AbortError"));
          });
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const { fetchPrinters, STATION_FETCH_TIMEOUT_MS } = await import("@/lib/station");
    const pending = fetchPrinters();
    await expect(pending).rejects.toThrow();
    await expect(
      Promise.race([
        pending,
        new Promise((_, reject) =>
          setTimeout(
            () => reject(new Error(`fetchPrinters did not abort within ${STATION_FETCH_TIMEOUT_MS}ms`)),
            STATION_FETCH_TIMEOUT_MS + 500,
          ),
        ),
      ]),
    ).rejects.toThrow();

    expect(fetchMock).toHaveBeenCalledWith(
      "http://station.test/api/printers",
      expect.objectContaining({
        cache: "no-store",
        signal: expect.any(AbortSignal),
      }),
    );
  });
});