# Remove target printer dropdown (2025-12-24)

## Context

The upload form let students pick a target printer, but that value only affected the blob pathname segment and `uploads.target_printer`. The printer that ran the job is determined from MQTT and matched to the upload by subtask name and start time.

## Decisions

1. **Remove UI only** — Drop the dropdown and always pass `any` to `buildPathname`. Pathname format `incoming/<name>__<target>__<file>` is unchanged byte-for-byte when target is `any`.
2. **No station changes** — Deprecation of the best-effort printer push (including when target is `any`) is out of scope; noted in the PR under Decisions and TODOs.
3. **Privacy copy** — Remove mention of a chosen target printer from the public privacy page; uploads are described as file + filename only.
4. **Printer status on home** — Grid and connection pill still fetch `/api/printers`; only the upload form stops consuming that list.

## Tests

- Upload pathname uses `incoming/...__any__...`
- Form has no target printer label or select
- Station-laptop self-start copy regression unchanged