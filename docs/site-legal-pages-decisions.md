# Decision log — site legal pages (`docs/site-legal-pages`)

| # | Decision | Why |
|---|----------|-----|
| 1 | Shared `SiteFooter` on home, label, privacy, and terms (not root layout) | Home and label already wrap content in `main.page`; replacing their inline footers avoids double footers and keeps the FAB on home unchanged. |
| 2 | Org-specific strings live in `web/lib/siteLegal.ts` (`DEFAULT_SITE_LEGAL`) | Miguel: public repo — forks edit one typed file; optional `SITE_*` env overrides at deploy. Legal templates stay Cornell-free. |
| 2b | Contact email default `[MakerLAB contact email]` in config | No published MakerLAB address in repo; replace in config before production. |
| 3 | Upload still asks for NetID; no consent checkbox | Product requirement: one-line notice only. NetID field unchanged in `UploadForm`. |
| 4 | Privacy storage wording matches `station/file_watcher.py` | Blob deleted after successful archive to inbox; durable state on station SQLite (`print_dataset.db`). |
| 5 | Policy credits on-page | Basecamp policies (CC BY 4.0) for privacy; Automattic Legalmattic (CC BY-SA 4.0) for terms. |
| 6 | Vitest renders pages via `react-dom/server` | Matches `PrinterCard.test.ts`; no new test dependencies. `siteLegal.test.ts` asserts no Cornell leak with an Example University config. |
| 8 | Empty institution/accessibility URLs hide links/sections | Footer and privacy page conditional on non-empty URL strings. |
| 7 | Did not touch `PrinterCard.tsx`, `app/api/printers/route.ts`, or label API flow | Open PRs #1, #2, #7 overlap risk — this branch is based on `239b405` only. |

## TODO before production

- Replace `[MakerLAB contact email]` with the real lab address (Miguel / Niti review).
- Deploy with the site; smoke-test `/privacy`, `/terms`, footer links, and upload notice (target **Jan 3, 2027**).