# Blob safe cleanup — decision log

## 2026-12-23 — Shared Blob helpers

**Decision:** Extract list/delete/auth into `station/blob_client.py` instead of
duplicating HTTP in `analysis/blob_cleanup.py`.

**Why:** PR #4 (`fix/blob-delete-webhook-hardening`) already fixed delete/list in
`FileWatcher`; one module keeps `x-api-version` and host checks in sync.

## 2026-12-23 — Archive verification

**Decision:** Centralize pre-delete checks in `station/archive_verify.py` (shared
with FileWatcher retry via `verify_archived_upload`).

**Why:** Cleanup CLI and file-watcher retry must apply the same rules as PR #4's
`archive_file_size` + sha256 guards.

## 2026-12-23 — `archive_file_size` column

**Decision:** Use PR #4's nullable `uploads.archive_file_size` (bytes at archive
time); do not add a parallel `archive_size` column.

**Why:** Single source of truth for fail-closed delete guards.

## 2026-12-23 — `--apply` vs `--archive-missing`

**Decision:** `--apply` deletes **READY_TO_DELETE** only. Archiving
NEEDS_ARCHIVE requires explicit `--archive-missing`, which may delete only after
`verify_archived_upload` passes (same checks as READY).

**Why:** Plain `--apply` must not indirectly delete via `FileWatcher._process_blob`.

## 2026-12-23 — Blocked done rows

**Decision:** A young NEEDS_ARCHIVE blob with a `done` row but invalid/missing
archive is reported as an error under `--archive-missing`, not silently skipped by
`_already_processed`.

**Why:** Operator must see “needs review” instead of a false success.

## 2026-12-23 — STUCK_ORPHAN vs NEEDS_ARCHIVE

**Decision:** `STUCK_ORPHAN` = (failed **or** unverifiable) **and**
`age >= --min-age-days`. Everything else non-ready goes to `NEEDS_ARCHIVE`.

**Why:** Young failures should be re-processed; only aged unverifiable blobs are
flagged for manual review.

## 2026-12-23 — `--limit`

**Decision:** `--limit` caps READY deletes and `--archive-missing` processing
independently (up to N each).

**Why:** Safer first production run after deploy (recommend `--limit 5` initially).

## 2026-12-23 — Incomplete Blob list

**Decision:** When `BlobListResult.complete` is false, print `INCOMPLETE LIST` and exit
nonzero; skip `--apply` and `--archive-missing` destructive work (dry-run still prints
the partial plan but exits 1).

**Why:** Partial listing must not look like a full audit or trigger deletes.

## 2026-12-23 — Verified delete hook

**Decision:** `FileWatcher(delete_blob_safely_hook=...)` plus `make_verified_blob_delete()`
for `--archive-missing`; post-download verify must pass or the run reports needs-review.

**Why:** Tests exercise the real watcher with only download/HTTP faked; no private-method
monkeypatch.

## 2026-12-23 — Log masking

**Decision:** Student NetIDs are masked in CLI output and station/cleanup logs via
`station/path_mask.py`.

**Why:** `makerlab.log` must not record raw NetIDs from blob pathnames.