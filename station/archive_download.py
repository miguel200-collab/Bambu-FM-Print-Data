"""
archive_download.py — Short-lived signed URLs that serve one archived submission file.

Paths come only from SQLite (archive_path on the matched upload). The resolved path
must stay under inbox_dir/<netid>/.
"""

from __future__ import annotations

import base64
import hmac
import json
import logging
import re
from pathlib import Path
from typing import Any, Optional

from station.matching import normalize_netid

log = logging.getLogger(__name__)

_JOB_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

DOWNLOAD_PURPOSE = b"makerlab-archive-download-v1"


def download_signing_key(webhook_secret: str) -> bytes:
    return hmac.new(webhook_secret.encode("utf-8"), DOWNLOAD_PURPOSE, "sha256").digest()


def sign_download_token(
    *,
    signing_key: bytes,
    job_id: str,
    netid: str,
    exp: int,
) -> str:
    if not _JOB_ID_RE.match(job_id):
        raise ValueError("invalid job id")
    key = normalize_netid(netid)
    if not key:
        raise ValueError("invalid netid")
    payload = base64.urlsafe_b64encode(
        json.dumps({"j": job_id, "n": key, "exp": exp, "v": 1}, separators=(",", ":")).encode(),
    ).decode().rstrip("=")
    sig = hmac.new(signing_key, payload.encode("ascii"), "sha256").digest()
    return f"{payload}.{base64.urlsafe_b64encode(sig).decode().rstrip('=')}"


def verify_download_token(
    token: str,
    signing_key: bytes,
    now: int,
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    if not token or len(token) > 4096:
        return None, "malformed"
    parts = token.split(".", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None, "malformed"
    payload_b64, sig_b64 = parts
    expected = hmac.new(signing_key, payload_b64.encode("ascii"), "sha256").digest()
    try:
        given = base64.urlsafe_b64decode(sig_b64 + "=" * (-len(sig_b64) % 4))
    except (ValueError, TypeError):
        return None, "malformed"
    if len(given) != len(expected) or not hmac.compare_digest(given, expected):
        return None, "bad-signature"
    try:
        pad = "=" * (-len(payload_b64) % 4)
        raw = json.loads(base64.urlsafe_b64decode(payload_b64 + pad))
    except (ValueError, json.JSONDecodeError, TypeError):
        return None, "malformed"
    job_id = raw.get("j")
    netid = normalize_netid(raw.get("n"))
    exp = raw.get("exp")
    if raw.get("v") != 1 or not _JOB_ID_RE.match(str(job_id or "")) or not netid:
        return None, "malformed"
    if not isinstance(exp, int) or now >= exp:
        return None, "expired"
    return {"job_id": str(job_id), "netid": netid, "exp": exp}, None


def resolve_archive_path(
    inbox_dir: Path,
    netid: str,
    archive_rel: str,
) -> Path:
    """Return an on-disk file path; raise ValueError on traversal or wrong student folder."""
    student = normalize_netid(netid)
    if not student or not archive_rel:
        raise ValueError("missing path")

    rel = Path(archive_rel.replace("\\", "/"))
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("invalid archive path")

    inbox_resolved = inbox_dir.resolve()
    candidate = (inbox_dir / rel).resolve()
    if inbox_resolved not in candidate.parents and candidate != inbox_resolved:
        raise ValueError("path escapes inbox")
    if candidate.parent == inbox_resolved:
        raise ValueError("archive must be in a student folder")

    folder = rel.parts[0] if rel.parts else ""
    if normalize_netid(folder) != student:
        raise ValueError("archive not in student folder")

    expected_prefix = (inbox_dir / student).resolve()
    if expected_prefix not in candidate.parents and candidate.parent != expected_prefix:
        raise ValueError("archive outside student folder")

    return candidate


__all__ = [
    "DOWNLOAD_PURPOSE",
    "download_signing_key",
    "resolve_archive_path",
    "sign_download_token",
    "verify_download_token",
]