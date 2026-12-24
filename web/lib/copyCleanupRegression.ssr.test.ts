import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import MyPrintsPage from "@/app/my-prints/page";
import { HomePageContent } from "@/components/HomePageContent";
import { MyPrintsPageView } from "@/components/MyPrintsPageView";
import { UploadForm } from "@/components/UploadForm";
import { PrinterStatusProvider } from "@/components/PrinterStatusProvider";
import { DEFAULT_SITE_LEGAL } from "@/lib/siteLegal";

const STATION_START_SNIPPET = "start it from the station laptop in Bambu Farm Manager";
const MY_PRINTS_HERO = "Your prints from the last 14 days.";

const STAFF_START_RE = /staff will|we'll start|we will print/i;
const BACKEND_DETAIL_RE = /mqtt|blob|inbox|dedicated laptop/i;

vi.mock("@/lib/personalPrintLinks", () => ({
  personalPrintLinksEnabled: () => true,
  personalPrintLinkSecret: () => "",
  verifyPersonalPrintToken: () => ({ ok: false, reason: "malformed" as const }),
}));

function stripHtml(html: string): string {
  return html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

function renderHomeStudentCopy(): string {
  const html = renderToStaticMarkup(
    createElement(PrinterStatusProvider, null, createElement(HomePageContent, { legal: DEFAULT_SITE_LEGAL })),
  );
  return stripHtml(html);
}

function renderUploadShell(): string {
  return stripHtml(
    renderToStaticMarkup(
      createElement(
        PrinterStatusProvider,
        null,
        createElement(UploadForm, {
          uploadLegal: {
            showUploadResearchNotice: false,
            labShortName: DEFAULT_SITE_LEGAL.labShortName,
            studentIdLabel: DEFAULT_SITE_LEGAL.studentIdLabel,
            studentIdFieldHint: DEFAULT_SITE_LEGAL.studentIdFieldHint,
          },
        }),
      ),
    ),
  );
}

function renderMyPrintsHeroSurfaces(): string[] {
  const page = stripHtml(renderToStaticMarkup(createElement(MyPrintsPage, { searchParams: {} })));
  const view = stripHtml(
    renderToStaticMarkup(createElement(MyPrintsPageView, { config: DEFAULT_SITE_LEGAL, problem: null })),
  );
  return [page, view];
}

describe("copy cleanup regression — student self-start at station laptop", () => {
  it("HomePageContent submit paragraph tells students to start from station laptop in Bambu Farm Manager", () => {
    const text = renderHomeStudentCopy();
    expect(text).toContain("Upload your sliced");
    expect(text).toContain(STATION_START_SNIPPET);
  });
});

describe("copy cleanup regression — forbidden staff-start wording", () => {
  it("student-facing markup excludes staff-start phrases", () => {
    const surfaces = [renderHomeStudentCopy(), renderUploadShell(), ...renderMyPrintsHeroSurfaces()];
    for (const text of surfaces) {
      expect(text).not.toMatch(STAFF_START_RE);
    }
  });
});

describe("copy cleanup regression — forbidden backend detail in student UI", () => {
  it("student-facing shell excludes MQTT, Blob, inbox, and dedicated laptop", () => {
    const surfaces = [renderHomeStudentCopy(), renderUploadShell(), ...renderMyPrintsHeroSurfaces()];
    for (const text of surfaces) {
      expect(text).not.toMatch(BACKEND_DETAIL_RE);
    }
  });
});

describe("copy cleanup regression — My prints hero", () => {
  it("MyPrintsPage renders the 14-day hero copy", () => {
    const html = renderToStaticMarkup(createElement(MyPrintsPage, { searchParams: {} }));
    expect(stripHtml(html)).toContain(MY_PRINTS_HERO);
  });

  it("MyPrintsPageView renders the same 14-day hero copy", () => {
    const html = renderToStaticMarkup(
      createElement(MyPrintsPageView, { config: DEFAULT_SITE_LEGAL, problem: null }),
    );
    expect(stripHtml(html)).toContain(MY_PRINTS_HERO);
  });
});

describe("copy cleanup regression — siteLegal defaults", () => {
  it("DEFAULT_SITE_LEGAL aboutBlurb matches shipped student About copy", () => {
    expect(DEFAULT_SITE_LEGAL.aboutBlurb).toBe(
      "Live status for the Cornell Tech MakerLAB Bambu printers.",
    );
    const home = renderHomeStudentCopy();
    expect(home).toContain(DEFAULT_SITE_LEGAL.aboutBlurb);
  });

  it("DEFAULT_SITE_LEGAL studentIdFieldHint is the shortened NetID line", () => {
    expect(DEFAULT_SITE_LEGAL.studentIdFieldHint).toBe("Your Cornell NetID.");
    expect(renderUploadShell()).toContain("Your Cornell NetID.");
  });
});