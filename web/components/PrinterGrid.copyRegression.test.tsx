import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { PrinterGrid } from "./PrinterGrid";

const OFFLINE_MESSAGE = "Printer status is unavailable right now. Try again in a few minutes.";

vi.mock("@/components/PrinterStatusProvider", () => ({
  usePrinterStatus: () => ({ status: "offline" as const, printers: [] }),
  PrinterStatusProvider: ({ children }: { children: React.ReactNode }) => children,
}));

describe("copy cleanup regression — PrinterGrid offline message", () => {
  it("offline state shows the try-again student message", () => {
    const html = renderToStaticMarkup(createElement(PrinterGrid));
    expect(html).toContain(OFFLINE_MESSAGE);
  });
});