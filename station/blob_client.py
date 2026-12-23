"""Authenticated Vercel Blob list/delete helpers (shared by watcher and cleanup CLI)."""

from __future__ import annotations

import logging
from typing import NamedTuple, Optional

import httpx

from station.blob_urls import is_allowed_blob_url
from station.path_mask import mask_blob_url

log = logging.getLogger(__name__)

BLOB_BASE = "https://blob.vercel-storage.com"
BLOB_DELETE_URL = f"{BLOB_BASE}/delete"
BLOB_API_VERSION = "12"
_LIST_PREFIX = "incoming/"
_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=120.0, pool=10.0)
_LIST_PAGE_CAP = 10


class BlobListResult(NamedTuple):
    blobs: list[dict]
    complete: bool


def blob_auth_headers(token: str, *, json_body: bool = False) -> dict[str, str]:
    headers = {
        "authorization": f"Bearer {token}",
        "x-api-version": BLOB_API_VERSION,
    }
    if json_body:
        headers["content-type"] = "application/json"
    return headers


class BlobClient:
    """Thin wrapper around Vercel Blob REST list + delete."""

    def __init__(self, token: str, *, client: Optional[httpx.Client] = None) -> None:
        self._token = token
        self._client = client

    def _headers(self, *, json_body: bool = False) -> dict[str, str]:
        return blob_auth_headers(self._token, json_body=json_body)

    def list_incoming(self, *, max_pages: int = _LIST_PAGE_CAP) -> BlobListResult:
        """List blobs under the ``incoming/`` prefix via the Vercel Blob REST API."""
        headers = self._headers()
        params: dict[str, str] = {"prefix": _LIST_PREFIX, "limit": "100"}
        out: list[dict] = []
        cursor: Optional[str] = None
        if self._client is not None:
            return self._list_with_client(self._client, headers, params, out, cursor, max_pages)
        with httpx.Client(timeout=_TIMEOUT) as client:
            return self._list_with_client(client, headers, params, out, cursor, max_pages)

    def _list_with_client(
        self,
        client: httpx.Client,
        headers: dict[str, str],
        params: dict[str, str],
        out: list[dict],
        cursor: Optional[str],
        max_pages: int,
    ) -> BlobListResult:
        for _ in range(max_pages):
            page_params = dict(params)
            if cursor:
                page_params["cursor"] = cursor
            resp = client.get(BLOB_BASE, headers=headers, params=page_params)
            if resp.status_code != 200:
                log.error("Blob list failed: HTTP %d %s", resp.status_code, resp.text[:200])
                return BlobListResult(out, False)
            data = resp.json()
            out.extend(data.get("blobs", []))
            cursor = data.get("cursor")
            has_more = bool(data.get("hasMore") and cursor)
            if not has_more:
                return BlobListResult(out, True)
        log.warning("Blob list hit page cap (%d); list may be incomplete", max_pages)
        return BlobListResult(out, False)

    def delete_blob(self, blob: dict) -> bool:
        """Delete the blob from Vercel. Returns True only if it is confirmed gone."""
        url = blob.get("url")
        if not url or not is_allowed_blob_url(url):
            return False
        headers = self._headers(json_body=True)
        if self._client is not None:
            resp = self._client.post(
                BLOB_DELETE_URL, headers=headers, json={"urls": [url]}
            )
        else:
            with httpx.Client(timeout=_TIMEOUT) as client:
                resp = client.post(
                    BLOB_DELETE_URL, headers=headers, json={"urls": [url]}
                )
        if resp.status_code in (200, 204, 404):
            return True
        log.warning(
            "Blob delete returned HTTP %d for %s: %s",
            resp.status_code,
            mask_blob_url(url),
            resp.text[:300],
        )
        return False


__all__ = [
    "BLOB_API_VERSION",
    "BLOB_BASE",
    "BLOB_DELETE_URL",
    "BlobClient",
    "BlobListResult",
    "blob_auth_headers",
]