# Copy cleanup — decision log (2026-12-24)

## Source

- Review: `/cursor/stores/bot/refs/bambu-copy-review-2026-12-23.md` (main @ `2a4fcec`)
- Branch: `chore/copy-cleanup`

## Miguel correction (overrides review #1 and #2)

**Decision:** Never imply lab staff start prints for students. After upload, students go to the lab and start the print themselves on the station laptop in Bambu Farm Manager.

**Applied instead of review proposed:**

| Item | Review proposed | Shipped |
|------|-----------------|---------|
| #1 Submit paragraph | "Lab staff will start your print." | Upload flow + go to lab to start on station laptop in Bambu Farm Manager |
| #2 Upload success | "Staff will start your print." | Sent to lab + same student self-start instruction |

## Report items

| ID | Status | Notes |
|----|--------|-------|
| 1 Submit paragraph | Adjusted | Miguel correction; dropped export lecture (UX #1) |
| 2 Upload success | Adjusted | Miguel correction; "When it finishes" wording |
| 3 About blurb | Applied | Plain student-facing line |
| 4 Request hint | Applied | |
| 5 Link-sent message | Applied | Removed "when email delivery is configured" |
| 6 Home hero | Applied | |
| 7 Label hero | Applied | |
| 8 NetID hint | Applied | Default "Your Cornell NetID." |
| 9 My prints history hero | Applied | Page + `MyPrintsPageView` |
| 10 My prints request hero | Applied | Page + `MyPrintsRequestPageView` |
| 11 Station offline | Applied | |
| 12 Wrong-file errors | Applied | Unified message |
| 13 Label empty state | Applied | personal links on path only |
| 14 Per-row can't label | Applied | My prints vs email link by feature flag |
| 15 Row submit error | Applied | |
| Minor: loading text | Applied | |
| Minor: my-prints problem copy | Applied | |
| Minor: label email footer | Applied | Dropped ten-seconds parentheticals |
| Minor: personal-link email | Applied | |
| Minor: LabelByLink done | Applied | |
| Minor: Label NetID hint | Skipped | Report says keep as-is |
| Privacy ×3 | Applied | Wording only |
| UX #1 export once | Applied | Via #1 |
| UX #2 header count | Applied | Pill only for live count |
| UX #3 subhead | Applied | "Bambu Farm" |
| UX #4 offline metrics | Applied | Hide metrics row when disconnected |
| UX #5 nav Label | Applied | "Label a print" |
| Terms | Skipped | Report: no cuts |

## Env overrides

Defaults in `siteLegal.ts` only; `SITE_HOME_HERO_BLURB` and `SITE_ABOUT_BLURB` still override at deploy.

## 2026-12-24 — Copy regression tests (PR #11 follow-up)

**Decision:** Add vitest SSR + upload integration tests in `web/lib/copyCleanupRegression.{ssr,upload}.test.ts` and `web/components/PrinterGrid.copyRegression.test.tsx`.

**Skipped:** Tightening `route.test.ts` to require full `netid@cornell.edu` in the neutral message — conflicts with review item #5 (domain-only wording in `buildRequestLinkNeutralMessage`).