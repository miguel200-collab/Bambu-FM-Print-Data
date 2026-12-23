"""Validate HTTPS URLs that point at the Vercel Blob store (download + delete)."""

from __future__ import annotations

from urllib.parse import urlparse


def is_allowed_blob_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    if parsed.username or parsed.password:
        return False
    if parsed.port not in (None, 443):
        return False
    hostname = parsed.hostname or ""
    return hostname.endswith(".blob.vercel-storage.com")


def validate_blob_https_url(url: str) -> str:
    if not is_allowed_blob_url(url):
        raise ValueError("url must be an https://…blob.vercel-storage.com blob URL")
    return url


__all__ = ["is_allowed_blob_url", "validate_blob_https_url"]