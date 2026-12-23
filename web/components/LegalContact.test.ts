import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PrivacyDeletionContact, PrivacyQuestionsContact } from "@/components/LegalContact";
import type { SiteLegalConfig } from "@/lib/siteLegal";

function baseConfig(overrides: Partial<SiteLegalConfig>): SiteLegalConfig {
  return {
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
    studentIdFieldHint: "hint",
    printFinishedEmailDomain: "example.edu",
    documentTitle: "title",
    documentDescription: "desc",
    notFoundTitle: "nf",
    labelPageTitle: "label",
    labelPageDescription: "label desc",
    homeHeroBlurb: "hero",
    aboutBlurb: "about",
    blobHostingProviderName: "Host",
    backupSyncProviderNames: "Cloud",
    optionalEmailProviderName: "Mail",
    myPrintsPageTitle: "My prints",
    myPrintsPageDescription: "desc",
    myPrintsRequestDescription: "req",
    ...overrides,
  };
}

describe("PrivacyDeletionContact", () => {
  it("renders a mailto link when contact email is set", () => {
    const html = renderToStaticMarkup(
      createElement(PrivacyDeletionContact, {
        config: baseConfig({ contactEmail: "fablab@example.edu" }),
      }),
    );
    expect(html).toContain('href="mailto:fablab@example.edu"');
    expect(html).not.toContain("in person at the lab");
  });

  it("renders in-person deletion instructions when contact email is empty", () => {
    const html = renderToStaticMarkup(
      createElement(PrivacyDeletionContact, {
        config: baseConfig({ contactEmail: "" }),
      }),
    );
    expect(html).toContain("in person at the lab");
    expect(html).not.toContain("mailto:");
  });
});

describe("PrivacyQuestionsContact", () => {
  it("renders a mailto link when SITE_CONTACT_EMAIL is set", () => {
    const html = renderToStaticMarkup(
      createElement(PrivacyQuestionsContact, {
        config: baseConfig({ contactEmail: "fablab@example.edu" }),
      }),
    );
    expect(html).toContain('href="mailto:fablab@example.edu"');
    expect(html).toContain("fablab@example.edu");
    expect(html).not.toContain("in person at the lab");
  });

  it("renders in-person text when contact email is empty", () => {
    const html = renderToStaticMarkup(
      createElement(PrivacyQuestionsContact, {
        config: baseConfig({ contactEmail: "" }),
      }),
    );
    expect(html).toBe(
      "<p>Questions? Ask Fab Lab staff in person at the lab.</p>",
    );
    expect(html).not.toContain("mailto:");
  });
});