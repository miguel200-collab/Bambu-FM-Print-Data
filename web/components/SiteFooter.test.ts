import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import PrivacyPage from "@/app/privacy/page";
import TermsPage from "@/app/terms/page";
import { SiteFooter } from "./SiteFooter";

describe("SiteFooter", () => {
  it("renders privacy, terms, and Cornell accessibility links", () => {
    const html = renderToStaticMarkup(createElement(SiteFooter));

    expect(html).toContain('href="/privacy"');
    expect(html).toContain('href="/terms"');
    expect(html).toContain('href="https://accessibility.cornell.edu/"');
  });
});

describe("legal pages", () => {
  it("privacy page builds", () => {
    const html = renderToStaticMarkup(createElement(PrivacyPage));
    expect(html).toContain("Privacy");
    expect(html).toContain("Last updated");
  });

  it("terms page builds", () => {
    const html = renderToStaticMarkup(createElement(TermsPage));
    expect(html).toContain("Terms");
    expect(html).toContain("Last updated");
  });
});