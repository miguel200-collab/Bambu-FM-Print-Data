"""
blob_cleanup.py — Safe Vercel Blob cleanup for blobs still under ``incoming/``.

Lists every blob in the store, classifies it into buckets, and (with ``--apply``)
deletes only blobs that pass archive verification. Never deletes unverified files.

    python -m analysis.blob_cleanup              # dry-run (default)
    python -m analysis.blob_cleanup --apply      # delete READY_TO_DELETE only
    python -m analysis.blob_cleanup --apply --limit 5

NEEDS_ARCHIVE with ``--apply`` runs the same ``FileWatcher._process_blob`` path the
station uses (download → inbox archive → hash → blob delete), with no printer
available so printer push is skipped (non-fatal). The daemon does not need to be
running; config comes from ``config.json`` like ``main.py``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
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


def mask_pathname(pathname: str) -> str:
    """Mask the student NetID segment in ``incoming/<netid>__...``."""
    if not pathname.startswith("incoming/"):
        return pathname
    body = pathname[len("incoming/") :]
    parts = body.split("__", 2)
    if parts:
        parts[0] = "***"
    return "incoming/" + "__".join(parts)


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


def _blob_size_bytes(blob: dict) -> int:
    raw = blob.get("size")
    if raw is None:
        return 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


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
    """
    Return (bucket, upload_id for done row if any, verify_reason).
    """
    key = blob_identity(blob)
    done = db.done_upload_for_blob_key(key)
    latest = db.latest_upload_row_for_blob_key(key)
    age = blob_age_days(blob, now, row=latest)
    blob_size = _blob_size_bytes(blob) or None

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


def apply_ready_deletes(
    client: BlobClient,
    inbox_dir: Path,
    entries: list[BlobEntry],
    *,
    limit: Optional[int],
) -> list[str]:
    """Delete verified blobs only. Returns list of error messages."""
    errors: list[str] = []
    count = 0
    for entry in entries:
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
            blob_byte_size=_blob_size_bytes(blob) or None,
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


def apply_needs_archive(
    token: str,
    base_dir: Path,
    inbox_dir: Path,
    entries: list[BlobEntry],
    *,
    limit: Optional[int],
) -> list[str]:
    """Process blobs through FileWatcher (archive path). Returns error messages."""
    errors: list[str] = []
    watcher = FileWatcher(
        blob_token=token,
        get_monitors=lambda: (),
        base_dir=base_dir,
        inbox_dir=inbox_dir,
        poll_interval=0.0,
    )
    count = 0
    for entry in entries:
        if limit is not None and count >= limit:
            break
        pathname = entry.blob.get("pathname", "?")
        try:
            log.info("Blob cleanup archiving %s via FileWatcher", mask_pathname(pathname))
            watcher._process_blob(entry.blob)  # noqa: SLF001 — intentional reuse
            row = db.latest_upload_row_for_blob_key(blob_identity(entry.blob))
            if row is None or row["upload_status"] != "done":
                msg = f"archive pass did not finish: {mask_pathname(pathname)}"
                log.error(msg)
                errors.append(msg)
            else:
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
    blobs = blob_client.list_incoming()
    plan = build_plan(blobs, inbox_dir, min_age_days=min_age_days, now=now)

    if not apply:
        print_report(plan)
        return 0

    errors: list[str] = []
    ready = plan.by_bucket(READY_TO_DELETE)
    needs = plan.by_bucket(NEEDS_ARCHIVE)
    log.info(
        "Blob cleanup --apply: %d ready to delete, %d need archive",
        len(ready),
        len(needs),
    )
    errors.extend(apply_ready_deletes(blob_client, inbox_dir, ready, limit=limit))
    errors.extend(
        apply_needs_archive(token, base_dir, inbox_dir, needs, limit=limit)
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
        help="delete READY_TO_DELETE blobs and archive NEEDS_ARCHIVE (default: dry-run)",
    )
    parser.add_argument(
        "--min-age-days",
        type=float,
        default=7.0,
        help="age before STUCK_ORPHAN classification (default: 7)",
    )
    parser.add_argument("--limit", type=int, default=None, help="max --apply actions per category")
    args = parser.parse_args(argv)

    _configure_logging()
    try:
        return run_cleanup(
            config_path=args.config,
            db_path=args.db,
            apply=args.apply,
            min_age_days=args.min_age_days,
            limit=args.limit,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())