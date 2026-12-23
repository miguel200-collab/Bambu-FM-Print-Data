import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PrivacyPageView } from "@/components/PrivacyPageView";
import { TermsPageView } from "@/components/TermsPageView";
import { SiteFooter } from "@/components/SiteFooter";
import {
  DEFAULT_SITE_LEGAL,
  getSiteLegalConfig,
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
  contactEmail: "fablab@example.edu",
  institutionPrivacyUrl: "",
  accessibilityUrl: "",
  showUploadResearchNotice: true,
  legalLastUpdated: "January 1, 2026",
  studentIdLabel: "campus ID",
  printFinishedEmailDomain: "example.edu",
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

  it("empty URL env vars hide institution and accessibility links", () => {
    const c = getSiteLegalConfig({
      SITE_INSTITUTION_PRIVACY_URL: "",
      SITE_ACCESSIBILITY_URL: "",
    });
    expect(c.institutionPrivacyUrl).toBe("");
    expect(c.accessibilityUrl).toBe("");
  });
});

describe("legal pages with a non-Cornell config", () => {
  it("does not leak Cornell from full privacy and terms page markup", () => {
    const html = [
      renderToStaticMarkup(createElement(PrivacyPageView, { config: EXAMPLE_LAB_CONFIG })),
      renderToStaticMarkup(createElement(TermsPageView, { config: EXAMPLE_LAB_CONFIG })),
      renderToStaticMarkup(createElement(SiteFooter, { config: EXAMPLE_LAB_CONFIG })),
    ].join("\n");

    expect(html.toLowerCase()).not.toContain("cornell");
    expect(html).toContain("FAB");
    expect(html).toContain("EXAMPLE U");
    expect(html).toContain("Example University Fab Lab");
    expect(html).toContain("fablab@example.edu");
    expect(html).toContain("campus ID");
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