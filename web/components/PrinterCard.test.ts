import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PrinterCard } from "./PrinterCard";

const SERIAL = "01S00C123456789";

describe("PrinterCard", () => {
  it("does not render the printer serial", () => {
    const html = renderToStaticMarkup(
      createElement(PrinterCard, {
        imageSrc: "/printers/x1c.svg",
        printer: {
          name: "The Allee",
          serial: SERIAL,
          connected: true,
          state: "IDLE",
          subtask_name: "bracket.gcode.3mf",
          nozzle_temper: 218,
          bed_temper: 60,
          filament_type: "PLA",
        },
      }),
    );

    expect(html).toContain("The Allee");
    expect(html).not.toContain(SERIAL);
    expect(html).not.toContain("print-progress");
  });

  it("renders progress for an active print", () => {
    const html = renderToStaticMarkup(
      createElement(PrinterCard, {
        imageSrc: "/printers/x1c.svg",
        printer: {
          name: "The Allee",
          serial: SERIAL,
          connected: true,
          state: "RUNNING",
          subtask_name: "bracket.gcode.3mf",
          nozzle_temper: 218,
          bed_temper: 60,
          filament_type: "PLA",
          mc_percent: 42,
          mc_remaining_minutes: 73,
        },
      }),
    );

    expect(html).toContain("print-progress");
    expect(html).toContain("42%");
    expect(html).toContain("1h 13m left");
  });
});
