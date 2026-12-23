# Site legal pages — decision log

## 2026-12-23 — Footer in root layout

**Decision:** Add a shared `SiteFooter` in `app/layout.tsx` instead of duplicating
footers on each route.

**Why:** Requirement is a footer on every page; one component keeps links in sync.

## 2026-12-23 — Contact placeholder

**Decision:** Use `[MakerLAB contact email]` on the privacy page — no address in the
repo or live site copy to reuse.

**Why:** User instruction: do not invent an address; replace before production.

## 2026-12-23 — Storage wording

**Decision:** Describe Blob as short-lived handoff storage deleted after the station
laptop successfully archives the upload (per `file_watcher.py` / upload webhook flow).

**Why:** Must match what the code actually does.

## 2026-12-23 — Upload notice placement

**Decision:** One line below the submit button in `UploadForm`, no blocking checkbox.

**Why:** User asked for minimal friction for student users.

## 2026-12-23 — Policy sources

**Decision:** Adapt tone/structure from Basecamp policies (CC BY) and Automattic
Legalmattic (CC BY-SA); credit both on each legal page.

**Why:** User-requested open templates with attribution.

## 2026-12-23 — Pre-merge review

**Decision:** PR notes that Miguel and MakerLAB (Niti) should review final text
before go-live; Jan 3, 2027 deploy check for `/privacy`, `/terms`, and footer.

**Why:** Lab-owned copy should be approved by staff.