# Station self-check

Miguel runs one command on the Windows station laptop after the Jan 3 test print. It prints a plain-text PASS/WARN/FAIL report he can paste into chat.

## Command

```
python -m station.self_check
```

Optional write probe, still leaving no row behind:

```
python -m station.self_check --write-test
```

The default run is read-only. It opens `print_dataset.db` with SQLite `mode=ro`. A missing database or `makerlab.log` is a FAIL that names the path it looked for. The process does not crash. Exit code is 0 only when every check is PASS, including the final `secrets check: PASS` line.

## Checks

1. Latest archived `.gcode.3mf` exists under `_gcode#sha256` and the recomputed SHA-256 matches `file_sha256`. The report shows the first 12 hex characters. Paths are literal because the folder name contains `#`.
2. The latest finished job has `progress_pct_at_end`, `actual_printer_serial`, and `actual_filament_type`. Serials show only the last 4 characters. The line also says whether the serial matches the declared printer and whether the filament matches the sliced type.
3. Without `--write-test`, the report says whether any job already has a `cancel_reason`. With the flag, a synthetic row is written and read back inside a transaction that rolls back.
4. Heartbeat `last_seen_at` is within a fixed 600 s window, and `printer_link` shows each configured printer connected recently. `web.poll_interval_s` is printed as INFO only, because production may leave it at 0 for webhook-driven intake.
5. ERROR and Traceback lines in `makerlab.log` over the last 24 hours, with up to 5 one-line summaries.
6. Count of pre-existing jobs with `audit_selected=1` (expected 0 right after the first restart), audit queue size, and unresolved counts by reason from `analysis/unresolved_jobs.py`.

Every report line goes through a redaction pass. The report must not contain the webhook secret, Blob token, printer access code, NetIDs, student names, emails, IPs, or full file names that contain NetIDs. Pattern redaction covers JSON and `key=value` forms of `webhook_secret`, `webhook`, `access_code`, and `blob_token`, and it keeps the key name. When `config.json` is missing or invalid, the report prints `FAIL config`, skips log summaries, and ends with `secrets check: FAIL`. If the process then crashes, the handler prints only the exception class name.

## Carry-overs from unresolved jobs

`printer_unreachable` fires only after the MQTT disconnect has lasted longer than `mqtt_gap_s`. A mark keeps its first `unresolved_at`. A reconnect shorter than `mqtt_gap_s` does not clear the mark, so alternating ticks do not flap. Jobs that started before this station version's first start get a `backfill:` prefix on `unresolved_detail`. MQTT `record_printer_link` writes at most about once every 30 seconds per printer, except when the connected flag changes.

## TODOs left from review

- A brief disconnect that later leaves a job open past 24 hours can still be marked `unknown` and is never upgraded to `printer_unreachable` (C3/C4).
- `first_started_at` is written on the latest restart of this version, so a later restart moves the historical cutoff.
- SQLite `mode=ro` can still fail when the database directory cannot create `-wal` or `-shm` files. That case is left for later.
