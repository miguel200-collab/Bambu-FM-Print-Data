"""
snapshots.py — Background camera snapshot capture for labeling (station-only).

Captures JPEG frames from a printer at three moments of a print
(``first_layer``, ``mid``, ``end``) via the existing ``station.camera.fetch_snapshot``.
All camera and disk I/O runs on a single background worker thread so the MQTT
callback never blocks and never raises.

Snapshots are strictly station-only: never expose paths, IPs, serials, access
codes, or camera URLs in public APIs, exports, or logs alongside student info.
"""

from __future__ import annotations

import hashlib
import logging
import os
import queue
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Protocol

import database as db
from station.camera import fetch_snapshot

log = logging.getLogger(__name__)

VALID_TRIGGERS: tuple[str, ...] = ("first_layer", "mid", "end")
DEFAULT_SNAPSHOT_DIRNAME = "snapshots"
DEFAULT_RETENTION_DAYS = 365
DEFAULT_FALLBACK_FIRST_LAYER_MINUTES = 5.0
DEFAULT_MID_PERCENT = 50
DEFAULT_MAX_QUEUE_SIZE = 256
_REPO_ROOT = Path(__file__).resolve().parent.parent


class FetchSnapshotFn(Protocol):
    def __call__(
        self,
        printer_ip: str,
        access_code: str,
        camera_url: Optional[str] = None,
    ) -> Optional[bytes]: ...


@dataclass(frozen=True)
class SnapshotConfig:
    enabled: bool = False
    dir: Optional[Path] = None
    retention_days: int = DEFAULT_RETENTION_DAYS
    fallback_first_layer_minutes: float = DEFAULT_FALLBACK_FIRST_LAYER_MINUTES
    mid_percent: int = DEFAULT_MID_PERCENT


@dataclass(frozen=True)
class SnapshotRequest:
    job_id: str
    trigger: str
    printer_ip: str
    access_code: str = field(repr=False)
    camera_url: Optional[str] = field(repr=False)
    layer_num: Optional[int]
    mc_percent: Optional[int]
    gcode_state: Optional[str]
    requested_at: str


def _positive_int(raw: object, default: int) -> int:
    if isinstance(raw, bool) or raw is None:
        return default
    if isinstance(raw, int):
        return raw if raw > 0 else default
    if isinstance(raw, float):
        value = int(raw)
        return value if value > 0 else default
    if isinstance(raw, str):
        try:
            value = int(raw)
        except ValueError:
            return default
        return value if value > 0 else default
    return default


def _positive_float(raw: object, default: float) -> float:
    if isinstance(raw, bool) or raw is None:
        return default
    if isinstance(raw, (int, float)):
        value = float(raw)
        return value if value > 0 else default
    if isinstance(raw, str):
        try:
            value = float(raw)
        except ValueError:
            return default
        return value if value > 0 else default
    return default


def validate_snapshot_dir(
    snap_dir: Path,
    *,
    db_path: Path,
    inbox_dir: Optional[Path] = None,
    repo_root: Optional[Path] = _REPO_ROOT,
) -> Optional[str]:
    """Return an error reason if ``snap_dir`` is not a safe dedicated subfolder, else ``None``.

    Rejects:
      - Symlinks at ``snap_dir``.
      - ``snap_dir`` equal to, an ancestor of, or outside the DB folder
        (blocks ``.``, ``..``, ``../escape``, etc.).
      - ``snap_dir`` equal to or an ancestor of ``repo_root``.
      - ``snap_dir`` equal to, containing, or inside ``inbox_dir``.
    """
    if os.path.islink(snap_dir):
        return "snapshot dir is a symlink"
    db_root = db_path.resolve().parent
    snap_resolved = snap_dir.resolve()
    if snap_resolved == db_root:
        return "configured dir must be a dedicated subfolder, not the DB folder"
    if db_root.is_relative_to(snap_resolved):
        return "configured dir must not be an ancestor of the DB folder"
    if not snap_resolved.is_relative_to(db_root):
        return "configured dir must be inside the DB folder"
    if repo_root is not None:
        repo_resolved = repo_root.resolve()
        if snap_resolved == repo_resolved or repo_resolved.is_relative_to(snap_resolved):
            return "configured dir must not be or contain the repo root"
    if inbox_dir is not None:
        inbox_resolved = inbox_dir.resolve()
        if (
            snap_resolved == inbox_resolved
            or snap_resolved.is_relative_to(inbox_resolved)
            or inbox_resolved.is_relative_to(snap_resolved)
        ):
            return "configured dir must not overlap web.inbox_dir"
    return None


def _is_safe_segment(value: str) -> bool:
    if not value or not value.strip():
        return False
    if value in (".", ".."):
        return False
    if "/" in value or "\\" in value or "\x00" in value:
        return False
    return value.strip(".") != ""


def load_snapshot_config(
    full_config: Mapping[str, object],
    *,
    db_path: Path,
    inbox_dir: Optional[Path] = None,
    repo_root: Optional[Path] = _REPO_ROOT,
) -> SnapshotConfig:
    """Parse and validate the optional ``snapshots`` section of ``config.json``."""
    raw = full_config.get("snapshots")
    if not isinstance(raw, Mapping):
        return SnapshotConfig(enabled=False)

    if raw.get("enabled") is not True:
        return SnapshotConfig(enabled=False)

    raw_dir = raw.get("dir")
    if isinstance(raw_dir, str) and raw_dir.strip():
        candidate = Path(raw_dir.strip())
        if not candidate.is_absolute():
            candidate = db_path.parent / candidate
    else:
        candidate = db_path.parent / DEFAULT_SNAPSHOT_DIRNAME

    error = validate_snapshot_dir(
        candidate,
        db_path=db_path,
        inbox_dir=inbox_dir,
        repo_root=repo_root,
    )
    if error is not None:
        log.warning("Snapshots disabled: %s.", error)
        return SnapshotConfig(enabled=False)

    retention_days = _positive_int(raw.get("retention_days"), DEFAULT_RETENTION_DAYS)
    fallback_minutes = _positive_float(raw.get("fallback_first_layer_minutes"), DEFAULT_FALLBACK_FIRST_LAYER_MINUTES)
    mid_raw = _positive_int(raw.get("mid_percent"), DEFAULT_MID_PERCENT)
    mid_percent = max(1, min(100, mid_raw))

    return SnapshotConfig(
        enabled=True,
        dir=candidate,
        retention_days=retention_days,
        fallback_first_layer_minutes=fallback_minutes,
        mid_percent=mid_percent,
    )


class SnapshotWorker:
    """Single-thread queue worker that captures and stores printer snapshots."""

    def __init__(
        self,
        config: SnapshotConfig,
        *,
        fetch_fn: FetchSnapshotFn = fetch_snapshot,
        max_queue_size: int = DEFAULT_MAX_QUEUE_SIZE,
        now_fn: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self._config = config
        self._fetch_fn = fetch_fn
        self._now = now_fn or (lambda: datetime.now(timezone.utc))
        self._queue: queue.Queue[Optional[SnapshotRequest]] = queue.Queue(maxsize=max(1, max_queue_size))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._idle_cond = threading.Condition(self._lock)
        self._pending = 0
        self._dropped_count = 0

    @property
    def config(self) -> SnapshotConfig:
        return self._config

    @property
    def dropped_count(self) -> int:
        with self._lock:
            return self._dropped_count

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the background worker thread if snapshots are enabled."""
        if not self._config.enabled or self._config.dir is None:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            thread = threading.Thread(
                target=self._run,
                name="snapshot-worker",
                daemon=True,
            )
            self._thread = thread
            thread.start()
        log.info("Snapshot worker started.")

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the worker to stop and wait briefly for it to exit."""
        self._stop_event.set()
        thread = self._thread
        if thread is None:
            return
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        thread.join(timeout=timeout)
        log.info("Snapshot worker stopped.")

    def enqueue(self, request: SnapshotRequest) -> bool:
        """Queue a snapshot request without blocking. Never raises."""
        if not self._config.enabled or self._config.dir is None:
            return False
        if self._stop_event.is_set():
            return False
        try:
            with self._lock:
                self._queue.put_nowait(request)
                self._pending += 1
        except queue.Full:
            with self._lock:
                self._dropped_count += 1
                dropped = self._dropped_count
            log.warning(
                "Snapshot queue full; dropped job=%s trigger=%s dropped=%d",
                request.job_id,
                request.trigger,
                dropped,
            )
            return False
        return True

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Wait until all queued snapshot requests have finished processing."""
        with self._idle_cond:
            return self._idle_cond.wait_for(lambda: self._pending == 0, timeout=timeout)

    def _run(self) -> None:
        while True:
            try:
                item = self._queue.get(timeout=0.2)
            except queue.Empty:
                if self._stop_event.is_set():
                    break
                continue
            if item is None:
                self._queue.task_done()
                break
            try:
                self._process(item)
            except Exception as exc:  # noqa: BLE001 — worker must stay alive
                log.warning(
                    "Snapshot worker unexpected error job=%s trigger=%s error=%s",
                    item.job_id,
                    item.trigger,
                    type(exc).__name__,
                )
            finally:
                self._queue.task_done()
                with self._idle_cond:
                    self._pending = max(0, self._pending - 1)
                    if self._pending == 0:
                        self._idle_cond.notify_all()

    def _record_failed(self, req: SnapshotRequest, captured_at: str, error: str) -> None:
        try:
            db.record_job_snapshot(
                job_id=req.job_id,
                trigger=req.trigger,
                captured_at=captured_at,
                layer_num=req.layer_num,
                mc_percent=req.mc_percent,
                gcode_state=req.gcode_state,
                path=None,
                sha256=None,
                byte_count=None,
                status="failed",
                error=error,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "Snapshot failed row write error job=%s trigger=%s error=%s",
                req.job_id,
                req.trigger,
                type(exc).__name__,
            )
        log.warning(
            "Snapshot capture failed job=%s trigger=%s status=failed error=%s",
            req.job_id,
            req.trigger,
            error,
        )

    def _process(self, req: SnapshotRequest) -> None:
        snapshot_dir = self._config.dir
        if snapshot_dir is None:
            return
        if req.trigger not in VALID_TRIGGERS or not _is_safe_segment(req.job_id):
            log.warning("Snapshot request rejected job=%s trigger=%s", req.job_id, req.trigger)
            return
        if db.has_snapshot(req.job_id, req.trigger):
            return

        captured_at = self._now().isoformat()
        try:
            jpeg = self._fetch_fn(
                printer_ip=req.printer_ip,
                access_code=req.access_code,
                camera_url=req.camera_url,
            )
        except Exception as exc:  # noqa: BLE001 — camera errors must never crash worker
            self._record_failed(req, captured_at, type(exc).__name__)
            return

        if not jpeg:
            self._record_failed(req, captured_at, "camera_returned_none")
            return

        tmp_path: Optional[Path] = None
        try:
            root = snapshot_dir.resolve()
            job_dir = snapshot_dir / req.job_id
            job_dir.mkdir(parents=True, exist_ok=True)
            final_path = job_dir / f"{req.trigger}.jpg"
            if not final_path.resolve().is_relative_to(root):
                self._record_failed(req, captured_at, "unsafe_path")
                return
            tmp_path = job_dir / f"{req.trigger}.jpg.tmp"
            tmp_path.write_bytes(jpeg)
            os.replace(tmp_path, final_path)
            tmp_path = None
        except OSError as exc:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            self._record_failed(req, captured_at, type(exc).__name__)
            return

        digest = hashlib.sha256(jpeg).hexdigest()
        byte_count = len(jpeg)
        rel_path = f"{req.job_id}/{req.trigger}.jpg"
        try:
            inserted = db.record_job_snapshot(
                job_id=req.job_id,
                trigger=req.trigger,
                captured_at=captured_at,
                layer_num=req.layer_num,
                mc_percent=req.mc_percent,
                gcode_state=req.gcode_state,
                path=rel_path,
                sha256=digest,
                byte_count=byte_count,
                status="ok",
                error=None,
            )
        except Exception as exc:  # noqa: BLE001
            try:
                final_path.unlink(missing_ok=True)
            except OSError:
                pass
            log.warning(
                "Snapshot row write failed job=%s trigger=%s error=%s",
                req.job_id,
                req.trigger,
                type(exc).__name__,
            )
            return
        if inserted:
            log.info(
                "Snapshot captured job=%s trigger=%s status=ok bytes=%d",
                req.job_id,
                req.trigger,
                byte_count,
            )


def _reconcile_missing_ok_rows(
    root: Path,
    mark: Callable[[str, str], object],
) -> tuple[int, int]:
    """Mark any ``status='ok'`` row whose JPEG file no longer exists as ``deleted``.

    Uses ``os.stat`` so only ``FileNotFoundError`` / ``NotADirectoryError`` count
    as missing; any other ``OSError`` (e.g. ``PermissionError``) is treated as
    unknown and leaves the row ``status='ok'``. Skips the entire reconcile if
    ``root`` is not a directory or cannot be listed.
    """
    if not root.is_dir():
        return 0, 0
    try:
        os.listdir(root)
    except OSError as exc:
        log.warning("Snapshot retention reconcile skipped: %s", type(exc).__name__)
        return 0, 1

    reconciled = 0
    errors = 0
    try:
        rows = db.list_ok_snapshot_rows()
    except Exception as exc:  # noqa: BLE001
        log.warning("Snapshot retention reconcile query failed: %s", type(exc).__name__)
        return 0, 1
    for row in rows:
        rel_raw = row["path"]
        job_id = str(row["job_id"])
        trigger = str(row["trigger"])
        missing = False
        if not isinstance(rel_raw, str) or not rel_raw.strip():
            missing = True
        else:
            candidate = root / rel_raw
            try:
                resolved = candidate.resolve()
            except OSError:
                errors += 1
                continue
            if not resolved.is_relative_to(root):
                continue
            try:
                os.stat(candidate)
            except (FileNotFoundError, NotADirectoryError):
                missing = True
            except OSError:
                errors += 1
                continue
        if missing:
            try:
                mark(job_id, trigger)
                reconciled += 1
            except Exception as exc:  # noqa: BLE001
                errors += 1
                log.warning(
                    "Snapshot retention reconcile mark failed job=%s trigger=%s error=%s",
                    job_id,
                    trigger,
                    type(exc).__name__,
                )
    return reconciled, errors


def cleanup_expired_snapshots(
    snapshot_dir: Path,
    retention_days: int,
    *,
    now: Optional[datetime] = None,
    db_mark: Optional[Callable[[str, str], object]] = None,
    db_path: Optional[Path] = None,
    inbox_dir: Optional[Path] = None,
    repo_root: Optional[Path] = _REPO_ROOT,
) -> dict[str, int]:
    """Delete expired ``.jpg`` files strictly inside ``snapshot_dir``.

    Never follows symlinks or deletes anything outside the resolved snapshot
    directory. Non-``.jpg`` files are left untouched. Matching ``ok``
    ``job_snapshots`` rows are marked ``status='deleted'`` with ``path=NULL``,
    and any ``ok`` row whose file is missing is reconciled to ``deleted``.
    """
    counts = {
        "deleted": 0,
        "reconciled": 0,
        "skipped_symlinks": 0,
        "skipped_non_jpg": 0,
        "errors": 0,
    }
    if retention_days <= 0:
        return counts
    effective_db = db_path if db_path is not None else db.DB_PATH
    dir_error = validate_snapshot_dir(
        snapshot_dir,
        db_path=effective_db,
        inbox_dir=inbox_dir,
        repo_root=repo_root,
    )
    if dir_error is not None:
        log.warning("Snapshot retention cleanup skipped: %s.", dir_error)
        return counts
    if not snapshot_dir.exists() or not snapshot_dir.is_dir():
        return counts

    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    cutoff_ts = (ref - timedelta(days=retention_days)).timestamp()
    root = snapshot_dir.resolve()
    mark = db_mark if db_mark is not None else db.mark_snapshot_deleted

    for dirpath, dirnames, filenames in os.walk(snapshot_dir, topdown=False, followlinks=False):
        current_dir = Path(dirpath)
        for dname in dirnames:
            if os.path.islink(current_dir / dname):
                counts["skipped_symlinks"] += 1

        for fname in filenames:
            fpath = current_dir / fname
            if os.path.islink(fpath):
                counts["skipped_symlinks"] += 1
                continue
            if fpath.suffix.lower() != ".jpg":
                counts["skipped_non_jpg"] += 1
                continue
            try:
                resolved = fpath.resolve()
            except OSError:
                counts["errors"] += 1
                continue
            if not resolved.is_relative_to(root):
                counts["skipped_symlinks"] += 1
                continue
            try:
                st = os.lstat(fpath)
            except OSError:
                counts["errors"] += 1
                continue
            if st.st_mtime >= cutoff_ts:
                continue
            try:
                fpath.unlink()
            except OSError:
                counts["errors"] += 1
                continue
            counts["deleted"] += 1
            rel = resolved.relative_to(root)
            if len(rel.parts) == 2 and rel.stem in VALID_TRIGGERS:
                job_id = rel.parts[0]
                trigger = rel.stem
                try:
                    mark(job_id, trigger)
                except Exception as exc:  # noqa: BLE001
                    counts["errors"] += 1
                    log.warning(
                        "Snapshot retention row mark failed job=%s trigger=%s error=%s",
                        job_id,
                        trigger,
                        type(exc).__name__,
                    )

        if current_dir != snapshot_dir and not os.path.islink(current_dir):
            try:
                if current_dir.resolve().is_relative_to(root) and not any(current_dir.iterdir()):
                    current_dir.rmdir()
            except OSError:
                pass

    reconciled, rec_errors = _reconcile_missing_ok_rows(root, mark)
    counts["reconciled"] += reconciled
    counts["errors"] += rec_errors

    if counts["deleted"] or counts["reconciled"] or counts["errors"]:
        log.info(
            "Snapshot retention cleanup: deleted=%d reconciled=%d skipped_symlinks=%d skipped_non_jpg=%d errors=%d",
            counts["deleted"],
            counts["reconciled"],
            counts["skipped_symlinks"],
            counts["skipped_non_jpg"],
            counts["errors"],
        )
    return counts


__all__ = [
    "DEFAULT_FALLBACK_FIRST_LAYER_MINUTES",
    "DEFAULT_MAX_QUEUE_SIZE",
    "DEFAULT_MID_PERCENT",
    "DEFAULT_RETENTION_DAYS",
    "DEFAULT_SNAPSHOT_DIRNAME",
    "SnapshotConfig",
    "SnapshotRequest",
    "SnapshotWorker",
    "VALID_TRIGGERS",
    "cleanup_expired_snapshots",
    "load_snapshot_config",
    "validate_snapshot_dir",
]
