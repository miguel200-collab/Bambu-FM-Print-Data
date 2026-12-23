import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { LegalPrivacyContent } from "@/components/LegalPrivacyContent";
import { LegalTermsContent } from "@/components/LegalTermsContent";
import { SiteFooter } from "@/components/SiteFooter";
import { getSiteLegalConfig, type SiteLegalConfig } from "./siteLegal";

const EXAMPLE_LAB_CONFIG: SiteLegalConfig = {
  organizationName: "Example University",
  labShortName: "Fab Lab",
  labDisplayName: "Example University Fab Lab",
  audienceDescription: "Example University students",
  footerPrimary: "Example University Fab Lab",
  footerSecondary: "Bambu Farm Dashboard",
  contactEmail: "fablab@example.edu",
  institutionPrivacyUrl: "",
  accessibilityUrl: "",
  showUploadResearchNotice: true,
  legalLastUpdated: "January 1, 2026",
  studentIdLabel: "campus ID",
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
});

describe("legal templates with a non-Cornell config", () => {
  function renderAll(config: SiteLegalConfig) {
    return [
      renderToStaticMarkup(createElement(LegalPrivacyContent, { config })),
      renderToStaticMarkup(createElement(LegalTermsContent, { config })),
      renderToStaticMarkup(createElement(SiteFooter, { config })),
    ].join("\n");
  }

  it("does not leak Cornell from privacy, terms, or footer markup", () => {
    const html = renderAll(EXAMPLE_LAB_CONFIG);
    expect(html.toLowerCase()).not.toContain("cornell");
    expect(html).toContain("Example University Fab Lab");
    expect(html).toContain("fablab@example.edu");
    expect(html).toContain("campus ID");
  });

  it("omits institution and accessibility links when URLs are empty", () => {
    const privacy = renderToStaticMarkup(createElement(LegalPrivacyContent, { config: EXAMPLE_LAB_CONFIG }));
    const footer = renderToStaticMarkup(createElement(SiteFooter, { config: EXAMPLE_LAB_CONFIG }));
    expect(footer).not.toContain("Accessibility");
    expect(privacy).not.toContain("privacy statement");
    expect(privacy).not.toContain("Example University privacy");
  });
});