import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { UploadForm } from "./UploadForm";

describe("UploadForm upload notice", () => {
  it("shows the research notice without a consent checkbox and keeps NetID", () => {
    const html = renderToStaticMarkup(
      createElement(UploadForm, {
        printers: [],
        uploadLegal: { showUploadResearchNotice: true, labShortName: "Fab Lab" },
      }),
    );

    expect(html).toContain("upload-notice");
    expect(html).toContain("Fab Lab research");
    expect(html).toContain('href="/privacy"');
    expect(html).toContain('id="name"');
    expect(html).toContain("NetID");
    expect(html).not.toContain('type="checkbox"');
  });

  it("hides the notice when showUploadResearchNotice is false", () => {
    const html = renderToStaticMarkup(
      createElement(UploadForm, {
        printers: [],
        uploadLegal: { showUploadResearchNotice: false, labShortName: "Fab Lab" },
      }),
    );
    expect(html).not.toContain("upload-notice");
  });
});