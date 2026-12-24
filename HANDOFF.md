# Handoff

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
