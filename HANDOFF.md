# Handoff

Visual redesign of the public MakerLAB Bambu print-farm site (`web/`). Branch from `main` at `d0659cd`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## What changed

The Cornell red / white / grey (and dark) palette is unchanged. CSS variables are the same tokens, with muted text darkened slightly for contrast.

Printer cards now show real model photos instead of the old SVG illustrations. `lib/printerImages.ts` maps X1C, P1S, A1, H2S, and X2D. Unknown names still fall back to the X1C photo. Photos have transparent backgrounds and alt text that names the model.

Layout stays mobile-first. The top nav is visible on small screens. Cards use a tighter type scale, photo wells, and equal height in each row. Loading, offline, and missing-link states use the existing copy. Buttons keep hover, press, and focus styles. Dark theme focus rings use a light outline. Sections and cards slide in slightly on scroll. `prefers-reduced-motion` turns those transitions off.

Student copy is unchanged. Upload still tells students to start the print themselves from the station laptop in Bambu Farm Manager.

Routes `/`, `/label`, `/my-prints`, `/privacy`, and `/terms` are unchanged. Footer legal links and `SITE_*` strings still come from `lib/siteLegal.ts`.

## Stack

Next 14, React 18, and the existing CSS remain. Added:

- Tailwind, used by shadcn/ui primitives and Tremor
- shadcn/ui-style `Button` and `Input` that keep the existing `.btn` / `.field` classes
- Motion (`framer-motion`) for scroll reveals
- Tremor `ProgressBar` on active prints

`PrinterCard` still uses `<img>`. Do not switch it to `next/image` just to clear the lint warning.

## Printer photos

Committed under `web/public/printers/`:

| File | Model | Source |
| --- | --- | --- |
| `x1c.png` | Bambu Lab X1 Carbon | https://cdn1.bambulab.com/common/navbar-x1.png |
| `h2s.webp` | Bambu Lab H2S | https://store.bblcdn.com/s7/default/0de3d0b45e7d43adbd9c39e8a7f098b1/H2S-compressed.jpg (product page https://us.store.bambulab.com/products/h2s) |
| `x2d.webp` | Bambu Lab X2D | https://store.bblcdn.com/s7/default/4774cfe5573645078138625a36a57a95/X2D-compressed.jpg (product page https://us.store.bambulab.com/products/x2d) |
| `p1s.webp` | Bambu Lab P1S | https://store.bblcdn.com/s7/default/10a2c2ce12c54bee8f7443af442685cc/P1S.jpg (product page https://us.store.bambulab.com/products/p1s) |
| `a1.png` | Bambu Lab A1 | https://store.bblcdn.com/s7/default/eff829651265454ba8c27432c4967326/A1-1.png (product page https://us.store.bambulab.com/products/a1) |
| `generic.png` | Fallback | Same cutout as `x1c.png` |

The X1C CDN file was already a transparent product cutout. Backgrounds on the store photos were removed with rembg. Store badges on the H2S, X2D, and P1S shots were covered before cutout. No generated or AI-recreated images.

## Checks

From `web/`:

```bash
npm ci
npm run lint
npm run typecheck
npm test
npm run build
```

`next lint` still warns about `<img>` on `PrinterCard`. That warning is expected.

Python checks from the repo root are unchanged:

```bash
python -m pip install -r requirements-dev.txt
ruff check .
mypy
pytest
```

## Local preview

Point `STATION_API_URL` at the station API. For screenshots in this branch, a local mock on `127.0.0.1:18080` served printer names only (no serials or IPs). `web/.env.local` is gitignored.

## Deploy

Do not deploy this branch to Vercel until the manual Jan 3 release. Ports, filesystem paths, config keys, and startup entry points are unchanged.
