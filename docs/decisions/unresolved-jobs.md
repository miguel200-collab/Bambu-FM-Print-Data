# Unresolved print jobs

Spring failure research needs a reason when a job never reaches FINISH, FAILED, or CANCELED. The station records only reasons it can observe. It never invents a printer verdict.

## Lifecycle

MQTT `gcode_state` values the listener handles: IDLE, PREPARE, RUNNING, PAUSE, FINISH, FAILED.

A job row is created when the printer enters PREPARE or RUNNING, or when the station starts and the printer is already in one of those states. PAUSE then RUNNING stays the same job. The row gets a final state when the printer reports FINISH or FAILED, or IDLE while that job is tracked. IDLE is stored as CANCELED.

## Ways a job stays open

- The station process stops before the end message. On restart, leftover FINISH, FAILED, or IDLE is treated as a baseline and ignored.
- The station restarts while the same print is still RUNNING. Baseline creates a new job row. The old row stays open.
- MQTT drops the end transition. If the process stays up, reconnect plus pushall can still close the job. If the process died, the first case applies.
- The printer stays RUNNING and the subtask name changes. Same-state reports do not start a new job or close the old one.
- A terminal state with no tracked job is ignored.
- PAUSE is not a final state. A paused print stays open on purpose.

The station does not poll printers. `web.poll_interval_s` is an optional Blob list. `poll_missed` is not a reason.

## Reasons

| Reason | Evidence |
| --- | --- |
| `printer_reset_or_new_job` | A later job on the same printer, or the printer reported IDLE, FINISH, FAILED, progress 0, or a different subtask, without a final message for this job. |
| `station_offline` | A stored heartbeat gap overlaps the open job. |
| `printer_unreachable` | MQTT has been disconnected longer than `mqtt_gap_s`. |
| `mqtt_gap` | The link stayed up, but no printer message arrived for 10 minutes. |
| `unknown` | None of the above. `unresolved_detail` lists the checks. |

The sweep skips a job that is younger than `labels.unresolved_after_s` (default 86400). Twenty-four hours is longer than a typical campus print, including overnight jobs, and still catches abandoned rows. The sweep also skips a job the printer still reports as PREPARE, RUNNING, or PAUSE with the same subtask.

## Late final state

If MQTT later writes FINISH, FAILED, or CANCELED, that final state stays. The unresolved columns are cleared. Unresolved means the job still has no printer verdict.

## First sweep

The first sweep marks historical open jobs, even if MQTT has not reported a state yet. Rows from before this version usually have no heartbeat or MQTT history, so they land in `printer_reset_or_new_job` when a later job exists, otherwise `unknown`. Those historical marks prefix `unresolved_detail` with `backfill:`. If a later sweep sees that same job still printing, and the printer has not disconnected inside `mqtt_gap_s`, the unresolved reason is cleared and `final_state` stays NULL. The first `unresolved_at` is kept if the job is marked again.

## Cadence

The sweep runs at startup, on the 5 minute heartbeat, and after a Blob fallback poll when `web.poll_interval_s` is set. Production Blob poll may be 0, so the heartbeat is the periodic tick.

## Surfaces

`analysis/unresolved_jobs.py` lists job_id, printer name, and start time, grouped by reason. `analysis/audit.py` counts unresolved jobs. `/audit` and the student label lists do not show these columns.
