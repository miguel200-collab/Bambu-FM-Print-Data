"""
file_watcher.py — Bridge between Vercel Blob and the Bambu printers.

Processing is **webhook-driven** to stay within Vercel Blob's free Hobby operation
limits (a 10s polling loop would exhaust the 2,000 advanced-ops/month quota in
hours, since every `list` counts as an advanced operation). The flow:

  - The Vercel site does a server-side `put()` to Blob, then POSTs a small
    notification to this station's `/api/blob-webhook` endpoint (via the
    Cloudflare Tunnel) containing the blob's `pathname` and `url`.
  - The webhook handler (in api_server.py) verifies a shared secret and enqueues
    the blob onto the watcher's queue.
  - The watcher thread downloads the blob by its URL (a cheap read, not a
    `list`), renames it, uploads it to a printer, deletes the blob, and archives
    the local copy into the organized inbox.
  - On startup the watcher does ONE catch-up `list` to grab anything that was
    uploaded while the station was offline (or whose webhook was missed).
  - An optional low-frequency fallback poll (`fallback_poll_interval_s`,
    default 0 = disabled) can be enabled as a safety net. Keep it rare: each poll
    is one advanced operation, and Hobby only allows 2,000/month.

Per-blob steps:
  1. Parse student name, target printer, and original filename from the blob
     pathname (encoded by the Vercel upload route as
     "incoming/<name>__<targetSerial>__<originalFilename>").
  2. Download the blob to a local incoming/ dir.
  3. Rename to "<name>_<originalFilename>.gcode.3mf" (extension normalised to the
     printer's native .gcode.3mf format).
  4. Resolve the target printer (the chosen serial, or any idle printer if the
     student left it as "any").
  5. Push the file to the printer via printer_uploader.upload_file().
  6. On success: delete the blob (so it isn't reprocessed) and mark the uploads
     row done, and archive the renamed local copy into the organized inbox at
     ``<inbox_dir>/<sanitized student name>/<name>_<filename>.gcode.3mf`` so the
     student can find it from BFM's Upload dialog. On failure: mark failed and
     leave the blob for a backoff retry.

Vercel Blob has no metadata-update endpoint, so "processed" is signalled by
deleting the blob once the file has been handed to the printer. The uploads
table is the durable record.
"""

from __future__ import annotations

import logging
import queue
import re
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

import database as db
from mqtt_listener import PrinterMonitor
from station import gcode_archive, gcode_features, printer_uploader
from station.archive_verify import verify_archived_upload
from station.blob_client import BlobClient, BlobListResult, blob_auth_headers
from station.blob_urls import is_allowed_blob_url
from station.matching import printer_slug, sanitize_name
from station.path_mask import mask_archive_rel, mask_pathname

log = logging.getLogger(__name__)

_BLOB_API_VERSION = "12"  # re-exported compat for tests that import from here
_POLL_INTERVAL_S = 10.0
# Vercel addRandomSuffix: long alphanumeric token only (no '-' or '_' inside).
_VERCEL_RANDOM_SUFFIX = re.compile(r"-[A-Za-z0-9]{20,}(?=\.gcode\.3mf$)")
_LIST_PAGE_CAP = 10


_CHUNK = 5 * 1024 * 1024
_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=120.0, pool=10.0)
def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Shared with the offline backfill so both agree on a student's inbox folder.
_sanitize = sanitize_name


def blob_identity(blob: dict) -> str:
    """Stable key for dedupe: prefer the blob URL, else pathname + list metadata."""
    url = blob.get("url")
    if url:
        return f"url:{url}"
    pathname = blob.get("pathname", "")
    uploaded = blob.get("uploadedAt") or ""
    etag = blob.get("etag") or ""
    if uploaded or etag:
        return f"path:{pathname}|{uploaded}|{etag}"
    return f"path:{pathname}"


def _strip_vercel_random_suffix(filename: str) -> str:
    return _VERCEL_RANDOM_SUFFIX.sub("", filename)


def _normalize_gcode_name(name: str) -> str:
    """Force a .gcode.3mf extension to match the printer's native format."""
    stem = name
    for ext in (".gcode.3mf", ".3mf.gcode", ".3mf", ".gcode"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    return f"{stem}.gcode.3mf"


class FileWatcher:
    """
    Polls Vercel Blob for new student submissions and uploads them to printers.

    Parameters
    ----------
    blob_token    : Vercel Blob read/write token.
    get_monitors  : Callable returning the live list of PrinterMonitor instances.
    base_dir      : Directory to use for the local incoming/ staging folder.
    inbox_dir     : Root of the organized inbox where finished submissions are
                    archived, one subfolder per sanitized student name. Defaults
                    to ``base_dir / "BambuSubmissions"`` when not provided.
    poll_interval : Seconds between fallback polls. ``0`` (default) disables
                    continuous polling — processing is webhook-driven, with a
                    single catch-up ``list`` on startup. Set to e.g. ``1800``
                    (30 min) to enable a rare safety-net poll. Keep it rare:
                    each poll is one advanced Blob operation, and the Hobby plan
                    allows only 2,000/month.
    """

    def __init__(
        self,
        blob_token: str,
        get_monitors: Callable[[], Iterable[PrinterMonitor]],
        base_dir: Path,
        inbox_dir: Optional[Path] = None,
        poll_interval: float = 0.0,
        delete_blob_safely_hook: Optional[Callable[[str, dict], None]] = None,
        archive_disk_warn_bytes: int = gcode_archive.DEFAULT_ARCHIVE_DISK_WARN_BYTES,
        archive_min_free_bytes: int = gcode_archive.DEFAULT_ARCHIVE_MIN_FREE_BYTES,
        on_poll: Optional[Callable[[], None]] = None,
    ) -> None:
        self._token = blob_token
        self._delete_blob_safely_hook = delete_blob_safely_hook
        self._get_monitors = get_monitors
        self._poll_interval = float(poll_interval or 0.0)
        self._on_poll = on_poll
        self._archive_disk_warn_bytes = int(archive_disk_warn_bytes)
        self._archive_min_free_bytes = int(archive_min_free_bytes)
        self._incoming = base_dir / "incoming"
        self._inbox = Path(inbox_dir) if inbox_dir else base_dir / "BambuSubmissions"
        self._incoming.mkdir(parents=True, exist_ok=True)
        self._inbox.mkdir(parents=True, exist_ok=True)
        self._blob_client = BlobClient(blob_token)

        # Webhook-driven queue: items are blob dicts with at least {pathname, url}.
        self._queue: queue.Queue[Optional[dict]] = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        # Catch up on anything uploaded while the station was offline (or whose
        # webhook was missed). This is the only `list` we do at startup.
        try:
            listed = self._list_pending_blobs()
            try:
                self._retry_pending_deletes(listed.blobs, list_complete=listed.complete)
            except Exception as retry_exc:
                log.exception("FileWatcher blob delete retry failed: %s", retry_exc)
            for blob in listed.blobs:
                if self._already_processed(blob):
                    continue
                self._queue.put(blob)
            if listed.blobs:
                log.info("FileWatcher: %d pending blob(s) on startup.", len(listed.blobs))
        except Exception as exc:  # don't let startup catch-up kill the watcher
            log.exception("FileWatcher startup catch-up failed: %s", exc)
        try:
            gcode_archive.catch_up(
                self._inbox,
                warn_bytes=self._archive_disk_warn_bytes,
                min_free_bytes=self._archive_min_free_bytes,
            )
        except Exception as exc:
            log.exception("FileWatcher G-code archive catch-up failed: %s", exc)
        self._thread = threading.Thread(
            target=self._run, name="file-watcher", daemon=True
        )
        self._thread.start()
        log.info(
            "FileWatcher started (webhook-driven; fallback poll every %.0fs)",
            self._poll_interval,
        )

    def enqueue_blob(self, blob: dict) -> None:
        """Enqueue a blob for processing. Called by the /api/blob-webhook handler."""
        self._queue.put(blob)
        log.info("FileWatcher: enqueued blob %s", mask_pathname(blob.get("pathname", "")))

    def stop(self) -> None:
        self._stop_event.set()
        self._queue.put(None)  # unblock the queue getter
        if self._thread:
            self._thread.join(timeout=5.0)
        log.info("FileWatcher stopped.")

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def _run(self) -> None:
        # Webhook-driven: block on the queue, processing blobs as they arrive.
        # Optionally do a rare fallback `list` poll to catch anything missed by
        # webhooks (e.g. tunnel blips). The fallback interval is a safety net,
        # not the primary mechanism — keep it rare on the Hobby plan.
        next_poll = time.monotonic() + self._poll_interval if self._poll_interval else None
        while not self._stop_event.is_set():
            timeout = None
            if next_poll is not None:
                timeout = max(0.0, next_poll - time.monotonic())
            try:
                blob = self._queue.get(timeout=timeout)
            except queue.Empty:
                blob = None

            if blob is not None:
                try:
                    self._process_blob(blob)
                except Exception as exc:  # never let the loop die
                    log.exception("Failed to process blob %s: %s", blob.get("pathname"), exc)

            if next_poll is not None and time.monotonic() >= next_poll:
                try:
                    self._fallback_poll()
                except Exception as exc:
                    log.exception("FileWatcher fallback poll failed: %s", exc)
                if self._on_poll is not None:
                    try:
                        self._on_poll()
                    except Exception as exc:
                        log.exception("FileWatcher poll hook failed: %s", exc)
                next_poll = time.monotonic() + self._poll_interval

    def _fallback_poll(self) -> None:
        """Rare safety-net list. Enqueues any pending blobs not already handled."""
        listed = self._list_pending_blobs()
        try:
            self._retry_pending_deletes(listed.blobs, list_complete=listed.complete)
        except Exception as retry_exc:
            log.exception("FileWatcher blob delete retry failed: %s", retry_exc)
        if not listed.blobs:
            return
        log.info("FileWatcher fallback: %d pending blob(s).", len(listed.blobs))
        for blob in listed.blobs:
            if self._stop_event.is_set():
                return
            if self._already_processed(blob):
                continue
            self._queue.put(blob)

    # ------------------------------------------------------------------
    # Vercel Blob REST API
    # ------------------------------------------------------------------

    def _blob_auth_headers(self, *, json_body: bool = False) -> dict[str, str]:
        return blob_auth_headers(self._token, json_body=json_body)

    def _list_pending_blobs(self) -> BlobListResult:
        """List blobs under the 'incoming/' prefix via the Vercel Blob REST API."""
        return self._blob_client.list_incoming(max_pages=_LIST_PAGE_CAP)

    def _download_blob(self, blob: dict, dest: Path) -> None:
        # Private Blob store: the plain `url` is not fetchable without auth, and
        # signed `downloadUrl`s expire (≤7 days). Send the Bearer token on every
        # GET so both the signed `downloadUrl` (header is harmless) and the plain
        # `url` fallback work for private stores. Mirrors the auth already used
        # by `_list_pending_blobs` and `_delete_blob`.
        url = blob.get("downloadUrl") or blob.get("url")
        if not url:
            raise printer_uploader.UploadError("blob has no download url")
        if not is_allowed_blob_url(url):
            raise printer_uploader.UploadError("blob download url is not an allowed Vercel Blob URL")
        headers = self._blob_auth_headers()
        with httpx.Client(timeout=_TIMEOUT) as client:
            with client.stream("GET", url, headers=headers) as resp:
                resp.raise_for_status()
                with dest.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=_CHUNK):
                        fh.write(chunk)

    def _delete_blob(self, blob: dict) -> bool:
        """Delete the blob from Vercel. Returns True only if it is confirmed gone."""
        return self._blob_client.delete_blob(blob)

    def _retry_pending_deletes(self, listed_blobs: list[dict], *, list_complete: bool) -> None:
        """Retry blob deletes for archived uploads that still show blob_deleted=0."""
        if not list_complete:
            log.info("Blob delete retry skipped: blob list was incomplete or failed")
            return
        listed_urls = {b["url"] for b in listed_blobs if b.get("url")}
        for row in db.list_uploads_needing_blob_delete():
            if self._stop_event.is_set():
                return
            upload_id = row["upload_id"]
            try:
                outcome = self._retry_one_pending_delete(row, listed_urls)
            except Exception as exc:  # noqa: BLE001 — one row must not abort the pass
                log.warning("Blob delete retry failed for upload %s: %s", upload_id, exc)
                continue
            if outcome is not None:
                db.set_blob_deleted(upload_id, outcome)

    def _retry_one_pending_delete(
        self, row: sqlite3.Row, listed_urls: set[str]
    ) -> Optional[bool]:
        """Return True/False to set blob_deleted, or None if unchanged."""
        upload_id = row["upload_id"]
        blob_url = row["blob_url"]
        archive_rel = row["archive_path"]
        if not blob_url:
            return None
        if blob_url not in listed_urls:
            log.info(
                "Blob delete retry: upload %s no longer listed; marking deleted.",
                upload_id,
            )
            return True
        if not archive_rel:
            log.warning("Blob delete retry: upload %s has no archive_path; skipping.", upload_id)
            return None
        ok, reason = verify_archived_upload(self._inbox, row)
        if not ok:
            log.warning(
                "Blob delete retry: upload %s not verified (%s); skipping.",
                upload_id,
                reason,
            )
            return None
        try:
            deleted = self._delete_blob({"url": blob_url})
        except Exception as exc:  # noqa: BLE001
            log.warning("Blob delete retry: delete failed for upload %s: %s", upload_id, exc)
            return False
        if deleted:
            log.info("Blob delete retry succeeded for upload %s", upload_id)
        return deleted

    def _delete_blob_safely(self, upload_id: str, blob: dict) -> None:
        """
        Delete the blob and record the outcome. NEVER raises: by now the file is
        safely archived, so a failed delete (network blip, HTTP error) only means
        the blob lingers until a later pass — it must not turn a good submission
        into a failed one.
        """
        if self._delete_blob_safely_hook is not None:
            try:
                self._delete_blob_safely_hook(upload_id, blob)
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "Blob delete hook failed for %s (non-fatal): %s",
                    mask_pathname(blob.get("pathname", "")),
                    exc,
                )
            return
        try:
            deleted = self._delete_blob(blob)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "Blob delete failed for %s (non-fatal): %s",
                mask_pathname(blob.get("pathname", "")),
                exc,
            )
            deleted = False
        db.set_blob_deleted(upload_id, deleted)

    # ------------------------------------------------------------------
    # Per-blob processing
    # ------------------------------------------------------------------

    def _process_blob(self, blob: dict) -> None:
        pathname: str = blob.get("pathname", "")
        blob_key = blob_identity(blob)

        # Skip if we've already handled this blob (it might still be listing
        # before the delete propagates).
        if self._already_processed(blob):
            return

        name, target_serial, original_filename = self._parse_pathname(pathname)
        log.info(
            "Processing blob %s: target=%s file=%s",
            mask_pathname(pathname),
            target_serial,
            original_filename,
        )

        renamed = _normalize_gcode_name(f"{name}_{original_filename}")
        local_path = self._incoming / f"{uuid.uuid4().hex}_{renamed}"

        upload_id = str(uuid.uuid4())
        received_at = _now()
        db.create_upload(
            upload_id=upload_id,
            blob_key=blob_key,
            student_name=name,
            original_filename=original_filename,
            renamed_filename=renamed,
            target_printer=target_serial,
            received_at=received_at,
            upload_status="pending",
            blob_url=blob.get("url"),
            label_token=blob.get("label_token"),
        )

        try:
            self._download_blob(blob, local_path)
            if not self._has_zip_signature(local_path):
                # Still archived: this is a warning, not a failure. Bambu Farm
                # Manager will reject the file ("file error") — see AGENTS.md.
                log.warning(
                    "%s is not a ZIP/3MF package (no 'PK' header): Bambu Farm Manager "
                    "will likely reject it. Archiving anyway.", renamed,
                )

            monitor = self._resolve_monitor(target_serial)
            printer_serial = monitor.serial if monitor else None
            printer_name = monitor.name if monitor else "(no available printer)"

            # Best-effort push to the printer's Files tab. This step is
            # deprecated in the decided workflow (the human uploads via BFM),
            # so a failure here must NOT block archiving or blob deletion —
            # the file landing in the inbox is the actual goal.
            if monitor is not None:
                try:
                    printer_uploader.upload_file(
                        printer_ip=monitor.hostname,
                        access_code=monitor._access_code,  # noqa: SLF001
                        local_path=local_path,
                        remote_filename=renamed,
                        auto_start=False,
                    )
                except Exception as push_exc:
                    log.warning(
                        "Printer push failed for %s (non-fatal; file still "
                        "archived to inbox): %s",
                        pathname, push_exc,
                    )
            else:
                log.warning(
                    "No available printer for target '%s' (non-fatal; file "
                    "still archived to inbox).",
                    target_serial,
                )

            # 1. Archive the local copy into the per-student inbox subfolder FIRST.
            #    Only once the file is safely on disk may the blob be deleted:
            #    the other order loses the submission if the archive step fails.
            student_folder = self._inbox / _sanitize(name)
            student_folder.mkdir(parents=True, exist_ok=True)
            archive = self._pick_archive_path(student_folder, renamed, local_path)
            local_path.replace(archive)
            archive_rel = f"{student_folder.name}/{archive.name}"
            log.info(
                "Archived %s (target %s) to %s",
                renamed,
                printer_name,
                mask_archive_rel(archive_rel),
            )
            file_sha256 = gcode_features.sha256_file(archive)
            file_size = archive.stat().st_size
            db.mark_uploaded(
                upload_id=upload_id,
                printer_serial=printer_serial,
                uploaded_at=_now(),
                status="done",
            )
            db.set_upload_archive(
                upload_id,
                archive_rel,
                file_sha256,
                file_size,
                renamed_filename=archive.name if archive.name != renamed else None,
            )
            try:
                gcode_archive.record_processed_upload(
                    self._inbox,
                    archive,
                    upload_id=upload_id,
                    file_sha256=file_sha256,
                    inbox_path=archive_rel,
                    archive_file_size=file_size,
                    archived_at=_now(),
                    warn_bytes=self._archive_disk_warn_bytes,
                    min_free_bytes=self._archive_min_free_bytes,
                )
            except Exception as archive_exc:  # noqa: BLE001 — inbox copy already landed
                log.warning(
                    "Research G-code archive failed for upload %s (non-fatal): %s",
                    upload_id,
                    archive_exc,
                )
            # 2. Delete the blob (non-fatal; the outcome is recorded so a blob that
            #    could not be deleted is not mistaken for a NEW upload later).
            self._delete_blob_safely(upload_id, blob)
            # 3. Research data: extract slicer settings + design family. Strictly
            #    non-fatal — the archive above already happened.
            self._record_features(upload_id, archive, file_sha256=file_sha256)

        except Exception as exc:
            log.error("Upload failed for %s: %s", pathname, exc)
            db.mark_uploaded(
                upload_id=upload_id,
                printer_serial=None,
                uploaded_at=_now(),
                status="failed",
                error_message=str(exc),
            )
            if local_path.exists():
                try:
                    local_path.unlink()
                except OSError:
                    pass
            # Blob is left in place for a future retry pass.

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _has_zip_signature(path: Path) -> bool:
        """A real .gcode.3mf is a ZIP package and starts with b'PK\\x03\\x04'."""
        try:
            with path.open("rb") as fh:
                return fh.read(4) == b"PK\x03\x04"
        except OSError:
            return False

    def _pick_archive_path(self, student_folder: Path, renamed: str, local_path: Path) -> Path:
        archive = student_folder / renamed
        if not archive.exists():
            return archive
        existing_sha = gcode_features.sha256_file(archive)
        new_sha = gcode_features.sha256_file(local_path)
        if existing_sha == new_sha:
            return archive
        stem = renamed[: -len(".gcode.3mf")] if renamed.lower().endswith(".gcode.3mf") else renamed
        return student_folder / f"{stem}_{new_sha[:8]}.gcode.3mf"

    @staticmethod
    def _record_features(
        upload_id: str, archive: Path, *, file_sha256: Optional[str] = None
    ) -> None:
        """
        Extract features from the archived file and attach them (plus a design
        family) to the upload row. Never raises: a file that cannot be parsed
        must not affect the submission pipeline. Identical files (same sha256)
        reuse the stored extraction.
        """
        try:
            sha256 = file_sha256 or gcode_features.sha256_file(archive)
            features = db.get_file_features(sha256)
            if features is None:
                try:
                    features = gcode_features.extract_features(archive)
                except gcode_features.FeatureError as exc:
                    log.warning("Feature extraction: %s is not a readable 3MF: %s", archive.name, exc)
                    features = gcode_features.failed_result(str(exc))
            db.record_upload_features(upload_id, sha256, features)
            if not features.get("is_sliced") and not features.get("error"):
                log.warning(
                    "%s contains no G-code (a plain .3mf model?): Bambu Farm Manager "
                    "will reject it. Upload %s is recorded as not sliced.", archive.name, upload_id,
                )
        except Exception as exc:  # noqa: BLE001 — see docstring
            log.warning("Feature extraction failed for upload %s (non-fatal): %s", upload_id, exc)

    @staticmethod
    def _parse_pathname(pathname: str) -> tuple[str, str, str]:
        """
        Decode 'incoming/<name>__<targetSerial>__<originalFilename>'.

        Missing parts fall back to sensible defaults.
        """
        body = pathname
        if body.startswith("incoming/"):
            body = body[len("incoming/"):]
        parts = body.split("__", 2)
        if len(parts) == 3:
            name, target, filename = parts
        elif len(parts) == 2:
            name, filename = parts
            target = "any"
        else:
            name = parts[0] if parts else "anon"
            target = "any"
            filename = "submission.gcode.3mf"
        filename = _strip_vercel_random_suffix(filename)
        # The pathname arrives from a public upload endpoint whose server-side
        # check only validates the extension, so never trust it: every part is
        # sanitized before it is used to build a file path.
        return (
            _sanitize(name or "anon"),
            _sanitize(target or "any"),
            _sanitize(filename or "submission.gcode.3mf"),
        )

    def _already_processed(self, blob: dict) -> bool:
        """
        Is this notification for a blob we have already handled?

        Identity is the blob URL (or pathname plus list metadata), not the
        pathname alone — students may re-upload the same logical filename.
        """
        blob_key = blob_identity(blob)
        row = db.latest_upload_for_blob(blob_key)
        if row is None:
            return False
        return row["upload_status"] in ("done", "uploading")

    def _resolve_monitor(self, target_serial: str) -> Optional[PrinterMonitor]:
        monitors = list(self._get_monitors())
        if not monitors:
            return None
        if target_serial and target_serial != "any":
            want = target_serial.strip().lower()
            for m in monitors:
                if m.serial == target_serial or printer_slug(m.name) == want:
                    return m
            # fall through to auto-pick if the requested one vanished
        # Auto-pick: prefer an idle/finished printer, else the first one.
        for m in monitors:
            snap = m.snapshot()
            state = (snap.get("state") or "").upper()
            if state in ("", "IDLE", "FINISH", "FAILED"):
                return m
        return monitors[0]


__all__ = ["BlobListResult", "FileWatcher", "blob_identity"]
