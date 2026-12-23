"""
blob_cleanup.py — Safe Vercel Blob cleanup for blobs still under ``incoming/``.

Lists every blob in the store, classifies it into buckets, and optionally acts
on them. Never deletes unverified files.

    python -m analysis.blob_cleanup              # dry-run (default)
    python -m analysis.blob_cleanup --apply      # delete READY_TO_DELETE only
    python -m analysis.blob_cleanup --apply --limit 5
    python -m analysis.blob_cleanup --archive-missing   # download/archive NEEDS_ARCHIVE
                                                          # (deletes only after verify)

``--apply`` never archives or deletes NEEDS_ARCHIVE blobs. Use ``--archive-missing``
for that path; blob delete there runs only when ``verify_archived_upload`` passes
(blob size, ``archive_file_size``, on-disk size, sha256).
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_REPO_DIR = Path(__file__).resolve().parent.parent
if str(_REPO_DIR) not in sys.path:
    sys.path.insert(0, str(_REPO_DIR))

import database as db  # noqa: E402
from station.archive_verify import verify_archived_upload  # noqa: E402
from station.blob_client import BlobClient  # noqa: E402
from station.file_watcher import FileWatcher, blob_identity  # noqa: E402
from station.path_mask import mask_pathname  # noqa: E402

log = logging.getLogger("analysis.blob_cleanup")

READY_TO_DELETE = "READY_TO_DELETE"
NEEDS_ARCHIVE = "NEEDS_ARCHIVE"
STUCK_ORPHAN = "STUCK_ORPHAN"
_ALL_BUCKETS = (READY_TO_DELETE, NEEDS_ARCHIVE, STUCK_ORPHAN)


@dataclass
class BlobEntry:
    blob: dict
    bucket: str
    age_days: float
    size_bytes: int
    upload_id: Optional[str] = None
    verify_reason: str = ""


@dataclass
class CleanupPlan:
    entries: list[BlobEntry] = field(default_factory=list)

    def by_bucket(self, name: str) -> list[BlobEntry]:
        return [e for e in self.entries if e.bucket == name]

    def total_bytes(self, name: str) -> int:
        return sum(e.size_bytes for e in self.by_bucket(name))


def _load_web_config(config_path: Path) -> dict:
    if not config_path.is_file():
        raise FileNotFoundError(f"config.json not found at {config_path}")
    data = json.loads(config_path.read_text(encoding="utf-8"))
    web = data.get("web") or {}
    if not web.get("blob_token"):
        raise ValueError("config.json has no web.blob_token")
    if not web.get("inbox_dir"):
        raise ValueError("config.json has no web.inbox_dir")
    return web


def _parse_ts(value: str) -> Optional[datetime]:
    try:
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def _optional_blob_size(blob: dict) -> Optional[int]:
    if "size" not in blob:
        return None
    try:
        return int(blob["size"])
    except (TypeError, ValueError):
        return None


def _blob_size_bytes(blob: dict) -> int:
    size = _optional_blob_size(blob)
    return size if size is not None else 0


def blob_age_days(blob: dict, now: datetime, *, row: Optional[sqlite3.Row] = None) -> float:
    ts = _parse_ts(str(blob.get("uploadedAt") or ""))
    if ts is None and row is not None:
        ts = _parse_ts(str(row["received_at"] or ""))
    if ts is None:
        return 0.0
    return max(0.0, (now - ts).total_seconds() / 86400.0)


def classify_blob(
    blob: dict,
    inbox_dir: Path,
    *,
    min_age_days: float,
    now: datetime,
) -> tuple[str, Optional[str], str]:
    """Return (bucket, upload_id for done row if any, verify_reason)."""
    key = blob_identity(blob)
    done = db.done_upload_for_blob_key(key)
    latest = db.latest_upload_row_for_blob_key(key)
    age = blob_age_days(blob, now, row=latest)
    blob_size = _optional_blob_size(blob)

    verify_ok = False
    verify_reason = "no done upload row"
    upload_id: Optional[str] = None
    if done is not None:
        upload_id = done["upload_id"]
        verify_ok, verify_reason = verify_archived_upload(
            inbox_dir, done, blob_byte_size=blob_size
        )
        if verify_ok:
            return READY_TO_DELETE, upload_id, ""

    unverifiable = not verify_ok
    failed = latest is not None and latest["upload_status"] == "failed"
    if age >= min_age_days and (failed or unverifiable):
        return STUCK_ORPHAN, upload_id, verify_reason
    return NEEDS_ARCHIVE, upload_id, verify_reason


def blocked_done_without_valid_archive(blob: dict, inbox_dir: Path) -> Optional[str]:
    """If a done row exists but fails verification, return the reason (re-archive blocked)."""
    done = db.done_upload_for_blob_key(blob_identity(blob))
    if done is None:
        return None
    ok, reason = verify_archived_upload(
        inbox_dir, done, blob_byte_size=_optional_blob_size(blob)
    )
    if ok:
        return None
    return reason


def build_plan(
    blobs: list[dict],
    inbox_dir: Path,
    *,
    min_age_days: float,
    now: Optional[datetime] = None,
) -> CleanupPlan:
    now = now or datetime.now(timezone.utc)
    plan = CleanupPlan()
    for blob in blobs:
        bucket, upload_id, reason = classify_blob(
            blob, inbox_dir, min_age_days=min_age_days, now=now
        )
        plan.entries.append(
            BlobEntry(
                blob=blob,
                bucket=bucket,
                age_days=blob_age_days(
                    blob,
                    now,
                    row=db.latest_upload_row_for_blob_key(blob_identity(blob)),
                ),
                size_bytes=_blob_size_bytes(blob),
                upload_id=upload_id,
                verify_reason=reason,
            )
        )
    return plan


def _mb(n_bytes: int) -> float:
    return n_bytes / (1024.0 * 1024.0)


def print_report(plan: CleanupPlan) -> None:
    total_bytes = sum(e.size_bytes for e in plan.entries)
    print(f"Blob cleanup dry-run: {len(plan.entries)} blob(s), {_mb(total_bytes):.2f} MB total")
    for bucket in _ALL_BUCKETS:
        items = plan.by_bucket(bucket)
        print(f"  {bucket}: {len(items)} blob(s), {_mb(plan.total_bytes(bucket)):.2f} MB")
    for entry in plan.entries:
        pathname = mask_pathname(entry.blob.get("pathname", "?"))
        print(
            f"  [{entry.bucket}] {pathname}  "
            f"{entry.size_bytes} B  age={entry.age_days:.1f}d"
            + (f"  ({entry.verify_reason})" if entry.verify_reason else "")
        )


def make_verified_blob_delete(
    client: BlobClient,
    inbox_dir: Path,
) -> Callable[[str, dict], None]:
    """Delete hook for archive-missing: only when ``verify_archived_upload`` passes."""

    def hook(_upload_id: str, blob: dict) -> None:
        done = db.done_upload_for_blob_key(blob_identity(blob))
        if done is None:
            return
        ok, reason = verify_archived_upload(
            inbox_dir, done, blob_byte_size=_optional_blob_size(blob)
        )
        if not ok:
            log.error(
                "archive-missing: skip delete for %s (%s)",
                mask_pathname(blob.get("pathname", "")),
                reason,
            )
            return
        if client.delete_blob(blob):
            db.set_blob_deleted(done["upload_id"], True)

    return hook


def apply_ready_deletes(
    client: BlobClient,
    inbox_dir: Path,
    entries: list[BlobEntry],
    *,
    limit: Optional[int],
) -> list[str]:
    """Delete verified READY_TO_DELETE blobs only."""
    errors: list[str] = []
    count = 0
    for entry in entries:
        if entry.bucket != READY_TO_DELETE:
            msg = (
                f"refusing delete for {mask_pathname(entry.blob.get('pathname', '?'))}: "
                f"bucket is {entry.bucket}"
            )
            log.error(msg)
            errors.append(msg)
            continue
        if limit is not None and count >= limit:
            break
        blob = entry.blob
        key = blob_identity(blob)
        done = db.done_upload_for_blob_key(key)
        if done is None:
            msg = f"skip delete {mask_pathname(blob.get('pathname', '?'))}: no done row"
            log.error(msg)
            errors.append(msg)
            continue
        ok, reason = verify_archived_upload(
            inbox_dir,
            done,
            blob_byte_size=_optional_blob_size(blob),
        )
        if not ok:
            msg = (
                f"skip delete {mask_pathname(blob.get('pathname', '?'))}: "
                f"re-verify failed ({reason})"
            )
            log.error(msg)
            errors.append(msg)
            continue
        if client.delete_blob(blob):
            log.info(
                "Blob cleanup deleted %s for upload %s",
                mask_pathname(blob.get("pathname", "")),
                done["upload_id"],
            )
            db.set_blob_deleted(done["upload_id"], True)
            count += 1
        else:
            msg = f"delete failed for {mask_pathname(blob.get('pathname', '?'))}"
            log.error(msg)
            errors.append(msg)
    return errors


def apply_archive_missing(
    token: str,
    base_dir: Path,
    inbox_dir: Path,
    client: BlobClient,
    entries: list[BlobEntry],
    *,
    limit: Optional[int],
) -> list[str]:
    """Archive NEEDS_ARCHIVE blobs; delete only when post-archive verify passes."""
    errors: list[str] = []
    delete_hook = make_verified_blob_delete(client, inbox_dir)
    watcher = FileWatcher(
        blob_token=token,
        get_monitors=lambda: (),
        base_dir=base_dir,
        inbox_dir=inbox_dir,
        poll_interval=0.0,
        delete_blob_safely_hook=delete_hook,
    )
    count = 0
    for entry in entries:
        if entry.bucket != NEEDS_ARCHIVE:
            continue
        if limit is not None and count >= limit:
            break
        blob = entry.blob
        pathname = blob.get("pathname", "?")
        blocked = blocked_done_without_valid_archive(blob, inbox_dir)
        if blocked:
            msg = (
                f"needs review {mask_pathname(pathname)}: done upload but archive invalid "
                f"({blocked})"
            )
            log.error(msg)
            errors.append(msg)
            continue
        try:
            log.info("Blob cleanup archive-missing %s", mask_pathname(pathname))
            watcher._process_blob(blob)  # noqa: SLF001
            done = db.done_upload_for_blob_key(blob_identity(blob))
            if done is None:
                msg = f"archive pass did not finish: {mask_pathname(pathname)}"
                log.error(msg)
                errors.append(msg)
                continue
            ok, reason = verify_archived_upload(
                inbox_dir, done, blob_byte_size=_optional_blob_size(blob)
            )
            if not ok:
                msg = (
                    f"needs review {mask_pathname(pathname)}: archive invalid after "
                    f"download ({reason})"
                )
                log.error(msg)
                errors.append(msg)
                continue
            count += 1
        except Exception as exc:  # noqa: BLE001
            msg = f"archive failed for {mask_pathname(pathname)}: {exc}"
            log.exception(msg)
            errors.append(msg)
    return errors


def run_cleanup(
    *,
    config_path: Path,
    db_path: Optional[Path],
    apply: bool,
    archive_missing: bool,
    min_age_days: float,
    limit: Optional[int],
    client: Optional[BlobClient] = None,
    now: Optional[datetime] = None,
) -> int:
    web = _load_web_config(config_path)
    if db_path is not None:
        db.DB_PATH = db_path
    db.init_db()

    token = web["blob_token"]
    inbox_dir = Path(web["inbox_dir"])
    base_dir = config_path.parent

    blob_client = client or BlobClient(token)
    listed = blob_client.list_incoming()
    plan = build_plan(listed.blobs, inbox_dir, min_age_days=min_age_days, now=now)
    list_incomplete = not listed.complete

    if list_incomplete:
        print(
            "INCOMPLETE LIST: Blob list was truncated or failed; "
            "results may omit blobs and no destructive actions will run.",
            file=sys.stderr,
        )

    if not apply and not archive_missing:
        print_report(plan)
        return 1 if list_incomplete else 0

    if list_incomplete:
        return 1

    errors: list[str] = []
    if apply:
        ready = plan.by_bucket(READY_TO_DELETE)
        log.info("Blob cleanup --apply: %d ready to delete", len(ready))
        errors.extend(apply_ready_deletes(blob_client, inbox_dir, ready, limit=limit))
    if archive_missing:
        needs = plan.by_bucket(NEEDS_ARCHIVE)
        log.info("Blob cleanup --archive-missing: %d need archive", len(needs))
        errors.extend(
            apply_archive_missing(
                token, base_dir, inbox_dir, blob_client, needs, limit=limit
            )
        )
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    return 0


def _configure_logging() -> None:
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=fmt)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Safe Vercel Blob cleanup for incoming/")
    parser.add_argument(
        "--config",
        type=Path,
        default=_REPO_DIR / "config.json",
        help="station config.json (default: repo root)",
    )
    parser.add_argument("--db", type=Path, default=None, help="SQLite path (default: print_dataset.db)")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="delete READY_TO_DELETE blobs only (default: dry-run)",
    )
    parser.add_argument(
        "--archive-missing",
        action="store_true",
        help="download/archive NEEDS_ARCHIVE blobs (verified delete only; not implied by --apply)",
    )
    parser.add_argument(
        "--min-age-days",
        type=float,
        default=7.0,
        help="age before STUCK_ORPHAN classification (default: 7)",
    )
    parser.add_argument("--limit", type=int, default=None, help="max actions per --apply / --archive-missing")
    args = parser.parse_args(argv)

    _configure_logging()
    try:
        return run_cleanup(
            config_path=args.config,
            db_path=args.db,
            apply=args.apply,
            archive_missing=args.archive_missing,
            min_age_days=args.min_age_days,
            limit=args.limit,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())