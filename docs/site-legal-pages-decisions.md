# Decision log — site legal pages (`docs/site-legal-pages`)

| # | Decision | Why |
|---|----------|-----|
| 1 | `SiteFooter` in root `layout.tsx` inside `.site-footer-wrap` | Verifier: footer on every route including default 404; removed per-page footers. |
| 1b | `SiteTopbar` + `topbarBrandPrimary` / `topbarBrandSuffix` in `siteLegal` | Legal pages and nav brand read config; no hardcoded Cornell in page modules. |
| 2 | Org-specific strings live in `web/lib/siteLegal.ts` (`DEFAULT_SITE_LEGAL`) | Miguel: public repo — forks edit one typed file; optional `SITE_*` env overrides at deploy. Legal templates stay Cornell-free. |
| 2b | Contact email only from `SITE_CONTACT_EMAIL` | Miguel: no hardcoded address in repo. Unset/empty → in-person Questions line using `labShortName`. |
| 3 | Upload still asks for NetID; no consent checkbox | Product requirement: one-line notice only. NetID field unchanged in `UploadForm`. |
| 4 | Privacy storage wording matches `station/file_watcher.py` | Blob deleted after successful archive to inbox; durable state on station SQLite (`print_dataset.db`). |
| 5 | Policy credits on-page | Basecamp policies (CC BY 4.0) for privacy; Automattic Legalmattic (CC BY-SA 4.0) for terms. |
| 6 | Vitest renders pages via `react-dom/server` | Matches `PrinterCard.test.ts`; no new test dependencies. `siteLegal.test.ts` asserts no Cornell leak with an Example University config. |
| 8 | Empty institution/accessibility URLs hide links/sections | `envStrPresent` distinguishes unset env (use default) from `""` (hide). Footer includes institution privacy link when URL set. |
| 9 | Privacy copy matches station behavior | Backups via synced folder (`run_backup.bat`), blob delete + retry, features/hashes/families, logs with NetIDs, optional email off by default. |
| 10 | Personal print links (PR #9) | Privacy section worded “if enabled”; nav via `SiteTopbar`; My prints UI strings in `siteLegal`; `RequestPersonalLink` uses config for ID label and email domain. |
| 7 | Avoided overlapping in-flight PR files where possible during initial legal work | Later merged via PR #8 (`main` at `be131a7`) with PR #7/#9 station and personal-print changes. |

## TODO before production

- Set `SITE_CONTACT_EMAIL` on Vercel once Niti confirms the lab address (not a merge blocker).
- Deploy with the site; smoke-test `/privacy`, `/terms`, footer links, and upload notice (target **Jan 3, 2027**).