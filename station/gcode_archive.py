"""
gcode_archive.py — Research copies of every archived .gcode.3mf, keyed by SHA-256.

The student inbox keeps its existing layout so Bambu Farm Manager, matching, and
personal-print downloads stay unchanged. This module writes a second copy under
``<inbox>/_gcode#sha256/<file_sha256>.gcode.3mf``. Identical bytes share one file.
The folder name contains ``#``, which ``sanitize_name`` never keeps, so a student
folder cannot collide with it.

``job_id`` is unknown at upload time. The SQLite row is written with ``job_id``
NULL, then filled when a print job matches that upload.

Disk use is measured after each archive. Crossing a configured threshold logs a
warning and updates ``last_disk_status()`` for a later self-check. Archives are
never deleted.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Any, Optional

import database as db
from station import gcode_features

log = logging.getLogger(__name__)

RESEARCH_DIRNAME = "_gcode#sha256"
DEFAULT_ARCHIVE_DISK_WARN_BYTES = 20 * 1024 * 1024 * 1024
DEFAULT_ARCHIVE_MIN_FREE_BYTES = 5 * 1024 * 1024 * 1024

_last_disk_status: Optional[dict[str, Any]] = None


def research_relpath(file_sha256: str) -> str:
    sha = (file_sha256 or "").strip().lower()
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("file_sha256 must be 64 hex characters")
    return f"{RESEARCH_DIRNAME}/{sha}.gcode.3mf"


def research_abspath(inbox_dir: Path, file_sha256: str) -> Path:
    return Path(inbox_dir) / research_relpath(file_sha256)


def store_research_copy(inbox_dir: Path, source: Path, file_sha256: str) -> str:
    """Copy ``source`` to the SHA-256 research path. Idempotent. Never deletes."""
    dest = research_abspath(inbox_dir, file_sha256)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        existing = gcode_features.sha256_file(dest)
        if existing == file_sha256.lower():
            return research_relpath(file_sha256)
        source_sha = gcode_features.sha256_file(source)
        if source_sha == file_sha256.lower():
            log.warning(
                "Research archive %s hash mismatch; rewriting it from the inbox file.",
                dest.name,
            )
        else:
            log.warning(
                "Research archive %s hash mismatch and inbox file hash %s does not match; "
                "leaving the research file unchanged.",
                dest.name,
                source_sha[:12],
            )
            return research_relpath(file_sha256)
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        shutil.copy2(source, tmp)
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    copied = gcode_features.sha256_file(dest)
    if copied != file_sha256.lower():
        raise OSError("research archive hash mismatch after copy")
    return research_relpath(file_sha256)


def directory_bytes(root: Path) -> int:
    total = 0
    if not root.exists():
        return 0
    for path in root.rglob("*"):
        if path.is_file():
            try:
                total += path.stat().st_size
            except OSError:
                continue
    return total


def measure_disk(
    inbox_dir: Path,
    *,
    warn_bytes: int = DEFAULT_ARCHIVE_DISK_WARN_BYTES,
    min_free_bytes: int = DEFAULT_ARCHIVE_MIN_FREE_BYTES,
) -> dict[str, Any]:
    root = Path(inbox_dir)
    used = directory_bytes(root)
    try:
        usage = shutil.disk_usage(root if root.exists() else root.parent)
        free = int(usage.free)
        total = int(usage.total)
    except OSError:
        free = -1
        total = -1
    over_used = used >= int(warn_bytes)
    over_free = free >= 0 and free <= int(min_free_bytes)
    return {
        "inbox_dir": str(root),
        "used_bytes": used,
        "free_bytes": free,
        "total_bytes": total,
        "warn_bytes": int(warn_bytes),
        "min_free_bytes": int(min_free_bytes),
        "over_threshold": bool(over_used or over_free),
        "over_used": over_used,
        "over_free": over_free,
    }


def check_disk(
    inbox_dir: Path,
    *,
    warn_bytes: int = DEFAULT_ARCHIVE_DISK_WARN_BYTES,
    min_free_bytes: int = DEFAULT_ARCHIVE_MIN_FREE_BYTES,
) -> dict[str, Any]:
    """Measure archive disk use, log a warning at the threshold, never delete."""
    global _last_disk_status
    status = measure_disk(inbox_dir, warn_bytes=warn_bytes, min_free_bytes=min_free_bytes)
    _last_disk_status = status
    if status["over_threshold"]:
        log.warning(
            "Archive disk threshold reached: used_bytes=%s warn_bytes=%s "
            "free_bytes=%s min_free_bytes=%s. Archives were not deleted.",
            status["used_bytes"],
            status["warn_bytes"],
            status["free_bytes"],
            status["min_free_bytes"],
        )
    return status


def record_processed_upload(
    inbox_dir: Path,
    source: Path,
    *,
    upload_id: str,
    file_sha256: str,
    inbox_path: str,
    archive_file_size: int,
    archived_at: str,
    warn_bytes: int = DEFAULT_ARCHIVE_DISK_WARN_BYTES,
    min_free_bytes: int = DEFAULT_ARCHIVE_MIN_FREE_BYTES,
) -> str:
    """Store the research copy, write the DB row, then check disk use."""
    rel = store_research_copy(inbox_dir, source, file_sha256)
    db.record_gcode_archive(
        upload_id,
        file_sha256,
        rel,
        archive_file_size,
        archived_at,
        inbox_path=inbox_path,
    )
    check_disk(inbox_dir, warn_bytes=warn_bytes, min_free_bytes=min_free_bytes)
    return rel


def catch_up(
    inbox_dir: Path,
    *,
    warn_bytes: int = DEFAULT_ARCHIVE_DISK_WARN_BYTES,
    min_free_bytes: int = DEFAULT_ARCHIVE_MIN_FREE_BYTES,
) -> None:
    """Fill missing research copies and job links from existing inbox files.

    Safe to rerun. Never deletes an archive.
    """
    root = Path(inbox_dir)
    for row in db.list_done_uploads_for_gcode_catch_up():
        inbox_rel = row["archive_path"]
        sha = row["file_sha256"]
        if not inbox_rel or not sha:
            continue
        source = root / str(inbox_rel)
        if not source.is_file():
            continue
        try:
            actual = gcode_features.sha256_file(source)
            if actual != str(sha):
                log.warning(
                    "Catch-up skipped upload %s: inbox hash does not match file_sha256.",
                    row["upload_id"],
                )
                continue
            size = int(row["archive_file_size"] or source.stat().st_size)
            archived_at = str(row["received_at"] or "")
            record_processed_upload(
                root,
                source,
                upload_id=str(row["upload_id"]),
                file_sha256=str(sha),
                inbox_path=str(inbox_rel),
                archive_file_size=size,
                archived_at=archived_at or "",
                warn_bytes=warn_bytes,
                min_free_bytes=min_free_bytes,
            )
        except Exception as exc:  # noqa: BLE001 — one file must not abort catch-up
            log.warning("G-code archive catch-up failed for upload %s: %s", row["upload_id"], exc)
    for job_id in db.list_job_ids_without_gcode_archive():
        try:
            db.link_job_gcode_archive(job_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("G-code archive job link failed for %s: %s", job_id, exc)
    check_disk(root, warn_bytes=warn_bytes, min_free_bytes=min_free_bytes)


def last_disk_status() -> Optional[dict[str, Any]]:
    """Latest disk measurement, or None if no check has run in this process."""
    return _last_disk_status


def reset_disk_status() -> None:
    """Clear the in-process snapshot. Tests use this; production does not."""
    global _last_disk_status
    _last_disk_status = None


__all__ = [
    "DEFAULT_ARCHIVE_DISK_WARN_BYTES",
    "DEFAULT_ARCHIVE_MIN_FREE_BYTES",
    "RESEARCH_DIRNAME",
    "catch_up",
    "check_disk",
    "directory_bytes",
    "record_processed_upload",
    "last_disk_status",
    "measure_disk",
    "research_abspath",
    "research_relpath",
    "reset_disk_status",
    "store_research_copy",
]
