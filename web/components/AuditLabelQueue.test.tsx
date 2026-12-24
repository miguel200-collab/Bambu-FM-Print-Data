/** @vitest-environment jsdom */
import { cleanup, render, screen } from "@testing-library/react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";

import { AuditLabelQueue } from "./AuditLabelQueue";

afterEach(() => {
  cleanup();
});

describe("AuditLabelQueue", () => {
  it("asks for an audit key and never a NetID", () => {
    const html = renderToStaticMarkup(createElement(AuditLabelQueue));
    expect(html).toContain("Audit key");
    expect(html).not.toMatch(/NetID/i);
    expect(html).toContain("second labeler");
  });

  it("renders the key form", () => {
    render(createElement(AuditLabelQueue));
    expect(screen.getByLabelText("Audit key")).toBeTruthy();
    expect(screen.getByRole("button", { name: /show audit queue/i })).toBeTruthy();
  });
});
