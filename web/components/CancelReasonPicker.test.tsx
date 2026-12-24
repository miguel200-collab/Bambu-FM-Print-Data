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
        groupId: "cancel-reason-job-a",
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
    expect(html).toContain('role="radiogroup"');
    expect(html).toContain('aria-labelledby="cancel-reason-job-a-heading"');
    expect(html).toContain('id="cancel-reason-job-a-heading"');
  });

  it("shows the free-text field only for other, and requires it before save", () => {
    const html = renderToStaticMarkup(
      createElement(CancelReasonPicker, {
        groupId: "cancel-reason-job-a",
        selected: "other",
        note: "",
        disabled: false,
        onPick: () => undefined,
        onNoteChange: () => undefined,
        onSaveOther: () => undefined,
      }),
    );
    expect(html).toContain('id="cancel-reason-job-a-note"');
    expect(html).toMatch(/required/i);
  });

  it("gives each row its own note field id", () => {
    const html = renderToStaticMarkup(
      createElement(CancelReasonPicker, {
        groupId: "cancel-reason-job-b",
        selected: "other",
        note: "",
        disabled: false,
        onPick: () => undefined,
        onNoteChange: () => undefined,
        onSaveOther: () => undefined,
      }),
    );
    expect(html).toContain('id="cancel-reason-job-b-note"');
    expect(html).not.toContain('id="cancel-reason-job-a-note"');
  });

  it("submits a one-tap reason and saves other only with text", () => {
    const onPick = vi.fn();
    const onSaveOther = vi.fn();
    const { rerender } = render(
      createElement(CancelReasonPicker, {
        groupId: "cancel-reason-job-a",
        selected: null,
        note: "",
        disabled: false,
        onPick,
        onNoteChange: () => undefined,
        onSaveOther,
      }),
    );

    fireEvent.click(screen.getByRole("radio", { name: "warping" }));
    expect(onPick).toHaveBeenCalledWith("warping");
    expect(onSaveOther).not.toHaveBeenCalled();

    rerender(
      createElement(CancelReasonPicker, {
        groupId: "cancel-reason-job-a",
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
        groupId: "cancel-reason-job-a",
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

  it("keeps one tab stop and moves with arrow keys", () => {
    const onPick = vi.fn();
    render(
      createElement(CancelReasonPicker, {
        groupId: "cancel-reason-job-a",
        selected: "warping",
        note: "",
        disabled: false,
        onPick,
        onNoteChange: () => undefined,
        onSaveOther: () => undefined,
      }),
    );
    const radios = screen.getAllByRole("radio");
    expect(radios.filter((radio) => radio.getAttribute("tabindex") === "0")).toHaveLength(1);
    expect(screen.getByRole("radio", { name: "warping" }).getAttribute("tabindex")).toBe("0");

    fireEvent.keyDown(screen.getByRole("radio", { name: "warping" }), { key: "ArrowRight" });
    expect(onPick).toHaveBeenCalledWith("adhesion");
    fireEvent.keyDown(screen.getByRole("radio", { name: "warping" }), { key: "ArrowLeft" });
    expect(onPick).toHaveBeenCalledWith("spaghetti_detached");
  });

  it("marks the saved reason when the job is labeled again", () => {
    const html = renderToStaticMarkup(
      createElement(CancelReasonPicker, {
        groupId: "cancel-reason-job-a",
        selected: "adhesion",
        note: "",
        disabled: false,
        onPick: () => undefined,
        onNoteChange: () => undefined,
        onSaveOther: () => undefined,
      }),
    );
    expect(html).toMatch(/aria-checked="true"[^>]*>adhesion</);
  });
});
