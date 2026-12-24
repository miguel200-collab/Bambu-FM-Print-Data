import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PrinterStatusProvider } from "./PrinterStatusProvider";
import { UploadForm } from "./UploadForm";

const UPLOAD_LEGAL = {
  showUploadResearchNotice: true,
  labShortName: "Fab Lab",
  studentIdLabel: "campus ID",
  studentIdFieldHint: "Your campus ID.",
};

describe("UploadForm upload notice", () => {
  it("shows the research notice without a consent checkbox and keeps student ID field", () => {
    const html = renderToStaticMarkup(
      createElement(
        PrinterStatusProvider,
        null,
        createElement(UploadForm, { uploadLegal: UPLOAD_LEGAL }),
      ),
    );

    expect(html).toContain("upload-notice");
    expect(html).toContain("Fab Lab research");
    expect(html).toContain('href="/privacy"');
    expect(html).toContain('id="name"');
    expect(html).toContain("campus ID");
    expect(html).toContain("Your campus ID.");
    expect(html).not.toContain('type="checkbox"');
  });

  it("hides the notice when showUploadResearchNotice is false", () => {
    const html = renderToStaticMarkup(
      createElement(
        PrinterStatusProvider,
        null,
        createElement(UploadForm, {
          uploadLegal: { ...UPLOAD_LEGAL, showUploadResearchNotice: false },
        }),
      ),
    );
    expect(html).not.toContain("upload-notice");
  });

  it("does not render a target printer select or label", () => {
    const html = renderToStaticMarkup(
      createElement(
        PrinterStatusProvider,
        null,
        createElement(UploadForm, { uploadLegal: UPLOAD_LEGAL }),
      ),
    );
    expect(html).not.toContain("Target printer");
    expect(html).not.toContain('id="target"');
    expect(html).not.toContain("Any free printer");
  });
});