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

## 2026-12-23 — `/label` gating (web vs email)

**Problem:** Anyone who knew a NetID + job UUID could POST `/api/label` after seeing a NetID on the dashboard.

**Decision:** Each `uploads` row gets a `label_token` (`secrets.token_urlsafe(32)`), backfilled on migration. Flow:

1. Student enters NetID → `GET /api/my-prints` (still NetID-only; known v1 limitation) returns prints **with** `label_token` per row.
2. `POST /api/label` requires `label_token` + `netid` + `job_id` + `outcome`. Station verifies token against the matched upload, then NetID ownership.

**Email flow (future / `EMAIL_LABELING_ENABLED`):** Unchanged — signed `?t=` token on `/label` → `POST /api/label` with `source=email` (no per-upload token). `LABEL_LINK_SECRET` links are independent of `label_token`.

**Already-sent emails:** None in production (`labels.email_enabled` false). When email is enabled later, links signed with `LABEL_LINK_SECRET` continue to work; they do not use `label_token`.

**What is still not protected:** Guessing or knowing a NetID still lists recent prints via `/api/my-prints`. Mitigation for that is out of M3; removing NetIDs from the public dashboard blocks the casual "read NetID off printer card" attack.

## 2026-12-23 — M4 CORS

**Finding:** No browser code calls the station directly (`PrinterGrid` / `ConnectionPill` poll same-origin `/api/printers`; `cameraUrl()` is unused). `main.py` does not pass `cors_origins` into `create_app` today.

**Decision:** Skip M4 in this PR — no direct browser→station traffic to protect with tightened CORS; wiring `cors_origins` from config would be behavior change without a verified caller list.