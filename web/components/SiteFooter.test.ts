import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import PrivacyPage from "@/app/privacy/page";
import TermsPage from "@/app/terms/page";
import { DEFAULT_SITE_LEGAL } from "@/lib/siteLegal";
import { SiteFooter } from "./SiteFooter";

describe("SiteFooter", () => {
  it("renders privacy, terms, institution privacy, and accessibility when configured", () => {
    const html = renderToStaticMarkup(
      createElement(SiteFooter, { config: DEFAULT_SITE_LEGAL }),
    );

    expect(html).toContain('href="/privacy"');
    expect(html).toContain('href="/terms"');
    expect(html).toContain(`href="${DEFAULT_SITE_LEGAL.institutionPrivacyUrl}"`);
    expect(html).toContain(`href="${DEFAULT_SITE_LEGAL.accessibilityUrl}"`);
    expect(html).toContain(DEFAULT_SITE_LEGAL.footerPrimary);
  });
});

describe("legal pages (deployment defaults)", () => {
  it("privacy page renders with configured last-updated date", () => {
    const html = renderToStaticMarkup(createElement(PrivacyPage));
    expect(html).toContain(`Last updated ${DEFAULT_SITE_LEGAL.legalLastUpdated}`);
    expect(html).toContain(DEFAULT_SITE_LEGAL.studentIdLabel);
    expect(html).toContain("off by default");
  });

  it("terms page renders with configured last-updated date", () => {
    const html = renderToStaticMarkup(createElement(TermsPage));
    expect(html).toContain(`Last updated ${DEFAULT_SITE_LEGAL.legalLastUpdated}`);
    expect(html).toContain("as-is");
  });
});