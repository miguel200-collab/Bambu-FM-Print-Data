import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PrinterCard } from "./PrinterCard";

const NETID = "ab1234";

describe("PrinterCard", () => {
  it("does not render a student NetID prefix on the current file name", () => {
    const html = renderToStaticMarkup(
      createElement(PrinterCard, {
        imageSrc: "/printers/x1c.svg",
        printer: {
          id: "the_allee",
          name: "The Allee",
          connected: true,
          state: "IDLE",
          subtask_name: "bracket",
          nozzle_temper: 218,
          bed_temper: 60,
          filament_type: "PLA",
        },
      }),
    );

    expect(html).toContain("The Allee");
    expect(html).toContain("bracket");
    expect(html).not.toContain(NETID);
    expect(html).not.toContain(`${NETID}_`);
  });
});
