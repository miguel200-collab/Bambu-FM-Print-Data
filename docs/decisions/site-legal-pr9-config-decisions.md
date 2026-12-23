# Decision log — PR #9 strings → `siteLegal` (post PR #8)

| # | Decision | Why |
|---|----------|-----|
| 1 | `buildRequestLinkNeutralMessage` + `invalidStudentIdMessage` in `siteLegal.ts` | Remove Cornell-only copy from `personalPrintMessages.ts` and `/api/request-personal-link`. |
| 2 | Recipient domain from `printFinishedEmailDomain` only (not `EMAIL_DOMAIN` fallback) | Single source of truth with `SITE_PRINT_FINISHED_EMAIL_DOMAIN`; Cornell deploy keeps `cornell.edu` in `DEFAULT_SITE_LEGAL`. |
| 3 | `isStudentNetId` alias on existing regex | Same validation as before; only user-facing strings move to config. |
| 4 | `MyPrints*PageView` test helpers | Leak tests render my-prints shells without duplicating page modules. |
| 5 | Privacy “Who can see it” names Resend for personal links too | Matches live email path for `request-personal-link`, not only optional print-finished mail. |