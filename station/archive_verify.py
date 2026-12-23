"""Verify a done upload row matches an on-disk inbox archive before Blob delete."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from station import gcode_features

# sqlite3.Row or any mapping with these keys
ArchiveRow = Any


def verify_archived_upload(
    inbox_root: Path,
    row: ArchiveRow,
    *,
    blob_byte_size: Optional[int] = None,
) -> tuple[bool, str]:
    """
    Return (True, "") when the upload row's archive is present and matches.

    ``blob_byte_size`` is the size reported by Vercel Blob list for this object;
    when provided it must equal the on-disk archive size.
    """
    archive_rel = row["archive_path"]
    expected_sha = row["file_sha256"]
    if not archive_rel:
        return False, "missing archive_path"
    if not expected_sha:
        return False, "missing file_sha256"
    archive = inbox_root / archive_rel
    if not archive.is_file():
        return False, "archive file missing"
    try:
        archive.resolve().relative_to(inbox_root.resolve())
    except ValueError:
        return False, "archive_path escapes inbox_dir"
    on_disk_size = archive.stat().st_size
    stored_size = row["archive_size"] if "archive_size" in row.keys() else None
    if stored_size is not None and int(stored_size) != on_disk_size:
        return False, "archive_size mismatch"
    if blob_byte_size is not None and int(blob_byte_size) != on_disk_size:
        return False, "blob size mismatch"
    actual_sha = gcode_features.sha256_file(archive)
    if actual_sha != expected_sha:
        return False, "sha256 mismatch"
    return True, ""


__all__ = ["verify_archived_upload"]