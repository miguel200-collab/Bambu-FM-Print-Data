"""
api_server.py — Small FastAPI server exposing live printer status + camera, and
the endpoints behind the website's "Label my print" page.

Endpoints
---------
GET  /api/health                  -> {"status": "ok", "printers": <count>}
GET  /api/printers                -> JSON array of per-printer snapshots
GET  /api/printer/<serial>/camera -> proxied JPEG from the printer (image/jpeg)
POST /api/blob-webhook            -> (x-station-key) enqueue an uploaded blob
GET  /api/my-prints?netid=        -> (x-station-key) a student's recent ended prints
POST /api/label-webhook           -> (x-station-key) record a human label for a print
GET  /api/audit-queue             -> (x-station-key) blind queue of jobs waiting for a second label
POST /api/audit-label-webhook     -> (x-station-key) record the second, independent label

The server holds a reference to the live list of PrinterMonitor instances owned
by main.py, so /api/printers always reflects current MQTT telemetry. Camera
fetches happen on the station (LAN-side) and are proxied out so the Vercel site
never needs direct LAN access to the printers.

The three x-station-key endpoints are only ever called by the Vercel *server*
(never the browser), so the shared secret never reaches a student. The two
labeling endpoints FAIL CLOSED: with no secret configured they answer 503
instead of running unauthenticated.

Run standalone for testing:
    uvicorn station.api_server:create_app --factory --port 8080
(In production main.py starts it in a daemon thread — see main.py.)
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, field_validator

import database as db
from mqtt_listener import PrinterMonitor
from station.archive_download import (
    download_signing_key,
    resolve_archive_path,
    sign_download_token,
    verify_download_token,
)
from station.blob_urls import validate_blob_https_url
from station.camera import fetch_snapshot
from station.cancel_reasons import CancelReasonError, parse_audit_cancel_reason, parse_cancel_reason
from station.label_tokens import is_upload_label_token
from station.matching import AMBIGUOUS, normalize_netid, parse_ts, public_job_display_name
from station.public_api import public_printer_snapshot

log = logging.getLogger(__name__)

# A "monitor registry" is anything that returns the current list of monitors.
# main.py passes a callable so the server always sees the live list even if it
# changes at runtime.
MonitorRegistry = Callable[[], Iterable[PrinterMonitor]]


class BlobWebhookPayload(BaseModel):
    """Body POSTed by the Vercel site after a successful upload to Blob."""
    pathname: str
    url: str
    # Signed URL for a private store (the canonical `url` is not fetchable without
    # auth). Optional — absent for public stores / older payloads.
    downloadUrl: Optional[str] = None
    # Set by the Vercel upload route (never logged or returned from my-prints).
    label_token: Optional[str] = None

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        return validate_blob_https_url(value)

    @field_validator("downloadUrl")
    @classmethod
    def _validate_download_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_blob_https_url(value)

    @field_validator("label_token")
    @classmethod
    def _validate_label_token(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if not is_upload_label_token(value):
            raise ValueError("invalid label token")
        return value


class LabelPayload(BaseModel):
    """Body POSTed by the Vercel site when a student labels a print."""
    job_id: str
    outcome: Literal["succeeded", "failed"]
    source: Literal["web", "email", "personal"] = "web"
    # Required for source="web": NetID ownership plus the per-upload token held
    # only by the uploader's browser (from the upload flow). Email / personal links
    # skip label_token.
    netid: Optional[str] = None
    label_token: Optional[str] = None
    cancel_reason: Optional[str] = None
    cancel_reason_text: Optional[str] = None


class UploaderPrintsPayload(BaseModel):
    netid: str
    label_tokens: list[str] = []


class DownloadTokenPayload(BaseModel):
    netid: str
    job_id: str


class AuditLabelPayload(BaseModel):
    """Body POSTed by the Vercel site when a second labeler labels a selected print."""
    job_id: str
    outcome: Literal["succeeded", "failed"]
    labeler_id: str
    cancel_reason: Optional[str] = None
    cancel_reason_text: Optional[str] = None


def _key_ok(provided: str, secret: str) -> bool:
    # Compare as bytes: hmac.compare_digest raises TypeError on non-ASCII str.
    return hmac.compare_digest(provided.encode("utf-8"), secret.encode("utf-8"))


def create_app(
    get_monitors: MonitorRegistry,
    watcher: Optional[object] = None,
    webhook_secret: Optional[str] = None,
    email_labels_enabled: bool = False,
    inbox_dir: Optional[Path] = None,
    download_token_ttl_s: int = 300,
    now_fn: Optional[Callable[[], datetime]] = None,
) -> FastAPI:
    app = FastAPI(title="Bambu Farm Manager — Station API", version="1.0")
    now = now_fn or (lambda: datetime.now(timezone.utc))
    inbox = Path(inbox_dir) if inbox_dir else None
    dl_ttl = max(60, min(int(download_token_ttl_s or 300), 3600))
    dl_key = download_signing_key(webhook_secret) if webhook_secret else None

    # The Vercel site lives on a different origin, so CORS is required for the
    # browser to call this API directly. Lock it down to the known site origin
    # in production via the CORS_ORIGINS env var (see main.py wiring).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # tightened by main.py via env in production
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    def require_key(request: Request) -> None:
        """Fail closed: no configured secret => 503, wrong/missing key => 401."""
        if not webhook_secret:
            raise HTTPException(status_code=503, detail="station key not configured")
        if not _key_ok(request.headers.get("x-station-key", ""), webhook_secret):
            raise HTTPException(status_code=401, detail="invalid station key")

    @app.get("/api/health")
    def health() -> dict:
        monitors = list(get_monitors())
        return {"status": "ok", "printers": len(monitors)}

    @app.get("/api/printers")
    def printers() -> list[dict]:
        return [public_printer_snapshot(m) for m in get_monitors()]

    @app.get("/api/printer/{serial}/camera")
    def camera(serial: str) -> Response:
        monitor = _find_monitor(get_monitors, serial)
        if monitor is None:
            raise HTTPException(status_code=404, detail=f"unknown printer serial: {serial}")

        jpeg = fetch_snapshot(
            printer_ip=monitor.hostname,
            access_code=monitor._access_code,  # noqa: SLF001 — same package trust
            camera_url=monitor.camera_url(),
        )
        if jpeg is None:
            log.warning(
                "Camera 502 for %s: fetch_snapshot returned None "
                "(ip=%s, camera_url=%s)",
                serial, monitor.hostname, monitor.camera_url() or "none",
            )
            raise HTTPException(status_code=502, detail="camera not reachable")

        return Response(content=jpeg, media_type="image/jpeg")

    @app.post("/api/blob-webhook")
    def blob_webhook(payload: BlobWebhookPayload, request: Request) -> dict:
        """
        Notified by the Vercel site after a student upload lands in Blob.

        The site sends the blob's `pathname` and `url`; we enqueue it on the
        FileWatcher for download + processing. Auth is a shared secret sent in
        the `x-station-key` header (the tunnel is HTTPS, so it isn't sniffable).
        """
        require_key(request)
        if watcher is None:
            raise HTTPException(status_code=503, detail="file watcher not configured")

        blob = {"pathname": payload.pathname, "url": payload.url}
        if payload.downloadUrl:
            blob["downloadUrl"] = payload.downloadUrl
        if payload.label_token:
            blob["label_token"] = payload.label_token
        watcher.enqueue_blob(blob)  # type: ignore[attr-defined]
        return {"ok": True, "enqueued": payload.pathname}

    def _public_print_rows(prints: list[dict]) -> list[dict]:
        names = {m.serial: m.name for m in get_monitors()}
        public_prints = []
        for p in prints:
            archived = bool(db.archive_for_job(p["job_id"]))
            public_prints.append({
                "job_id": p["job_id"],
                "filename": public_job_display_name(p.get("filename")),
                "subtask_name": public_job_display_name(p.get("subtask_name")),
                "printer_name": names.get(p["printer_serial"], p["printer_serial"]),
                "start_time": p["start_time"],
                "end_time": p["end_time"],
                "user_label": p["user_label"],
                "label_source": p["label_source"],
                "cancel_reason": p.get("cancel_reason"),
                "cancel_reason_text": p.get("cancel_reason_text"),
                "match_confidence": p["match_confidence"],
                "downloadable": archived,
            })
        return public_prints

    @app.get("/api/my-prints")
    def my_prints(request: Request, netid: str = "") -> dict:
        """A student's recently ended prints (Vercel server only)."""
        require_key(request)
        key = normalize_netid(netid)
        if not key:
            raise HTTPException(status_code=400, detail="netid is required")

        prints = db.list_jobs_for_netid(key, days=db.LABEL_WINDOW_DAYS, now=now())
        return {
            "netid": key,
            "window_days": db.LABEL_WINDOW_DAYS,
            "prints": _public_print_rows(prints),
        }

    @app.post("/api/uploader-prints")
    def uploader_prints(payload: UploaderPrintsPayload, request: Request) -> dict:
        """Prints this browser may label: rows where a provided label_token matches."""
        require_key(request)
        key = normalize_netid(payload.netid)
        if not key:
            raise HTTPException(status_code=400, detail="netid is required")
        tokens = [t for t in payload.label_tokens if is_upload_label_token(t)]
        prints = db.list_jobs_for_netid_with_label_tokens(
            key, tokens, days=db.LABEL_WINDOW_DAYS, now=now(),
        )
        return {
            "netid": key,
            "window_days": db.LABEL_WINDOW_DAYS,
            "prints": _public_print_rows(prints),
        }

    @app.post("/api/archive-download-token")
    def archive_download_token(payload: DownloadTokenPayload, request: Request) -> dict:
        """Mint a short-lived download token for one archived file (server-only)."""
        require_key(request)
        if dl_key is None or inbox is None:
            raise HTTPException(status_code=503, detail="downloads are not configured")
        key = normalize_netid(payload.netid)
        if not key:
            raise HTTPException(status_code=400, detail="netid is required")
        located = db.archive_for_job(payload.job_id)
        if located is None:
            raise HTTPException(status_code=404, detail="no archived file for that print")
        netid, archive_rel = located
        if netid != key:
            raise HTTPException(status_code=403, detail="that print is not yours")
        try:
            path = resolve_archive_path(inbox, netid, archive_rel)
        except ValueError as exc:
            log.warning("Archive path rejected for job %s: %s", payload.job_id, exc)
            raise HTTPException(status_code=500, detail="archive path invalid") from exc
        if not path.is_file():
            raise HTTPException(status_code=404, detail="file not found on station")
        exp = int(now().timestamp()) + dl_ttl
        token = sign_download_token(
            signing_key=dl_key, job_id=payload.job_id, netid=netid, exp=exp,
        )
        return {"token": token, "exp": exp, "filename": path.name}

    @app.get("/api/archive-download")
    def archive_download(d: str = "") -> Response:
        """Serve one archived file when ``d`` is a valid short-lived download token."""
        if dl_key is None or inbox is None:
            raise HTTPException(status_code=503, detail="downloads are not configured")
        if not d:
            raise HTTPException(status_code=400, detail="token is required")
        claims, problem = verify_download_token(d, dl_key, int(now().timestamp()))
        if claims is None:
            status = 410 if problem == "expired" else 403 if problem == "bad-signature" else 400
            raise HTTPException(status_code=status, detail="download link is not valid")
        located = db.archive_for_job(claims["job_id"])
        if located is None:
            raise HTTPException(status_code=404, detail="unknown print")
        netid, archive_rel = located
        if netid != claims["netid"]:
            raise HTTPException(status_code=403, detail="download link is not valid")
        try:
            path = resolve_archive_path(inbox, netid, archive_rel)
        except ValueError as exc:
            log.warning("Archive download path rejected for job %s: %s", claims["job_id"], exc)
            raise HTTPException(status_code=403, detail="download link is not valid") from exc
        if not path.is_file():
            raise HTTPException(status_code=404, detail="file not found on station")
        return FileResponse(path, filename=path.name, media_type="application/octet-stream")

    @app.post("/api/label-webhook")
    def label_webhook(payload: LabelPayload, request: Request) -> dict:
        """Record a human label (succeeded / failed) for one ended print."""
        require_key(request)
        if payload.source == "email" and not email_labels_enabled:
            raise HTTPException(status_code=503, detail="email labeling is disabled")

        job = db.get_job(payload.job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="unknown print")
        if job["final_state"] is None:
            raise HTTPException(status_code=409, detail="that print has not finished yet")

        ended = parse_ts(job["end_time"])
        if ended is None or now() - ended > timedelta(days=db.LABEL_WINDOW_DAYS):
            raise HTTPException(
                status_code=410,
                detail=f"labeling closes {db.LABEL_WINDOW_DAYS} days after a print ends",
            )

        match = db.find_upload_for_job(job["subtask_name"], job["start_time"])
        if match.confidence == AMBIGUOUS:
            raise HTTPException(status_code=409, detail="that print matches more than one submission")
        if payload.source == "web":
            token = (payload.label_token or "").strip()
            if not token:
                raise HTTPException(status_code=400, detail="label token is required")
            if not db.verify_label_token(payload.job_id, token):
                raise HTTPException(status_code=403, detail="invalid label token")
            claimed = normalize_netid(payload.netid)
            if not claimed:
                raise HTTPException(status_code=400, detail="netid is required")
            if match.upload is None or normalize_netid(match.student_name) != claimed:
                # Also covers printer-initiated jobs and prints with no matching
                # submission: only the student who uploaded a file may label it.
                raise HTTPException(status_code=403, detail="that print is not yours")
        elif payload.source == "personal":
            claimed = normalize_netid(payload.netid)
            if not claimed:
                raise HTTPException(status_code=400, detail="netid is required")
            if match.upload is None or normalize_netid(match.student_name) != claimed:
                raise HTTPException(status_code=403, detail="that print is not yours")
        elif match.upload is None:
            raise HTTPException(status_code=404, detail="no submission matches that print")

        try:
            cancel_reason, cancel_reason_text = parse_cancel_reason(
                payload.outcome, payload.cancel_reason, payload.cancel_reason_text,
            )
        except CancelReasonError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        label = 1 if payload.outcome == "failed" else 0
        if not db.write_label(
            payload.job_id,
            label,
            now().isoformat(),
            payload.source,
            cancel_reason=cancel_reason,
            cancel_reason_text=cancel_reason_text,
        ):
            raise HTTPException(status_code=404, detail="unknown print")
        return {
            "ok": True,
            "job_id": payload.job_id,
            "label": label,
            "source": payload.source,
            "cancel_reason": cancel_reason,
            "cancel_reason_text": cancel_reason_text,
        }

    def _blind_audit_rows(jobs: list[dict]) -> list[dict]:
        names = {m.serial: m.name for m in get_monitors()}
        rows = []
        for job in jobs:
            rows.append({
                "job_id": job["job_id"],
                "filename": public_job_display_name(job.get("filename") or job.get("subtask_name")),
                "printer_name": names.get(job["printer_serial"], job["printer_serial"]),
                "start_time": job["start_time"],
                "end_time": job["end_time"],
                "photos": [],
            })
        return rows

    @app.get("/api/audit-queue")
    def audit_queue(request: Request) -> dict:
        """Selected jobs that still need a second label. Blind: no student or machine verdict."""
        require_key(request)
        jobs = db.list_audit_queue(days=db.LABEL_WINDOW_DAYS, now=now())
        return {"window_days": db.LABEL_WINDOW_DAYS, "jobs": _blind_audit_rows(jobs)}

    @app.post("/api/audit-label-webhook")
    def audit_label_webhook(payload: AuditLabelPayload, request: Request) -> dict:
        """Record the second, independent label. Never writes the student label."""
        require_key(request)
        job = db.get_job(payload.job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="unknown print")
        if job["final_state"] is None:
            raise HTTPException(status_code=409, detail="that print has not finished yet")
        if job["audit_selected"] != 1:
            raise HTTPException(status_code=409, detail="that print is not in the audit queue")

        ended = parse_ts(job["end_time"])
        if ended is None or now() - ended > timedelta(days=db.LABEL_WINDOW_DAYS):
            raise HTTPException(
                status_code=410,
                detail=f"labeling closes {db.LABEL_WINDOW_DAYS} days after a print ends",
            )

        labeler_id = (payload.labeler_id or "").strip()
        if not labeler_id or len(labeler_id) > 64:
            raise HTTPException(status_code=400, detail="labeler id is required")

        try:
            cancel_reason, cancel_reason_text = parse_audit_cancel_reason(
                payload.outcome, payload.cancel_reason, payload.cancel_reason_text,
            )
        except CancelReasonError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        label = 1 if payload.outcome == "failed" else 0
        if not db.write_audit_label(
            payload.job_id,
            label,
            now().isoformat(),
            labeler_id,
            cancel_reason=cancel_reason,
            cancel_reason_text=cancel_reason_text,
        ):
            raise HTTPException(status_code=409, detail="that print is not in the audit queue")
        return {
            "ok": True,
            "job_id": payload.job_id,
            "audit_label": label,
            "audit_cancel_reason": cancel_reason,
            "audit_cancel_reason_text": cancel_reason_text,
        }

    return app


def _find_monitor(
    get_monitors: MonitorRegistry, serial: str
) -> PrinterMonitor | None:
    for m in get_monitors():
        if m.serial == serial:
            return m
    return None


__all__ = ["create_app"]
