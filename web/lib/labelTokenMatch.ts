/** Mirror station/matching.normalize_name for client-side token lookup keys. */
export function normalizeNameForMatch(name: string): string {
  let stem = name.trim();
  for (const ext of [".gcode.3mf", ".3mf.gcode", ".3mf", ".gcode"]) {
    if (stem.toLowerCase().endsWith(ext)) {
      stem = stem.slice(0, -ext.length);
      break;
    }
  }
  return stem.toLowerCase().replace(/[^a-z0-9]/g, "");
}