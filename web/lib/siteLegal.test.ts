import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import NotFound from "@/app/not-found";
import { HomePageCopy } from "@/components/HomePageCopy";
import { MyPrintsPageView } from "@/components/MyPrintsPageView";
import { MyPrintsRequestPageView } from "@/components/MyPrintsRequestPageView";
import { PrivacyPageView } from "@/components/PrivacyPageView";
import { TermsPageView } from "@/components/TermsPageView";
import { PrinterStatusProvider } from "@/components/PrinterStatusProvider";
import { UploadForm } from "@/components/UploadForm";
import { SiteFooter } from "@/components/SiteFooter";
import {
  DEFAULT_SITE_LEGAL,
  buildRequestLinkNeutralMessage,
  buildRootMetadata,
  getSiteLegalConfig,
  invalidStudentIdMessage,
  type SiteLegalConfig,
} from "./siteLegal";

const EXAMPLE_LAB_CONFIG: SiteLegalConfig = {
  organizationName: "Example University",
  labShortName: "Fab Lab",
  labDisplayName: "Example University Fab Lab",
  audienceDescription: "Example University students",
  topbarBrandPrimary: "FAB",
  topbarBrandSuffix: "EXAMPLE U",
  footerPrimary: "Example University Fab Lab",
  footerSecondary: "Bambu Farm Dashboard",
  contactEmail: "",
  institutionPrivacyUrl: "",
  accessibilityUrl: "",
  showUploadResearchNotice: true,
  legalLastUpdated: "January 1, 2026",
  studentIdLabel: "campus ID",
  studentIdFieldHint: "Your campus ID — used as your inbox folder name.",
  printFinishedEmailDomain: "example.edu",
  documentTitle: "Fab Lab — Example U Bambu Farm",
  documentDescription: "Printer status for Example University Fab Lab.",
  notFoundTitle: "Page not found — Fab Lab — Example U",
  labelPageTitle: "Label my print — Fab Lab — Example U",
  labelPageDescription: "Tell the Fab Lab how your print turned out.",
  homeHeroBlurb: "Live status from the Fab Lab Bambu fleet.",
  aboutBlurb: "Custom monitor for the Example University Fab Lab Bambu fleet.",
  blobHostingProviderName: "ExampleHost",
  backupSyncProviderNames: "Example Cloud sync",
  optionalEmailProviderName: "ExampleMail",
  myPrintsPageTitle: "My prints — Fab Lab",
  myPrintsPageDescription: "Private history",
  myPrintsRequestDescription: "Request link",
};

describe("getSiteLegalConfig", () => {
  it("env vars override file defaults", () => {
    const c = getSiteLegalConfig({
      SITE_LAB_SHORT_NAME: "Custom Lab",
      SITE_SHOW_UPLOAD_RESEARCH_NOTICE: "false",
    });
    expect(c.labShortName).toBe("Custom Lab");
    expect(c.showUploadResearchNotice).toBe(false);
    expect(c.organizationName).toBe("Cornell");
  });

  it("unset URL env vars use Cornell defaults", () => {
    const c = getSiteLegalConfig({
      SITE_LAB_SHORT_NAME: "OnlyThis",
    });
    expect(c.institutionPrivacyUrl).toBe(DEFAULT_SITE_LEGAL.institutionPrivacyUrl);
    expect(c.accessibilityUrl).toBe(DEFAULT_SITE_LEGAL.accessibilityUrl);
  });

  it("contact email comes only from SITE_CONTACT_EMAIL", () => {
    expect(getSiteLegalConfig({}).contactEmail).toBe("");
    expect(getSiteLegalConfig({ SITE_CONTACT_EMAIL: "lab@example.edu" }).contactEmail).toBe(
      "lab@example.edu",
    );
    expect(getSiteLegalConfig({ SITE_CONTACT_EMAIL: "" }).contactEmail).toBe("");
  });

  it("empty URL env vars hide institution and accessibility links", () => {
    const c = getSiteLegalConfig({
      SITE_INSTITUTION_PRIVACY_URL: "",
      SITE_ACCESSIBILITY_URL: "",
    });
    expect(c.institutionPrivacyUrl).toBe("");
    expect(c.accessibilityUrl).toBe("");
  });
});

describe("buildRootMetadata", () => {
  it("uses configured document title and description", () => {
    const m = buildRootMetadata({
      SITE_DOCUMENT_TITLE: "Test title",
      SITE_DOCUMENT_DESCRIPTION: "Test description",
    });
    expect(m.title).toBe("Test title");
    expect(m.description).toBe("Test description");
  });
});

describe("site copy with a non-Cornell config", () => {
  function renderConfiguredSite(config: SiteLegalConfig) {
    return [
      renderToStaticMarkup(createElement(PrivacyPageView, { config })),
      renderToStaticMarkup(createElement(TermsPageView, { config })),
      renderToStaticMarkup(createElement(HomePageCopy, { config })),
      renderToStaticMarkup(
        createElement(
          PrinterStatusProvider,
          null,
          createElement(UploadForm, {
            uploadLegal: {
              showUploadResearchNotice: config.showUploadResearchNotice,
              labShortName: config.labShortName,
              studentIdLabel: config.studentIdLabel,
              studentIdFieldHint: config.studentIdFieldHint,
            },
          }),
        ),
      ),
      renderToStaticMarkup(createElement(SiteFooter, { config })),
      renderToStaticMarkup(createElement(NotFound)),
      renderToStaticMarkup(
        createElement(MyPrintsRequestPageView, { config, enabled: true }),
      ),
      renderToStaticMarkup(
        createElement(MyPrintsPageView, { config, problem: "Use the link from your email." }),
      ),
    ].join("\n");
  }

  it("does not leak Cornell anywhere in configured page markup", () => {
    const html = renderConfiguredSite(EXAMPLE_LAB_CONFIG);
    expect(html.toLowerCase()).not.toContain("cornell");
    expect(html).not.toContain("cornell.edu");
    expect(html).toContain("Example University Fab Lab");
    expect(html).toContain("campus ID");
    expect(html).toContain("ExampleHost");
    expect(html).toContain("ExampleMail");
    const meta = buildRootMetadata({
      SITE_DOCUMENT_TITLE: EXAMPLE_LAB_CONFIG.documentTitle,
      SITE_DOCUMENT_DESCRIPTION: EXAMPLE_LAB_CONFIG.documentDescription,
      SITE_NOT_FOUND_TITLE: EXAMPLE_LAB_CONFIG.notFoundTitle,
    });
    expect(String(meta.title)).not.toMatch(/cornell/i);
    expect(String(meta.title)).toContain("Fab Lab");
    expect(buildRequestLinkNeutralMessage(EXAMPLE_LAB_CONFIG).toLowerCase()).not.toContain(
      "cornell",
    );
    expect(invalidStudentIdMessage(EXAMPLE_LAB_CONFIG).toLowerCase()).not.toContain("cornell");
  });

  it("omits institution and accessibility footer links when URLs are empty", () => {
    const footer = renderToStaticMarkup(
      createElement(SiteFooter, { config: EXAMPLE_LAB_CONFIG }),
    );
    const privacy = renderToStaticMarkup(
      createElement(PrivacyPageView, { config: EXAMPLE_LAB_CONFIG }),
    );
    expect(footer).not.toContain("Accessibility");
    expect(footer).not.toContain("Example University privacy");
    expect(privacy).not.toContain("privacy statement");
  });
});