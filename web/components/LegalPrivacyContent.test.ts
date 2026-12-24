import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { LegalPrivacyContent } from "@/components/LegalPrivacyContent";
import { DEFAULT_PERSONAL_LINK_TTL_DAYS } from "@/lib/personalPrintLinks";
import { DEFAULT_SITE_LEGAL, type SiteLegalConfig } from "@/lib/siteLegal";

const EXAMPLE: SiteLegalConfig = {
  ...DEFAULT_SITE_LEGAL,
  organizationName: "Example University",
  labShortName: "Fab Lab",
  labDisplayName: "Example University Fab Lab",
  contactEmail: "",
  institutionPrivacyUrl: "",
  accessibilityUrl: "",
  studentIdLabel: "campus ID",
  printFinishedEmailDomain: "example.edu",
  topbarBrandPrimary: "FAB",
  topbarBrandSuffix: "EXAMPLE U",
};

describe("LegalPrivacyContent", () => {
  it("documents personal print history links as an if-enabled feature", () => {
    const html = renderToStaticMarkup(createElement(LegalPrivacyContent, { config: EXAMPLE }));
    expect(html).toContain("Personal print history links (if enabled)");
    expect(html).toContain("off unless the lab enables it");
    expect(html).toContain("example.edu");
    expect(html).toContain("download your archived");
    expect(html).not.toContain("directly to the lab station");
    expect(html).toContain("rate-limited");
    expect(html).toContain(`${DEFAULT_PERSONAL_LINK_TTL_DAYS} days`);
    expect(html).toContain("personal print-history links");
  });
});