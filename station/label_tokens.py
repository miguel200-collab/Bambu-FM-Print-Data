"""Validators for per-upload label tokens (never log the token values)."""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


def is_upload_label_token(value: str | None) -> bool:
    return bool(value and _TOKEN_RE.match(value))


__all__ = ["is_upload_label_token"]