"""Mask student NetIDs in blob pathnames, archive paths, and blob URLs for logs."""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse


def mask_pathname(pathname: str) -> str:
    """Mask the student NetID segment in ``incoming/<netid>__...``."""
    if not pathname.startswith("incoming/"):
        return pathname
    body = pathname[len("incoming/") :]
    parts = body.split("__", 2)
    if parts:
        parts[0] = "***"
    return "incoming/" + "__".join(parts)


def mask_archive_rel(archive_rel: str) -> str:
    """Mask the student subfolder in an inbox-relative archive path."""
    parts = archive_rel.replace("\\", "/").split("/")
    if parts:
        parts[0] = "***"
    return "/".join(parts)


def mask_blob_url(url: str) -> str:
    """Mask NetID-like segments in a Vercel Blob URL path (for log lines)."""
    try:
        parsed = urlparse(url)
    except (ValueError, TypeError):
        return url
    path = mask_pathname(parsed.path.lstrip("/"))
    return urlunparse((parsed.scheme, parsed.netloc, "/" + path, parsed.params, parsed.query, parsed.fragment))


__all__ = ["mask_archive_rel", "mask_blob_url", "mask_pathname"]