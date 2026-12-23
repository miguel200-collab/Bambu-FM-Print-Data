import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/font/google", () => ({
  Inter: () => ({ variable: "--font-sans" }),
  JetBrains_Mono: () => ({ variable: "--font-mono" }),
}));

import RootLayout from "@/app/layout";
import { MyPrintsRequestPageView } from "@/components/MyPrintsRequestPageView";
import { DEFAULT_SITE_LEGAL } from "@/lib/siteLegal";

describe("RootLayout", () => {
  it("renders the site footer from the root layout", () => {
    const html = renderToStaticMarkup(
      createElement(RootLayout, null, createElement("main", null, "content")),
    );
    expect(html).toContain('class="footer"');
    expect(html).toContain('href="/privacy"');
    expect(html).toContain("site-footer-wrap");
  });

  it("renders only one footer when wrapping a my-prints page (no duplicate)", () => {
    const page = createElement(MyPrintsRequestPageView, {
      config: DEFAULT_SITE_LEGAL,
      enabled: true,
    });
    const html = renderToStaticMarkup(createElement(RootLayout, null, page));
    const footerCount = (html.match(/class="footer"/g) ?? []).length;
    expect(footerCount).toBe(1);
  });
});