import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { SiteTopbar } from "@/components/SiteTopbar";
import { DEFAULT_SITE_LEGAL } from "@/lib/siteLegal";

describe("SiteTopbar", () => {
  it("includes the My prints nav link by default", () => {
    const html = renderToStaticMarkup(
      createElement(SiteTopbar, { config: DEFAULT_SITE_LEGAL }),
    );
    expect(html).toContain('href="/my-prints/request"');
    expect(html).toContain("My prints");
  });
});