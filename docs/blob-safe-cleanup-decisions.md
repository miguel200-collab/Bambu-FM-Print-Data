# Blob safe cleanup — decision log

## 2025-12-23 — Shared Blob helpers

**Decision:** Extract list/delete/auth into `station/blob_client.py` instead of
duplicating HTTP in `analysis/blob_cleanup.py`.

**Why:** PR #4 (`fix/blob-delete-webhook-hardening`) already fixed delete/list in
`FileWatcher`; one module keeps `x-api-version` and host checks in sync.

## 2025-12-23 — Archive verification

**Decision:** Centralize pre-delete checks in `station/archive_verify.py`
(path inside inbox, sha256, optional blob list size, optional `archive_size` column).

**Why:** Cleanup CLI and FileWatcher retry path must apply the same rules.

## 2025-12-23 — `archive_size` column

**Decision:** Add nullable `uploads.archive_size` (bytes at archive time) via the
existing additive migration path.

**Why:** User requirement names path/size/sha256; stored size catches tampering
between archive and delete without relying on a live Blob `list` size alone.

## 2025-12-23 — NEEDS_ARCHIVE `--apply` behavior

**Decision:** Run `FileWatcher._process_blob` in-process with
`get_monitors=lambda: ()` so download → inbox → hash → delete matches production,
without starting the daemon or calling the webhook.

**Why:** Reuses the tested pipeline; printer push is already non-fatal when no
monitor is available.

## 2025-12-23 — STUCK_ORPHAN vs NEEDS_ARCHIVE

**Decision:** `STUCK_ORPHAN` = (failed **or** unverifiable) **and**
`age >= --min-age-days`. Everything else non-ready goes to `NEEDS_ARCHIVE`.

**Why:** Young failures should be re-processed with `--apply`; only aged
unverifiable blobs are flagged for manual review.

## 2025-12-23 — `--limit`

**Decision:** `--limit` caps READY deletes and NEEDS_ARCHIVE processing
independently (up to N each).

**Why:** Safer first production run after deploy.