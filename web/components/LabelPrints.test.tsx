/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LabelPrints } from "./LabelPrints";

const JOB = "123e4567-e89b-42d3-a456-426614174000";
const TOKEN = "test-label-token-value-32chars-minimum-ok";

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem(
    "makerlabLabelTokens",
    JSON.stringify({
      ab123bracket: TOKEN,
      "ab123_bracket": TOKEN,
      "ab123_bracket.gcode.3mf": TOKEN,
    }),
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith("/api/my-prints")) {
        return Response.json({
          netid: "ab123",
          window_days: 14,
          prints: [
            {
              job_id: JOB,
              filename: "ab123_bracket.gcode.3mf",
              subtask_name: "ab123_bracket",
              printer_name: "The Allee",
              start_time: "2026-12-20T10:00:00+00:00",
              end_time: "2026-12-20T11:00:00+00:00",
              user_label: null,
              label_source: null,
              cancel_reason: null,
              cancel_reason_text: null,
              match_confidence: "exact",
            },
          ],
        });
      }
      if (url === "/api/label" && init?.method === "POST") {
        return Response.json({ ok: true, label: 1 });
      }
      return Response.json({ error: "unexpected" }, { status: 500 });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("LabelPrints cancel reason submit", () => {
  it("posts the machine code spaghetti_detached after the student taps that reason", async () => {
    render(<LabelPrints />);
    fireEvent.change(screen.getByLabelText("NetID"), { target: { value: "ab123" } });
    fireEvent.click(screen.getByRole("button", { name: /show my prints/i }));
    await screen.findByText("ab123_bracket.gcode.3mf");

    fireEvent.click(screen.getByRole("button", { name: /print failed/i }));
    fireEvent.click(screen.getByRole("radio", { name: "spaghetti/detached" }));

    await waitFor(() => {
      const calls = vi.mocked(fetch).mock.calls.filter(([url, init]) => {
        return String(url) === "/api/label" && init?.method === "POST";
      });
      expect(calls.length).toBe(1);
      expect(JSON.parse(String(calls[0][1]?.body))).toMatchObject({
        job_id: JOB,
        outcome: "failed",
        cancel_reason: "spaghetti_detached",
      });
    });
  });

  it("does not save when an arrow key moves the cancel-reason focus", async () => {
    render(<LabelPrints />);
    fireEvent.change(screen.getByLabelText("NetID"), { target: { value: "ab123" } });
    fireEvent.click(screen.getByRole("button", { name: /show my prints/i }));
    await screen.findByText("ab123_bracket.gcode.3mf");

    fireEvent.click(screen.getByRole("button", { name: /print failed/i }));
    const first = screen.getByRole("radio", { name: "spaghetti/detached" });
    fireEvent.keyDown(first, { key: "ArrowRight" });

    const calls = vi.mocked(fetch).mock.calls.filter(([url, init]) => {
      return String(url) === "/api/label" && init?.method === "POST";
    });
    expect(calls.length).toBe(0);
  });

  it("saves the focused cancel reason on Space or Enter", async () => {
    render(<LabelPrints />);
    fireEvent.change(screen.getByLabelText("NetID"), { target: { value: "ab123" } });
    fireEvent.click(screen.getByRole("button", { name: /show my prints/i }));
    await screen.findByText("ab123_bracket.gcode.3mf");

    fireEvent.click(screen.getByRole("button", { name: /print failed/i }));
    fireEvent.keyDown(screen.getByRole("radio", { name: "spaghetti/detached" }), {
      key: "ArrowRight",
    });
    expect(
      vi.mocked(fetch).mock.calls.filter(([url, init]) => {
        return String(url) === "/api/label" && init?.method === "POST";
      }).length,
    ).toBe(0);
    fireEvent.keyDown(screen.getByRole("radio", { name: "warping" }), { key: "Enter" });

    await waitFor(() => {
      const calls = vi.mocked(fetch).mock.calls.filter(([url, init]) => {
        return String(url) === "/api/label" && init?.method === "POST";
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
