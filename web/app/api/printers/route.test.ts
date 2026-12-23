import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FORBIDDEN_PUBLIC_PRINTER_KEYS, publicPrintersLeak } from "@/lib/publicPrinters";

const fetchMock = vi.fn();
let GET: typeof import("./route").GET;

beforeEach(async () => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("STATION_API_URL", "https://station.example");
  vi.resetModules();
  GET = (await import("./route")).GET;
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("GET /api/printers", () => {
  it("returns a redacted list and never forwards secrets to the browser", async () => {
    fetchMock.mockResolvedValue(
      Response.json([
        {
          name: "The Allee",
          serial: "SECRET_SERIAL",
          ip: "192.168.0.10",
          connected: true,
          state: "IDLE",
          subtask_name: "ab1234_widget",
          access_code: "12345678",
          camera_url: "http://192.168.0.10/snap",
          mc_percent: 33,
          mc_remaining_minutes: 20,
        },
      ]),
    );
    const res = await GET();
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(publicPrintersLeak(body)).toBe(false);
    expect(body[0].mc_percent).toBe(33);
    expect(body[0].mc_remaining_minutes).toBe(20);
    for (const key of FORBIDDEN_PUBLIC_PRINTER_KEYS) {
      expect(body[0]).not.toHaveProperty(key);
    }
    expect(body[0].subtask_name).toBe("widget");
    expect(JSON.stringify(body)).not.toMatch(/ab1234_/);
  });

  it("returns [] when the station fetch hangs past the 4 s timeout", async () => {
    fetchMock.mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("The operation was aborted.", "AbortError"));
          });
        }),
    );

    const res = await GET();
    expect(res.status).toBe(200);
    await expect(res.json()).resolves.toEqual([]);
  });
});