"""Validate HTTPS URLs that point at the Vercel Blob store (download + delete)."""

from __future__ import annotations

import re
from urllib.parse import urlparse

_HOST_LABEL = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")
_BLOB_HOST_SUFFIX = ".blob.vercel-storage.com"


def _has_control_chars(value: str) -> bool:
    return any(ord(c) < 32 or ord(c) == 127 for c in value)


def is_allowed_blob_url(url: str) -> bool:
    if not url or _has_control_chars(url):
        return False
    lower = url.lower()
    if "%0a" in lower or "%0d" in lower:
        return False
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    if "@" in parsed.netloc:
        return False
    if parsed.username or parsed.password:
        return False
    if parsed.port not in (None, 443):
        return False
    hostname = parsed.hostname
    if not hostname or not hostname.isascii():
        return False
    if hostname.startswith("."):
        return False
    if not hostname.endswith(_BLOB_HOST_SUFFIX):
        return False
    for label in hostname.split("."):
        if not label or len(label) > 63:
            return False
        if label.startswith("xn--"):
            return False
        if not _HOST_LABEL.match(label):
            return False
    return True


def validate_blob_https_url(url: str) -> str:
    if not is_allowed_blob_url(url):
        raise ValueError("url must be an https://…blob.vercel-storage.com blob URL")
    return url


__all__ = ["is_allowed_blob_url", "validate_blob_https_url"]