/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CancelReasonPicker } from "./CancelReasonPicker";
import { CANCEL_REASONS } from "@/lib/labeling";

afterEach(() => {
  cleanup();
});

describe("CancelReasonPicker", () => {
  it("renders every one-tap reason with the student-facing label", () => {
    const html = renderToStaticMarkup(
      createElement(CancelReasonPicker, {
        selected: null,
        note: "",
        disabled: false,
        onPick: () => undefined,
        onNoteChange: () => undefined,
        onSaveOther: () => undefined,
      }),
    );
    for (const reason of CANCEL_REASONS) {
      expect(html).toContain(reason.label);
    }
    expect(html).toContain("spaghetti/detached");
    expect(html).toContain("clog/under-extrusion");
    expect(html).toContain("wrong settings/file");
    expect(html).toContain("user changed mind");
  });

  it("shows the free-text field only for other, and requires it before save", () => {
    const html = renderToStaticMarkup(
      createElement(CancelReasonPicker, {
        selected: "other",
        note: "",
        disabled: false,
        onPick: () => undefined,
        onNoteChange: () => undefined,
        onSaveOther: () => undefined,
      }),
    );
    expect(html).toContain("cancel-reason-note");
    expect(html).toMatch(/required/i);
  });

  it("submits a one-tap reason and saves other only with text", () => {
    const onPick = vi.fn();
    const onSaveOther = vi.fn();
    const { rerender } = render(
      createElement(CancelReasonPicker, {
        selected: null,
        note: "",
        disabled: false,
        onPick,
        onNoteChange: () => undefined,
        onSaveOther,
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "warping" }));
    expect(onPick).toHaveBeenCalledWith("warping");
    expect(onSaveOther).not.toHaveBeenCalled();

    rerender(
      createElement(CancelReasonPicker, {
        selected: "other",
        note: "",
        disabled: false,
        onPick,
        onNoteChange: () => undefined,
        onSaveOther,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: /save reason/i }));
    expect(onSaveOther).not.toHaveBeenCalled();

    rerender(
      createElement(CancelReasonPicker, {
        selected: "other",
        note: "bed clip",
        disabled: false,
        onPick,
        onNoteChange: () => undefined,
        onSaveOther,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: /save reason/i }));
    expect(onSaveOther).toHaveBeenCalledTimes(1);
  });

  it("marks the saved reason when the job is labeled again", () => {
    const html = renderToStaticMarkup(
      createElement(CancelReasonPicker, {
        selected: "adhesion",
        note: "",
        disabled: false,
        onPick: () => undefined,
        onNoteChange: () => undefined,
        onSaveOther: () => undefined,
      }),
    );
    expect(html).toMatch(/aria-pressed="true"[^>]*>adhesion</);
  });
});
