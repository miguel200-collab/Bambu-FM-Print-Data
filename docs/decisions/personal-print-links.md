# Personal print links (decision log)

## 2026-12-23 — Why signed email links replace NetID-only listing

**Problem:** `GET /api/my-prints?netid=` let anyone who knew a NetID list another student's recent print filenames (labeling was gated in PR #7, listing was not).

**Decision:** Students request a link at `/my-prints/request`. The site emails a signed token to `<netid>@cornell.edu`. History, labeling, and download minting all require that token (or, for labeling only, the uploader `label_token` path on `/label`).

## 2026-12-23 — Token and secrets

**Decision:** Personal links use HMAC-SHA256 over JSON claims `{ n, exp, v }`, same shape as `web/lib/labelLinks.ts`. The MAC key is `PERSONAL_PRINT_LINK_SECRET` when set, otherwise `HMAC-SHA256(LABEL_LINK_SECRET, "makerlab-personal-print-v1")`. Default TTL 7 days (`PERSONAL_PRINT_LINK_TTL_DAYS`). Per-print email links (`?t=` on `/label`) unchanged.

## 2026-12-23 — Retiring public `/api/my-prints`

**Decision:** When `PERSONAL_PRINT_LINKS_ENABLED=true`, the Vercel `GET /api/my-prints` route returns **410** with a pointer to My prints. The station endpoint remains for server-side proxies (`/api/personal-prints`). Uploader-only labeling on `/label` uses `POST /api/uploader-prints` with `label_tokens` from `localStorage` — no NetID-only listing.

## 2026-12-23 — Labeling sources

**Decision:** Station `POST /api/label-webhook` accepts `source=personal`: NetID ownership check only (no `label_token`). Covers pre-deploy prints and emailed personal links. `source=web` and `source=email` unchanged.

## 2026-12-23 — Downloads via tunnel

**Decision:** Vercel never streams file bytes. `POST /api/personal-prints/download` verifies the personal link, then calls station `POST /api/archive-download-token`. The browser opens `STATION_API_URL/api/archive-download?d=<short-lived token>` directly. Paths come from `uploads.archive_path` in SQLite; `station/archive_download.resolve_archive_path` rejects traversal and requires the file under `inbox_dir/<netid>/`. Download MAC key: `HMAC(webhook_secret, "makerlab-archive-download-v1")`.

## 2026-12-23 — Request link oracle and rate limits

**Decision:** `POST /api/request-personal-link` always returns the same neutral JSON whether or not the NetID has prints and whether email is configured. Per-NetID (5/hour) and per-IP (30/hour) in-memory limits; over-limit still returns the neutral body.

## TODOs

- **Delete my files:** Legal copy says students can ask MakerLAB to delete their folder; no self-service delete button in this feature.