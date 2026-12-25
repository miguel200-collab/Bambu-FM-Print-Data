# Handoff

Station self-check for the Jan 3 test print. Miguel runs `python -m station.self_check` on the Windows station laptop and pastes the PASS/WARN/FAIL report into chat. Branch from `main` at `96a7aaa`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## Snapshots

Snapshots, end progress, error codes, popups, and reprints may be used to MAKE labels but must never be used as predictor features. Predictor features are pre-print only.

- **Capture** (`station/snapshots.py`, `mqtt_listener.py`): station-only JPEGs saved at `<dir>/<job_id>/<trigger>.jpg` for three triggers per job via a single non-blocking worker thread calling `station.camera.fetch_snapshot`:
  - `first_layer`: `print.layer_num` transitions `1 -> >=2` (fallback timer `fallback_first_layer_minutes` after entering `RUNNING` if `layer_num` is never reported).
  - `mid`: first progress report with `mc_percent >= mid_percent`.
  - `end`: immediately on `FINISH`, `FAILED`, or `CANCELED` before live telemetry is cleared.
  - Rows live in `job_snapshots` (`UNIQUE(job_id, trigger)`, `status` in `ok`/`failed`/`deleted`); `print_jobs` adds `layer_num_at_end` and `total_layer_num`.
- **Config** (`config.json.template`): optional `snapshots` block, **off by default** (`enabled: false`, `dir: "snapshots"` next to DB, `retention_days: 365`, `fallback_first_layer_minutes: 5`, `mid_percent: 50`). Missing block = disabled. `dir` must be a dedicated subfolder inside the DB folder (never a symlink, never overlapping `web.inbox_dir` or the repo root).
- **Retention & `self_check`**: cleanup runs at startup and at most once per 24 h, deleting only expired `.jpg` files inside the resolved snapshot dir without following symlinks and reconciling missing `ok` rows to `deleted` (never flipping `failed` rows). `python -m station.self_check` stays read-only (`os.access`, redacted): disabled = `INFO` (exit 0 unaffected); enabled = `WARN` only with `>= 3` attempts in 24 h and either `ok=0` or `failed > 25%`.
- **Offline export & `model_labels`**: `python analysis/snapshot_export.py --db <path> --out <manifest.jsonl> [--since <iso-ts>] [--snapshot-dir <dir>]` makes zero network calls, opens SQLite read-only (`?mode=ro`), and builds every JSONL row through the deny-by-default `OUTPUT_SCHEMA` (no names, NetIDs, raw filenames, or full serials; serial-prefix `printer_model` only; `file_features` kept separate). Note (LOW-20): a read-only open can create `-wal`/`-shm` files next to a WAL DB, while the DB bytes stay unchanged. Model labels live in `model_labels` (`success`, `real_failure`, `cancel_no_failure`, `unclear`, confidence `[0, 1]` rejecting NaN/Inf) and never write `print_jobs.user_label`.
- **Manual station checks after Jan 3**:
  - Enable `snapshots.enabled: true` and restart `MakerLabStation`: `self_check` shows snapshots enabled, exit 0.
  - Test print on an X1C, the H2S, and the X2D: `first_layer.jpg`, `mid.jpg`, and `end.jpg` exist and there are 3 `ok` rows per job.
  - Mid-print cancel: `end.jpg` exists.
  - Restart while `RUNNING` and while `PAUSED` (with an open job): same `job_id`, no duplicate rows.
  - Restart while `PAUSED` with no open job, then resume: expect 0 rows before and exactly 1 after.
  - `python -m station.self_check`: `PASS`/`INFO` with exit 0, or a clear `WARN` with exit 1.
  - Expired `.jpg` planted and station restarted: the file is deleted and its row is marked `deleted`.
  - NSSM service account permissions: it can read and write the `snapshots` folder, and rows stay `ok` after cleanup.
  - Log grep (`makerlab.log`): no secrets, IPs, serials, access codes, camera URLs, or NetIDs.

## Self-check

`python -m station.self_check` is read-only. It checks the latest research archive hash, job-end actuals, stored cancel reasons, heartbeat and printer_link freshness, recent `makerlab.log` errors, audit/unresolved counts, and a secrets redaction pass. `--write-test` writes a cancel reason inside a transaction that rolls back. See `docs/decisions/station-self-check.md`.

This version also waits until an MQTT disconnect lasts longer than `mqtt_gap_s` before marking `printer_unreachable`, prefixes historical unresolved details with `backfill:`, keeps the first `unresolved_at`, and throttles `printer_link` writes to about once every 30 seconds per printer.

Restart MakerLabStation after pull so `init_db` can add `station_runtime.first_started_at`. Do not delete `print_dataset.db`. Do not remake the NSSM service.

## Earlier handoff notes

Unresolved-job reasons for spring failure research. A job that never reaches FINISH, FAILED, or CANCELED gets a detectable reason. Branch from `main` at `3d2a747`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## Unresolved jobs

At startup, on the 5 minute heartbeat, and after a Blob fallback poll, the station sweeps open jobs older than `labels.unresolved_after_s` (default 86400). It writes `unresolved_reason`, `unresolved_detail`, and `unresolved_at`. It never writes `final_state`. A job the printer still reports as printing is left alone.

Reasons: `printer_reset_or_new_job`, `station_offline`, `printer_unreachable`, `mqtt_gap`, `unknown`. `poll_missed` is unused because the station does not poll printers. A later MQTT final state keeps the verdict and clears the unresolved columns.

The first sweep marks historical open jobs. If MQTT later shows that same job still printing, the unresolved columns are cleared. See `docs/decisions/unresolved-jobs.md`.

Report: `python analysis/unresolved_jobs.py`. It prints job_id, printer name, and start time, grouped by reason.

Migration: `init_db` adds the three nullable columns and the heartbeat and printer-link tables. Additive and rerunnable. Do not delete `print_dataset.db`.

Restart MakerLabStation after pull so `init_db` and the first sweep run. Station-first is safe because the current site does not read the new columns. Optional config: `labels.unresolved_after_s`.

## Earlier handoff notes

Blind double-label audit for spring failure research. About 20% of finished jobs are picked for a second, independent label. Branch from `main` at `9277b29`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## Blind audit

When a job reaches a final state, the station rolls once with `labels.audit_rate` (default 0.2) and stores `audit_selected` and `audit_selected_at`. A restart does not re-roll. The first migration marks every already-finished job `audit_selected = 0`, so startup catch-up covers only jobs that finish after this version is installed.

`/audit` lists selected jobs that have no second label yet. The page asks for `AUDIT_LABEL_SECRET`, which Miguel enters himself in Vercel. It is not linked from the public nav and does not accept a bare NetID. The station queue response omits the student label, cancel reason, and machine verdict. See `docs/decisions/blind-double-label-audit.md`.

The second label is stored in `audit_labels` (`audit_label`, `audit_cancel_reason`, `audit_cancel_reason_text`, `audit_labeled_at`, `audit_labeler_id`). It uses the same eight-reason picker. It never overwrites the student label.

Migration: `init_db` adds `audit_selected` and `audit_selected_at` on `print_jobs` and creates `audit_labels`. When `audit_selected` is first added, finished rows are set to `0`. Additive and rerunnable. A later `init_db` does not overwrite a stored pick. Do not delete `print_dataset.db`.

Restart MakerLabStation after pull so `init_db` runs. Redeploy Vercel after the station is up. Station-first is safe because the current site does not call the audit routes. Optional config: `labels.audit_rate`. New Vercel env: `AUDIT_LABEL_SECRET`, optional `AUDIT_LABELER_ID`.

## Earlier handoff notes

Cancel-reason picker for spring failure research. A failed label now stores a stable machine code, and `other` also stores a short stripped note. Branch from `main` at `f55638a`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## Cancel reason

`/label`, the email-link label view, and My prints show one-tap reasons after the student taps Print failed: spaghetti/detached, warping, adhesion, clog/under-extrusion, layer shift, wrong settings/file, user changed mind, other. Other requires a short note. A succeeded label stays one tap and clears any saved reason.

The station stores `print_jobs.cancel_reason` as a machine code (`spaghetti_detached`, `warping`, `adhesion`, `clog_under_extrusion`, `layer_shift`, `wrong_settings_file`, `user_changed_mind`, `other`) and `print_jobs.cancel_reason_text` only for `other`. `POST /api/label-webhook` still accepts a failed label with no `cancel_reason` field, or with a null one, and stores both reason columns as NULL. That keeps the currently deployed site working after the station restarts and before Vercel ships the picker. An empty-string reason is rejected. The station also rejects an unknown code, `other` with an empty note, and a note longer than 200 characters after strip. The new site still requires a reason before it saves a failed label. Ambiguous match still returns 409 and writes nothing, including no reason. Empty `webhook_secret` still returns 503.

Listing endpoints return the saved reason so a later visit can show it. The later blind-audit label can store the same two fields on its own row.

Migration: `init_db` adds `cancel_reason` and `cancel_reason_text` with `ALTER TABLE ... ADD COLUMN` when they are missing. Additive and rerunnable. Existing rows stay unchanged; old jobs keep NULL in the new columns.

Restart MakerLabStation after pull so `init_db` runs. Redeploy the Vercel site after the station is up. Station-first is safe because a failed label from the old site, with no `cancel_reason`, still returns 200 and stores NULL. No port, inbox path, config key, or new env var.

## Earlier handoff notes

Job-end actuals for spring failure research: `progress_pct_at_end`, `actual_printer_serial`, and `actual_filament_type`, stored next to the slicer setting in the uploaded file and the declared printer. Branch from `main` at `152c5bf`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## Job-end actuals

When a tracked print reaches FINISH, FAILED, or IDLE-after-start (stored as `CANCELED`), the listener writes:

- `print_jobs.progress_pct_at_end` from the last valid `mc_percent` on the end report, or from the last RUNNING/PAUSE/PREPARE report if the end report omits it
- `print_jobs.actual_printer_serial` from the MQTT monitor that received the report
- `print_jobs.actual_filament_type` from the tray the print used (`ams.tray_now`: `254` = external `vt_tray`, otherwise the AMS tray with that global id). If `tray_now` is missing, the listener uses the only source that reports a type; if both external and AMS report a type, it stores NULL

`sliced_filament_type` is copied from the matched upload's `file_features.filament_type` (the slicer setting in the uploaded file). `declared_printer_serial` is `uploads.target_printer` when that is not `any`, otherwise `uploads.printer_serial`. Those columns are never overwritten by printer telemetry. Existing `filament_type` and `printer_serial` keep their previous meaning.

Missing or malformed MQTT fields store NULL. The listener does not crash.

Migration: `init_db` adds the five columns with `ALTER TABLE ... ADD COLUMN` when they are missing. Additive and rerunnable. Existing rows stay unchanged; old jobs keep NULL in the new columns.

Restart MakerLabStation after pull so `init_db` runs. No port, inbox path, or config key change.

## Earlier handoff notes

G-code research archive keyed by `job_id` and `file_sha256`, plus a disk-use warning. Branch from `main` at `458fce5`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## G-code research archive

Every processed upload still lands in the student inbox at `web.inbox_dir/<netid>/`. Matching, blob-delete verification, and personal-print downloads still read `uploads.archive_path`. A second copy is stored at `web.inbox_dir/_gcode#sha256/<file_sha256>.gcode.3mf`. Identical bytes share that file. The folder name contains `#`, which a sanitized NetID cannot contain, so a student folder cannot collide with it. `gcode_archives.archive_path` always stores that research path, never the student inbox path.

`job_id` is unknown at upload time. `gcode_archives` records the upload with `job_id` NULL. The station writes `job_id` when a print job matches that upload (job start, job end, and startup catch-up). Ambiguous matches stay unlinked. A reprint of the same upload gets its own row that points at the same SHA-256 file.

`init_db` creates `gcode_archives` with `CREATE TABLE IF NOT EXISTS` and the related indexes. The migration is additive and rerunnable. Existing `print_jobs` and `uploads` rows are left unchanged.

Disk warning defaults: `web.archive_disk_warn_bytes` = 21474836480 (20 GiB used) and `web.archive_min_free_bytes` = 5368709120 (5 GiB free). Crossing either threshold logs a warning and updates `station.gcode_archive.last_disk_status()`. Archives are never deleted. Existing `config.json` files keep working without these keys.

Restart MakerLabStation after pull so `init_db` and catch-up run. No port or inbox path change. Optional: add the two disk keys to `config.json` if the defaults should change.

## Earlier handoff notes

Audit fixes for M6, M7, L3, and L4, plus regression tests for M2 and M5. Branch from `main` at `74a710a`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## What changed

M2 and M5 were already in the tree at `74a710a`. This branch adds tests that lock those behaviors. Same-name re-uploads keep both inbox files when the bytes differ, store `archive_path` on the upload row, and reuse the file when the SHA-256 matches. `init_db` adds `uploads.archive_path` with an additive migration. `database._connect()` closes the SQLite handle after success and after error.

`POST /api/label-webhook` returns HTTP 409 and writes no label when the upload match is ambiguous.

`POST /api/upload` parses JSON inside the try block and returns HTTP 400 for a malformed or empty body.

`main.py` no longer writes `debug_pythonw.ndjson`. Uncaught exceptions still go to `makerlab.log`. Shutdown sets `should_exit` on the uvicorn server.

L6 already had a 4 second abort on `fetchPrinters` at `74a710a`. This branch leaves that timeout unchanged.

Student upload copy and the upload form are unchanged.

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

From the repo root:

```bash
python -m pip install -r requirements-dev.txt
ruff check .
mypy
pytest
```

From `web/`:

```bash
npm ci
npm run lint
npm run typecheck
npm test
npm run build
```

`next lint` still warns about `<img>` on `PrinterCard`. That warning is expected.

## Local preview

Point `STATION_API_URL` at the station API. For screenshots in this branch, a local mock on `127.0.0.1:18080` served printer names only (no serials or IPs). `web/.env.local` is gitignored.

## Deploy

Do not deploy this branch until the manual Jan 3 release. Restart the station process after pulling so `init_db` runs. No config key, port, or path changes. No Vercel env changes. After station restart, a unique-match label saves, and an ambiguous match returns 409 with nothing written.

For the G-code research archive on this branch: pull, restart MakerLabStation in place, confirm `makerlab.log` shows database initialised, then after a test upload confirm Windows and the NSSM service created `C:\BambuSubmissions\_gcode#sha256\` and published the file with `os.replace`. Hash it with `Get-FileHash -Algorithm SHA256 -LiteralPath 'C:\BambuSubmissions\_gcode#sha256\<sha>.gcode.3mf'` (single quotes are required because of `#`) and match `uploads.file_sha256`. After that file is printed, `gcode_archives.job_id` is filled. Confirm the nightly backup copied the `_gcode#sha256` folder. Disk keys in `config.json` are optional. Any later route, UI, or API that exposes the research path must encode `#` as `%23`.

For job-end actuals: after a test print finishes, fails, or is canceled, the `print_jobs` row shows `progress_pct_at_end`, `actual_printer_serial`, and `actual_filament_type`. `sliced_filament_type` still matches the slicer setting in the uploaded file, and `declared_printer_serial` still matches the upload target or the printer the file was pushed to.

For the cancel-reason picker: restart the station first, then redeploy Vercel. Between those two steps, the old site can still save a failed label with no reason. After Vercel redeploy, label a canceled or failed test print as failed, tap a reason, and confirm `print_jobs.cancel_reason` holds the machine code. Open the same print again and confirm the saved reason is shown. An ambiguous match still returns 409 and writes nothing.
