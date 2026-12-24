import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildRequestLinkNeutralMessage, DEFAULT_SITE_LEGAL } from "@/lib/siteLegal";
import { POST } from "./route";

const fetchMock = vi.fn();
const SECRET = "0123456789abcdef-base-secret";

const EXAMPLE_ENV = {
  SITE_ORGANIZATION_NAME: "Example University",
  SITE_LAB_SHORT_NAME: "Fab Lab",
  SITE_STUDENT_ID_LABEL: "campus ID",
  SITE_PRINT_FINISHED_EMAIL_DOMAIN: "example.edu",
  SITE_LAB_DISPLAY_NAME: "Example University Fab Lab",
  SITE_TOPBAR_BRAND_PRIMARY: "FAB",
  SITE_TOPBAR_BRAND_SUFFIX: "EXAMPLE U",
};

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
  it("returns neutral message from siteLegal for the default Cornell deployment", async () => {
    const res = await post("ab123");
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.message).toBe(buildRequestLinkNeutralMessage(DEFAULT_SITE_LEGAL));
    expect(body.message).toContain("cornell.edu");
    expect(body.message).toContain("Check spam too");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("Example University SITE_* config: API JSON has no Cornell or cornell.edu", async () => {
    for (const [key, value] of Object.entries(EXAMPLE_ENV)) {
      vi.stubEnv(key, value);
    }
    const res = await post("ab1234");
    const body = await res.json();
    const blob = JSON.stringify(body).toLowerCase();
    expect(blob).not.toContain("cornell");
    expect(body.message).toContain("example.edu");
  });

  it("400 error uses configured student ID label", async () => {
    vi.stubEnv("SITE_STUDENT_ID_LABEL", "campus ID");
    const res = await post("not-a-netid");
    expect(res.status).toBe(400);
    const body = await res.json();
    expect(body.error).toBe("Enter a valid campus ID.");
    expect(JSON.stringify(body).toLowerCase()).not.toContain("cornell");
  });

  it("sends email to the configured student email domain", async () => {
    vi.stubEnv("RESEND_API_KEY", "re_test");
    vi.stubEnv("EMAIL_FROM", "MakerLAB <test@example.com>");
    vi.stubEnv("SITE_PRINT_FINISHED_EMAIL_DOMAIN", "example.edu");
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    await post("ab1234");
    expect(fetchMock).toHaveBeenCalledOnce();
    const [, init] = fetchMock.mock.calls[0];
    const sent = JSON.parse(String(init?.body));
    expect(sent.to).toEqual(["ab1234@example.edu"]);
    expect(sent.html).not.toContain(SECRET);
  });

  it("501 when feature flag off", async () => {
    vi.stubEnv("PERSONAL_PRINT_LINKS_ENABLED", "false");
    expect((await post("ab123")).status).toBe(501);
  });
});