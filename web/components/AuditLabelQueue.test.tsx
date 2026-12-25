/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuditLabelQueue } from "./AuditLabelQueue";

const JOB = "123e4567-e89b-42d3-a456-426614174000";

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/audit-queue") {
        return Response.json({
          window_days: 14,
          jobs: [
            {
              job_id: JOB,
              filename: "benchy",
              printer_name: "The Allee",
              start_time: "2026-12-20T10:00:00+00:00",
              photos: [],
            },
          ],
        });
      }
      if (url === "/api/audit-label" && init?.method === "POST") {
        return Response.json({ ok: true });
      }
      return Response.json({ error: "unexpected" }, { status: 500 });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function openAuditPicker() {
  render(createElement(AuditLabelQueue));
  fireEvent.change(screen.getByLabelText("Audit key"), { target: { value: "audit-secret" } });
  fireEvent.click(screen.getByRole("button", { name: /show audit queue/i }));
  await screen.findByText("benchy");
  fireEvent.click(screen.getByRole("button", { name: /print failed/i }));
}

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

  it("does not save when an arrow key moves the cancel-reason focus", async () => {
    await openAuditPicker();
    fireEvent.keyDown(screen.getByRole("radio", { name: "spaghetti/detached" }), {
      key: "ArrowRight",
    });
    const calls = vi.mocked(fetch).mock.calls.filter(([url, init]) => {
      return String(url) === "/api/audit-label" && init?.method === "POST";
    });
    expect(calls.length).toBe(0);
  });

  it("saves the focused cancel reason on Space or Enter", async () => {
    await openAuditPicker();
    fireEvent.keyDown(screen.getByRole("radio", { name: "spaghetti/detached" }), {
      key: "ArrowRight",
    });
    expect(
      vi.mocked(fetch).mock.calls.filter(([url, init]) => {
        return String(url) === "/api/audit-label" && init?.method === "POST";
      }).length,
    ).toBe(0);
    fireEvent.keyDown(screen.getByRole("radio", { name: "warping" }), { key: " " });

    await waitFor(() => {
      const calls = vi.mocked(fetch).mock.calls.filter(([url, init]) => {
        return String(url) === "/api/audit-label" && init?.method === "POST";
      });
      expect(calls.length).toBe(1);
      expect(JSON.parse(String(calls[0][1]?.body))).toMatchObject({
        job_id: JOB,
        outcome: "failed",
        cancel_reason: "warping",
      });
    });
  });
});
