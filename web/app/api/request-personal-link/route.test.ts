import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST } from "./route";

const fetchMock = vi.fn();
const SECRET = "0123456789abcdef-base-secret";

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  vi.stubEnv("PERSONAL_PRINT_LINKS_ENABLED", "true");
  vi.stubEnv("LABEL_LINK_SECRET", SECRET);
  vi.stubEnv("PUBLIC_SITE_URL", "https://site.example");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const post = (netid: string) =>
  POST(
    new Request("http://site/api/request-personal-link", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ netid }),
    }),
  );

describe("POST /api/request-personal-link", () => {
  it("returns the same neutral message whether or not email is configured", async () => {
    const res = await post("ab123");
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.message).toMatch(/Cornell email/);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sends email when Resend is configured", async () => {
    vi.stubEnv("RESEND_API_KEY", "re_test");
    vi.stubEnv("EMAIL_FROM", "MakerLAB <test@example.com>");
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    await post("ab1234");
    expect(fetchMock).toHaveBeenCalledOnce();
    const [, init] = fetchMock.mock.calls[0];
    const sent = JSON.parse(String(init?.body));
    expect(sent.to).toEqual(["ab1234@cornell.edu"]);
    expect(sent.html).not.toContain(SECRET);
  });

  it("400s on invalid NetID", async () => {
    expect((await post("not-a-netid")).status).toBe(400);
  });

  it("501 when feature flag off", async () => {
    vi.stubEnv("PERSONAL_PRINT_LINKS_ENABLED", "false");
    expect((await post("ab123")).status).toBe(501);
  });
});