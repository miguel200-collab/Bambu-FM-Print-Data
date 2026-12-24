# Blind double-label audit

Spring failure research needs a second, independent label on about 20% of finished jobs. This note records the gating choice and the fields the blind API withholds.

## Gating

The second-labeler page is `/audit`. It is not in the public nav.

The page asks for `AUDIT_LABEL_SECRET`. Miguel enters that value himself in the Vercel project env. The browser never receives `STATION_WEBHOOK_SECRET`. A NetID alone cannot open the queue. Station routes `/api/audit-queue` and `/api/audit-label-webhook` still require `x-station-key` and still return 503 when `webhook_secret` is empty.

The stored labeler id is `AUDIT_LABELER_ID` (default `audit-1`). The Vercel route sets it. The browser cannot choose it.

## Hidden fields

These fields leak the student label, a cancel reason, or a machine verdict. The station audit-queue response does not include them. The Vercel route also strips anything outside the allow list.

- `user_label`
- `cancel_reason`
- `cancel_reason_text`
- `label_time`
- `label_source`
- `final_state`
- `print_error`
- `progress_pct_at_end`
- `actual_printer_serial`
- `actual_filament_type`
- `sliced_filament_type`
- `declared_printer_serial`
- `filament_type`
- `student_name`
- `netid`
- `match_confidence`
- `audit_label`
- `audit_cancel_reason`
- `audit_cancel_reason_text`

The queue returns `job_id`, `filename`, `printer_name`, `start_time`, `end_time`, and `photos`. The station stores no job-end photos today, so `photos` is an empty list.

## Other choices

- Selection uses `labels.audit_rate` (default 0.2) and an injectable RNG. The pick is stored in `audit_selected` and `audit_selected_at`. A restart does not re-roll.
- Startup rolls any finished job whose `audit_selected` is still NULL, so a crash between job end and the pick cannot skip the job.
- Calibration jobs are marked not selected.
- The second label lives in `audit_labels`. Student `write_label` cannot overwrite it. The audit write cannot overwrite the student label.
- A failed audit label requires one of the eight machine codes. The PR 17 legacy null-reason path stays on the student endpoint only.
