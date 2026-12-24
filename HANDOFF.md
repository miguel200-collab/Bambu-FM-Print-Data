# Handoff

Audit fixes for M6, M7, L3, and L4, plus regression tests for M2 and M5. Branch from `main` at `74a710a`. Do not merge from this note, and do not deploy or publish. Vercel is deployed manually on Jan 3.

## What changed

M2 and M5 were already in the tree at `74a710a`. This branch adds tests that lock those behaviors. Same-name re-uploads keep both inbox files when the bytes differ, store `archive_path` on the upload row, and reuse the file when the SHA-256 matches. `init_db` adds `uploads.archive_path` with an additive migration. `database._connect()` closes the SQLite handle after success and after error.

`POST /api/label-webhook` returns HTTP 409 and writes no label when the upload match is ambiguous.

`POST /api/upload` parses JSON inside the try block and returns HTTP 400 for a malformed or empty body.

`main.py` no longer writes `debug_pythonw.ndjson`. Shutdown sets `should_exit` on the uvicorn server.

L6 already had a 4 second abort on `fetchPrinters` at `74a710a`. This branch leaves that timeout unchanged.

Student upload copy and the upload form are unchanged.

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

## Deploy

Do not deploy this branch until the manual Jan 3 release. Restart the station process after pulling so `init_db` runs. No config key, port, or path changes. No Vercel env changes. After restart, confirm the station API answers and a same-name re-upload keeps both inbox files when the bytes differ.
