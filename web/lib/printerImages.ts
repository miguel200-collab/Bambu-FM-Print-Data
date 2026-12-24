// printerImages.ts — static printer photos.
//
// The on-printer cameras (port 1984 JPEG snapshots) have been unreliable, so the
// dashboard shows a static model photo instead of a live feed. The image is
// chosen from the printer's model; printers of the same model share artwork.
//
// Model detection is deliberately done from the human-readable name (e.g.
// "Printer 1 — Bambu X1C") or an explicit `model` field if the station starts
// sending one. Printer serials are NOT used here: they are fleet-specific and
// must not be committed to the repo.

export type PrinterModel = "x1c" | "p1s" | "a1" | "h2s" | "x2d" | "generic";

export const IMAGE_BY_MODEL: Record<PrinterModel, string> = {
  x1c: "/printers/x1c.png",
  p1s: "/printers/p1s.webp",
  a1: "/printers/a1.png",
  h2s: "/printers/h2s.webp",
  x2d: "/printers/x2d.webp",
  generic: "/printers/generic.png",
};

export const ALT_BY_MODEL: Record<PrinterModel, string> = {
  x1c: "Bambu Lab X1 Carbon 3D printer",
  p1s: "Bambu Lab P1S 3D printer",
  a1: "Bambu Lab A1 3D printer",
  h2s: "Bambu Lab H2S 3D printer",
  x2d: "Bambu Lab X2D 3D printer",
  generic: "Bambu Lab 3D printer",
};

// Order matters: most specific patterns first.
const MODEL_PATTERNS: Array<{ pattern: RegExp; model: PrinterModel }> = [
  { pattern: /\bx2\s*d\b|\bx2d\b/i, model: "x2d" },
  { pattern: /\bh2\s*s\b|\bh2s\b/i, model: "h2s" },
  { pattern: /\bx1\s*(?:c|e|carbon)\b|\bx1\b/i, model: "x1c" },
  { pattern: /\bp1\s*(?:s|p)\b|\bp1\b/i, model: "p1s" },
  { pattern: /\ba1\s*mini\b|\ba1\b/i, model: "a1" },
];

/** Normalise a printer name/model string to a known photo key. */
export function printerModel(label: string | null | undefined): PrinterModel {
  if (!label) return "generic";
  for (const { pattern, model } of MODEL_PATTERNS) {
    if (pattern.test(label)) return model;
  }
  return "generic";
}

/** Public path of the photo to show for a printer name/model. */
export function printerImage(label: string | null | undefined): string {
  return IMAGE_BY_MODEL[printerModel(label)];
}

/** Accessible alt text for the model photo. */
export function printerImageAlt(label: string | null | undefined): string {
  return ALT_BY_MODEL[printerModel(label)];
}
