# M3 — Printer privacy and label gating (decision log)

## 2026-12-23 — Public `/api/printers` field set

**Context:** Unauthenticated station and Vercel proxy returned full `PrinterMonitor.snapshot()` (LAN IP, serial, camera URL) and raw `subtask_name` (`<netid>_<file>`).

**Decision:** Station `GET /api/printers` returns `station.public_api.public_printer_snapshot()` only: `id` (printer slug), `name`, connection/state, redacted `subtask_name`, temperatures, filament. Vercel `GET /api/printers` runs the same redaction via `web/lib/publicPrinters.ts` (defense in depth). SSR (`app/page.tsx`) uses `toPublicPrinters()` before hydrating client components.

**Consumers removed / changed:**

| Field | Was consumed by | Replacement |
| --- | --- | --- |
| `serial` | `PrinterGrid` key, `UploadForm` `<option value>` | `id` (slug from printer name) |
| `ip`, `camera_url`, `gcode_file` | Nothing in the public web app (camera helper unused in UI) | Omitted |
| Raw `subtask_name` | `PrinterCard` "File" row | `public_job_display_name()` strips `^[a-z]{2,4}[0-9]{1,5}_` prefix |

Station-side camera proxy still resolves printers by serial on `GET /api/printer/{serial}/camera` (unchanged; still unauthenticated — noted, not in M3 scope).

## 2026-12-23 — Upload target printer in blob pathname

**Decision:** Browser sends printer slug (`id`) in `incoming/<netid>__<slug>__<file>` instead of serial. `FileWatcher._resolve_monitor` matches serial (legacy pathnames) or `printer_slug(name)`.

**Tradeoff:** Old queued blobs with serial in the pathname still work; new uploads use slug only.

## 2026-12-23 — `/label` gating (uploader-only token)

**Problem:** Returning `label_token` from NetID-only `GET /api/my-prints` let anyone who knew a NetID fetch tokens and label prints.

**Decision:**

1. **Mint** at upload time: `POST /api/upload/label-token` (browser) + the same token in upload `clientPayload` / Vercel `tokenPayload` → `POST /api/blob-webhook` → `uploads.label_token` on the station. Tokens are never logged.
2. **Browser storage:** `web/lib/labelTokenStorage.ts` saves the token in `localStorage` keyed by expected print/subtask names for that submission.
3. **`GET /api/my-prints`:** Lists prints only — **no `label_token`** (station + Vercel proxy strips it defensively).
4. **`POST /api/label` (web):** Requires `label_token` from localStorage; station checks with `hmac.compare_digest` (length-checked). NetID ownership check unchanged.
5. **Email path:** Signed `?t=` (`LABEL_LINK_SECRET`) → `source=email` — unchanged.

**What is still not protected:** Knowing a NetID still **lists** recent prints on `/api/my-prints` but **cannot label** them without the uploader token or email link.

**Pre-deploy / other-device prints:** Rows backfilled with `label_token` in SQLite are not in any browser; web labeling is unavailable — use the email link path when `EMAIL_LABELING_ENABLED` is on, or resubmit from the same browser after deploy.

## 2026-12-23 — M4 CORS

**Finding:** No browser code calls the station directly (`PrinterGrid` / `ConnectionPill` poll same-origin `/api/printers`; `cameraUrl()` is unused). `main.py` does not pass `cors_origins` into `create_app` today.

**Decision:** Skip M4 in this PR — no direct browser→station traffic to protect with tightened CORS; wiring `cors_origins` from config would be behavior change without a verified caller list.

## 2026-12-23 — Print progress on public `/api/printers` (PR #1 stack)

**Context:** Progress bar work adds `mc_percent` and `mc_remaining_minutes` from Bambu MQTT. They are non-identifying telemetry (no IP, serial, access code, or NetID).

**Decision:** Include both fields in `station.public_api.public_printer_snapshot()` and `web/lib/publicPrinters.ts` allowlist. Job names still pass through `public_job_display_name()`. Privacy tests assert progress values pass through without forbidden keys or NetID substrings.

**Merge order (stack on `main`, one PR at a time):** merge PR #1 (progress bar) first, then PR #2 (shared poll), then PR #3 (test hardening). PRs #2–#3 target `main`; after each earlier PR merges, the next PR’s diff shrinks to its own commits.