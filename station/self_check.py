"""Read-only station self-check for the lab laptop.

    python -m station.self_check
    python -m station.self_check --write-test

Prints a plain-text PASS/WARN/FAIL report. Default mode never writes the
database. ``--write-test`` writes a cancel reason inside a transaction that
rolls back.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from analysis.unresolved_jobs import list_unresolved
from station.gcode_archive import RESEARCH_DIRNAME
from station.matching import parse_ts
from station.snapshots import DEFAULT_SNAPSHOT_DIRNAME, validate_snapshot_dir

_BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = _BASE_DIR / "print_dataset.db"
DEFAULT_LOG = _BASE_DIR / "makerlab.log"
DEFAULT_CONFIG = _BASE_DIR / "config.json"
DEFAULT_INBOX = Path(r"C:\BambuSubmissions")
HEARTBEAT_WINDOW_S = 600
LOG_WINDOW = timedelta(hours=24)
MAX_LOG_SUMMARIES = 5
WRITE_TEST_JOB_ID = "self-check-write-test"
WRITE_TEST_REASON = "warping"

_NETID_RE = re.compile(
    r"(?<![A-Za-z0-9_/\\])[a-z]{2,3}\d{2,4}(?![A-Za-z0-9_/\\])",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_NETID_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9])[a-z]{2,3}\d{2,4}[_-][^\s\\/]+",
    re.IGNORECASE,
)
_SECRET_KV_RE = re.compile(
    r'(?P<prefix>"?(?:webhook_secret|blob_token|access_code|webhook)"?\s*[:=]\s*)'
    r'(?P<quote>"?)'
    r'(?P<value>[^"\s,}]*)'
    r'(?P=quote)',
    re.IGNORECASE,
)
_SECRET_KV_LEAK_RE = re.compile(
    r'"?(?:webhook_secret|blob_token|access_code|webhook)"?\s*[:=]\s*"?(?!\*\*\*)[^"\s,}]+',
    re.IGNORECASE,
)
_BLOB_RE = re.compile(r"vercel_blob_rw_[A-Za-z0-9_-]+")
_SERIAL_JSON_RE = re.compile(r'("serial"\s*:\s*")([^"]+)(")')
_SERIAL_JSON_LEAK_RE = re.compile(r'"serial"\s*:\s*"(?![^"]{0,4}")[^"]{5,}"')
_SERIAL_BARE_RE = re.compile(r"\b0[0-9A-Z]{14}\b")
_URL_TOKEN_RE = re.compile(r"([?&]t=)([^&\s]+)")
_URL_TOKEN_LEAK_RE = re.compile(r"[?&]t=(?!\*\*\*)[^&\s]+")
_LOG_TS_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:,\d+)?)"
)


def _now(now: Optional[datetime] = None) -> datetime:
    stamp = now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=timezone.utc)
    return stamp


def _aware(ts: Optional[datetime]) -> Optional[datetime]:
    if ts is None:
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts


def last4(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return "(missing)"
    if len(text) <= 4:
        return text
    return text[-4:]


def sha12(value: object) -> str:
    text = str(value or "").strip().lower()
    if len(text) < 12:
        return text or "(missing)"
    return text[:12]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def connect_readonly(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def load_config(path: Path) -> tuple[Optional[dict[str, object]], Optional[str]]:
    if not path.exists():
        return None, f"not found at {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return None, f"could not read {path}"
    except json.JSONDecodeError:
        return None, f"invalid JSON at {path}"
    if not isinstance(data, dict):
        return None, f"invalid JSON at {path}"
    return data, None


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}


def collect_redaction_values(
    config: Mapping[str, object],
    conn: Optional[sqlite3.Connection],
) -> tuple[list[str], list[str]]:
    values: list[str] = []
    serials: list[str] = []

    def add(raw: object) -> None:
        if isinstance(raw, str):
            text = raw.strip()
            if len(text) >= 3:
                values.append(text)

    def add_serial(raw: object) -> None:
        if isinstance(raw, str) and len(raw.strip()) > 4:
            serials.append(raw.strip())

    web = config.get("web") if isinstance(config.get("web"), dict) else {}
    if isinstance(web, dict):
        add(web.get("webhook_secret"))
        add(web.get("blob_token"))
        add(web.get("station_api_url"))
    printers = config.get("printers")
    if isinstance(printers, list):
        for printer in printers:
            if not isinstance(printer, dict):
                continue
            add(printer.get("access_code"))
            add(printer.get("ip"))
            add_serial(printer.get("serial"))
    if conn is not None:
        tables = _tables(conn)
        if "uploads" in tables:
            cols = _columns(conn, "uploads")
            upload_cols: list[str] = [
                col for col in ("student_name", "original_filename", "renamed_filename") if col in cols
            ]
            if upload_cols:
                for row in conn.execute(f"SELECT {', '.join(upload_cols)} FROM uploads"):
                    for col in upload_cols:
                        add(row[col])
        if "print_jobs" in tables:
            cols = _columns(conn, "print_jobs")
            job_cols: list[str] = [
                col
                for col in (
                    "printer_serial",
                    "printer_ip",
                    "subtask_name",
                    "gcode_file",
                    "actual_printer_serial",
                    "declared_printer_serial",
                )
                if col in cols
            ]
            if job_cols:
                for row in conn.execute(f"SELECT {', '.join(job_cols)} FROM print_jobs"):
                    for col in job_cols:
                        raw = row[col]
                        if col.endswith("serial"):
                            add_serial(raw)
                        else:
                            add(raw)
    unique: list[str] = []
    seen: set[str] = set()
    for value in sorted(values, key=len, reverse=True):
        if value not in seen:
            seen.add(value)
            unique.append(value)
    unique_serials: list[str] = []
    seen_serials: set[str] = set()
    for serial in sorted(serials, key=len, reverse=True):
        if serial not in seen_serials:
            seen_serials.add(serial)
            unique_serials.append(serial)
    return unique, unique_serials


def _redact_secret_kv(match: re.Match[str]) -> str:
    quote = match.group("quote")
    return f"{match.group('prefix')}{quote}***{quote}"


def redact_patterns(text: str) -> str:
    text = _BLOB_RE.sub("***", text)
    text = _SECRET_KV_RE.sub(_redact_secret_kv, text)
    text = _URL_TOKEN_RE.sub(r"\1***", text)

    def _serial_json(match: re.Match[str]) -> str:
        return match.group(1) + last4(match.group(2)) + match.group(3)

    def _serial_bare(match: re.Match[str]) -> str:
        return last4(match.group(0))

    text = _SERIAL_JSON_RE.sub(_serial_json, text)
    return _SERIAL_BARE_RE.sub(_serial_bare, text)


def redact_line(line: str, secrets: Sequence[str], serials: Sequence[str] = ()) -> str:
    text = line
    held: list[str] = []

    def hold(match: re.Match[str]) -> str:
        held.append(match.group(1))
        return f"LAST4HOLD{len(held) - 1}X"

    for serial in serials:
        if serial and serial in text:
            text = text.replace(serial, last4(serial))
    text = redact_patterns(text)
    text = re.sub(r"last4=([A-Za-z0-9]{1,4})", hold, text)
    text = _EMAIL_RE.sub("***@***", text)
    for secret in secrets:
        if secret and secret in text:
            text = text.replace(secret, "***")
    text = _IPV4_RE.sub("***", text)
    text = _NETID_FILE_RE.sub("***", text)
    text = _NETID_RE.sub("***", text)
    for index, value in enumerate(held):
        text = text.replace(f"LAST4HOLD{index}X", f"last4={value}")
    return text


def _line(status: str, name: str, reason: str) -> str:
    return f"{status} {name}: {reason}"


def check_archive(
    conn: sqlite3.Connection,
    inbox_dir: Path,
) -> tuple[str, str]:
    tables = _tables(conn)
    if "print_jobs" not in tables:
        return "FAIL", "print_jobs table is missing"
    job = conn.execute(
        """SELECT job_id, end_time, start_time FROM print_jobs
           ORDER BY COALESCE(end_time, start_time) DESC, job_id DESC
           LIMIT 1"""
    ).fetchone()
    if job is None:
        return "WARN", "no print jobs recorded yet"
    if "gcode_archives" not in tables:
        return "FAIL", "gcode_archives table is missing"
    archive = conn.execute(
        "SELECT file_sha256, archive_path FROM gcode_archives WHERE job_id = ?",
        (job["job_id"],),
    ).fetchone()
    if archive is None or not archive["file_sha256"]:
        return "FAIL", f"latest job {job['job_id']} has no archive row"
    sha = str(archive["file_sha256"]).strip().lower()
    path = Path(inbox_dir) / RESEARCH_DIRNAME / f"{sha}.gcode.3mf"
    if not path.is_file():
        return "FAIL", f"archive file missing at {path} sha={sha12(sha)}"
    actual = sha256_file(path)
    if actual != sha:
        return "FAIL", f"sha mismatch stored={sha12(sha)} recomputed={sha12(actual)}"
    return "PASS", f"latest archive sha={sha12(sha)} matches file_sha256"


def check_job_end_actuals(conn: sqlite3.Connection) -> tuple[str, str]:
    cols = _columns(conn, "print_jobs")
    needed = {
        "progress_pct_at_end",
        "actual_printer_serial",
        "actual_filament_type",
        "sliced_filament_type",
        "declared_printer_serial",
    }
    missing_cols = sorted(needed - cols)
    if missing_cols:
        return "FAIL", "missing columns " + ",".join(missing_cols)
    job = conn.execute(
        """SELECT progress_pct_at_end, actual_printer_serial, actual_filament_type,
                  sliced_filament_type, declared_printer_serial, printer_serial
           FROM print_jobs
           WHERE final_state IS NOT NULL
           ORDER BY end_time DESC, job_id DESC
           LIMIT 1"""
    ).fetchone()
    if job is None:
        return "WARN", "no finished job yet"
    progress = job["progress_pct_at_end"]
    actual_serial = job["actual_printer_serial"]
    actual_filament = job["actual_filament_type"]
    declared = job["declared_printer_serial"] or job["printer_serial"]
    sliced = job["sliced_filament_type"]
    parts = [
        f"progress_pct_at_end={'present' if progress is not None else 'missing'}",
        (
            "actual_printer_serial="
            + ("present" if actual_serial else "missing")
            + f" last4={last4(actual_serial)}"
            + (
                " matches declared"
                if actual_serial and declared and str(actual_serial) == str(declared)
                else " differs from declared"
                if actual_serial and declared
                else " declared missing"
            )
        ),
        (
            "actual_filament_type="
            + ("present" if actual_filament else "missing")
            + (
                " matches sliced"
                if actual_filament and sliced and str(actual_filament) == str(sliced)
                else " differs from sliced"
                if actual_filament and sliced
                else " sliced missing"
            )
        ),
    ]
    reason = "; ".join(parts)
    if progress is None or not actual_serial or not actual_filament:
        return "FAIL", reason
    if (declared and str(actual_serial) != str(declared)) or (
        sliced and str(actual_filament) != str(sliced)
    ):
        return "WARN", reason
    return "PASS", reason


def check_cancel_reason(
    db_path: Path,
    conn: sqlite3.Connection,
    *,
    write_test: bool,
) -> tuple[str, str]:
    cols = _columns(conn, "print_jobs")
    if "cancel_reason" not in cols:
        return "FAIL", "cancel_reason column is missing"
    stored = conn.execute(
        "SELECT COUNT(*) FROM print_jobs WHERE cancel_reason IS NOT NULL AND cancel_reason != ''"
    ).fetchone()[0]
    if not write_test:
        if stored:
            return "PASS", f"{int(stored)} job(s) have a cancel_reason stored"
        return "WARN", "no job has a cancel_reason stored yet"
    before = conn.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0]
    write_conn: Optional[sqlite3.Connection] = None
    read_back = None
    try:
        write_conn = sqlite3.connect(db_path, timeout=5.0)
        write_conn.isolation_level = None
        write_conn.execute("BEGIN")
        write_conn.execute(
            """INSERT INTO print_jobs (job_id, printer_serial, printer_ip, start_time, final_state)
               VALUES (?, ?, ?, ?, ?)""",
            (
                WRITE_TEST_JOB_ID,
                "SELF",
                "0.0.0.0",
                datetime.now(timezone.utc).isoformat(),
                "CANCELED",
            ),
        )
        write_conn.execute(
            "UPDATE print_jobs SET cancel_reason = ? WHERE job_id = ?",
            (WRITE_TEST_REASON, WRITE_TEST_JOB_ID),
        )
        read_back = write_conn.execute(
            "SELECT cancel_reason FROM print_jobs WHERE job_id = ?",
            (WRITE_TEST_JOB_ID,),
        ).fetchone()
        write_conn.execute("ROLLBACK")
    except sqlite3.Error as exc:
        if write_conn is not None:
            try:
                write_conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        return "FAIL", f"write-test failed: {type(exc).__name__}"
    finally:
        if write_conn is not None:
            write_conn.close()
    try:
        verify = connect_readonly(db_path)
        try:
            leftover = verify.execute(
                "SELECT COUNT(*) FROM print_jobs WHERE job_id = ?",
                (WRITE_TEST_JOB_ID,),
            ).fetchone()[0]
            after = verify.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0]
        finally:
            verify.close()
    except sqlite3.Error as exc:
        return "FAIL", f"write-test failed: {type(exc).__name__}"
    if leftover or after != before:
        return "FAIL", "write-test left a trace in the database"
    if not read_back or read_back[0] != WRITE_TEST_REASON:
        return "FAIL", "write-test could not read back the cancel reason"
    return "PASS", "write-test saved and rolled back a cancel reason; no trace left"


def _poll_interval_s(config: Mapping[str, object]) -> Optional[float]:
    web = config.get("web")
    if not isinstance(web, dict) or "poll_interval_s" not in web:
        return None
    raw = web.get("poll_interval_s")
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            return None
    return None


def check_polling(
    conn: sqlite3.Connection,
    config: Mapping[str, object],
    now: datetime,
) -> tuple[str, str]:
    tables = _tables(conn)
    if "station_runtime" not in tables:
        return "FAIL", "station_runtime table is missing"
    runtime = conn.execute("SELECT last_seen_at FROM station_runtime WHERE id = 1").fetchone()
    last_seen = _aware(parse_ts(runtime["last_seen_at"])) if runtime is not None else None
    window = HEARTBEAT_WINDOW_S
    parts: list[str] = []
    status = "PASS"
    if last_seen is None:
        status = "FAIL"
        parts.append("heartbeat last_seen_at is missing")
    else:
        age = (now - last_seen).total_seconds()
        parts.append(f"heartbeat age {int(age)}s")
        if age > window:
            status = "FAIL"
            parts.append(f"heartbeat older than {int(window)}s")
    printers = config.get("printers") if isinstance(config.get("printers"), list) else []
    serials: list[str] = []
    if isinstance(printers, list):
        for printer in printers:
            if isinstance(printer, dict) and isinstance(printer.get("serial"), str) and printer.get("serial"):
                serials.append(str(printer["serial"]))
    if "printer_link" not in tables:
        status = "FAIL"
        parts.append("printer_link table is missing")
    elif not serials:
        if status == "PASS":
            status = "WARN"
        parts.append("no printers listed in config")
    else:
        stale: list[str] = []
        missing: list[str] = []
        for serial in serials:
            row = conn.execute(
                "SELECT connected, last_message_at, last_connect_at FROM printer_link WHERE printer_serial = ?",
                (serial,),
            ).fetchone()
            label = last4(serial)
            if row is None:
                missing.append(label)
                continue
            seen = _aware(parse_ts(row["last_message_at"] or row["last_connect_at"]))
            connected = bool(row["connected"]) if row["connected"] is not None else False
            recent = seen is not None and (now - seen).total_seconds() <= window
            if not connected or not recent:
                stale.append(label)
        if missing:
            status = "FAIL"
            parts.append("printer_link missing last4 " + ",".join(missing))
        if stale:
            status = "FAIL"
            parts.append("printer_link stale last4 " + ",".join(stale))
        if not missing and not stale:
            parts.append(f"{len(serials)} printer(s) connected recently")
    return status, "; ".join(parts)


def _parse_log_ts(line: str) -> Optional[datetime]:
    match = _LOG_TS_RE.match(line)
    if not match:
        return None
    raw = match.group(1).replace(",", ".")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone(timezone.utc)


def check_log_errors(log_path: Path, now: datetime) -> tuple[str, str]:
    if not log_path.is_file():
        return "FAIL", f"log not found at {log_path}"
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return "FAIL", f"could not read log at {log_path}: {exc}"
    cutoff = now - LOG_WINDOW
    hits: list[str] = []
    current_ts: Optional[datetime] = None
    for raw in text.splitlines():
        parsed = _parse_log_ts(raw)
        if parsed is not None:
            current_ts = parsed
        in_window = current_ts is not None and current_ts >= cutoff
        if not in_window:
            continue
        if "ERROR" in raw or "Traceback" in raw:
            summary = " ".join(raw.split())
            hits.append(summary[:200])
    count = len(hits)
    shown = hits[:MAX_LOG_SUMMARIES]
    extra = f"; showing {len(shown)}" if shown else ""
    reason = f"{count} ERROR/Traceback line(s) in the last 24h{extra}"
    if shown:
        reason = reason + " | " + " || ".join(shown)
    if count == 0:
        return "PASS", reason
    return "WARN", reason


def check_audit_unresolved(
    db_path: Path,
    conn: sqlite3.Connection,
) -> tuple[str, str]:
    cols = _columns(conn, "print_jobs")
    if "audit_selected" not in cols:
        return "FAIL", "audit_selected column is missing"
    runtime = None
    first_started = None
    if "station_runtime" in _tables(conn):
        runtime_cols = _columns(conn, "station_runtime")
        fields = "started_at"
        if "first_started_at" in runtime_cols:
            fields += ", first_started_at"
        runtime = conn.execute(f"SELECT {fields} FROM station_runtime WHERE id = 1").fetchone()
        if runtime is not None:
            raw = None
            if "first_started_at" in runtime.keys() and runtime["first_started_at"]:
                raw = runtime["first_started_at"]
            else:
                raw = runtime["started_at"]
            first_started = _aware(parse_ts(raw if isinstance(raw, str) else None))
    if first_started is None:
        pre = conn.execute(
            """SELECT COUNT(*) FROM print_jobs
               WHERE audit_selected = 1 AND final_state IS NOT NULL"""
        ).fetchone()[0]
    else:
        pre = conn.execute(
            """SELECT COUNT(*) FROM print_jobs
               WHERE audit_selected = 1 AND final_state IS NOT NULL
                 AND start_time IS NOT NULL AND start_time < ?""",
            (first_started.isoformat(),),
        ).fetchone()[0]
    queue = 0
    if "audit_labels" in _tables(conn):
        queue = conn.execute(
            """SELECT COUNT(*) FROM print_jobs
               LEFT JOIN audit_labels ON audit_labels.job_id = print_jobs.job_id
               WHERE print_jobs.audit_selected = 1
                 AND print_jobs.final_state IS NOT NULL
                 AND audit_labels.job_id IS NULL"""
        ).fetchone()[0]
    grouped = list_unresolved(db_path)
    counts = {reason: len(rows) for reason, rows in grouped.items()}
    unresolved_text = (
        ", ".join(f"{reason}={counts[reason]}" for reason in sorted(counts))
        if counts
        else "none"
    )
    reason = (
        f"pre-existing audit_selected=1 count {int(pre)}; "
        f"queue size {int(queue)}; unresolved {unresolved_text}"
    )
    if int(pre) > 0:
        return "WARN", reason
    if "unresolved_reason" not in cols:
        return "FAIL", "unresolved_reason column is missing"
    return "PASS", reason


def check_snapshots(
    conn: Optional[sqlite3.Connection],
    config: Mapping[str, object],
    *,
    db_path: Path,
    inbox_dir: Path,
    now: datetime,
) -> tuple[str, str]:
    """Read-only check for station camera snapshots (no DB or disk writes)."""
    raw_cfg = config.get("snapshots")
    if not isinstance(raw_cfg, Mapping) or raw_cfg.get("enabled") is not True:
        return "INFO", "disabled"

    raw_dir = raw_cfg.get("dir")
    if isinstance(raw_dir, str) and raw_dir.strip():
        snap_dir = Path(raw_dir.strip())
        if not snap_dir.is_absolute():
            snap_dir = db_path.parent / snap_dir
    else:
        snap_dir = db_path.parent / DEFAULT_SNAPSHOT_DIRNAME

    dir_error = validate_snapshot_dir(snap_dir, db_path=db_path, inbox_dir=inbox_dir)
    if dir_error is not None:
        return "FAIL", f"enabled=true; {dir_error}"

    probe = snap_dir
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    if not os.access(probe, os.W_OK):
        return "FAIL", "enabled=true; dir_writable=no"

    if conn is None:
        return "FAIL", "enabled=true; dir_writable=yes; database missing"
    if "job_snapshots" not in _tables(conn):
        return "FAIL", "enabled=true; dir_writable=yes; job_snapshots table missing"

    cutoff = now - LOG_WINDOW
    ok_count = 0
    failed_count = 0
    for row in conn.execute("SELECT status, captured_at FROM job_snapshots"):
        ts = _aware(parse_ts(row["captured_at"] if isinstance(row["captured_at"], str) else None))
        if ts is None or ts < cutoff:
            continue
        if row["status"] == "ok":
            ok_count += 1
        elif row["status"] == "failed":
            failed_count += 1

    attempts = ok_count + failed_count
    reason = f"enabled=true; dir_writable=yes; last_24h ok={ok_count} failed={failed_count}"
    if attempts >= 3 and (ok_count == 0 or failed_count * 4 > attempts):
        return "WARN", reason
    return "PASS", reason


def secrets_leaked(report: str, secrets: Sequence[str]) -> list[str]:
    leaked: list[str] = []
    scanned = re.sub(r"last4=[A-Za-z0-9]{1,4}", "last4=XXXX", report)
    for secret in secrets:
        if secret and secret in scanned:
            leaked.append(secret)
    if (
        _EMAIL_RE.search(scanned)
        or _IPV4_RE.search(scanned)
        or _NETID_RE.search(scanned)
        or _NETID_FILE_RE.search(scanned)
        or _BLOB_RE.search(scanned)
        or _SECRET_KV_LEAK_RE.search(scanned)
        or _SERIAL_JSON_LEAK_RE.search(scanned)
        or _SERIAL_BARE_RE.search(scanned)
        or _URL_TOKEN_LEAK_RE.search(scanned)
    ):
        leaked.append("pattern")
    return leaked


def run_checks(
    *,
    db_path: Path,
    log_path: Path,
    config_path: Path,
    inbox_dir: Optional[Path] = None,
    write_test: bool = False,
    now: Optional[datetime] = None,
) -> tuple[list[str], int]:
    stamp = _now(now)
    loaded, config_error = load_config(config_path)
    config: dict[str, object] = loaded or {}
    config_ok = loaded is not None
    web = config.get("web") if isinstance(config.get("web"), dict) else {}
    resolved_inbox = inbox_dir
    if resolved_inbox is None:
        raw_inbox = web.get("inbox_dir") if isinstance(web, dict) else None
        resolved_inbox = Path(str(raw_inbox)) if raw_inbox else DEFAULT_INBOX

    lines: list[str] = []
    conn: Optional[sqlite3.Connection] = None
    db_ok = db_path.is_file()
    if not config_ok:
        lines.append(_line("FAIL", "config", config_error or f"not found at {config_path}"))
    else:
        lines.append(_line("PASS", "config", f"opened {config_path}"))
        poll = _poll_interval_s(config)
        if poll is None:
            lines.append(_line("INFO", "poll_interval_s", "unset"))
        else:
            lines.append(_line("INFO", "poll_interval_s", str(int(poll))))
    if not db_ok:
        missing = f"database not found at {db_path}"
        lines.append(_line("FAIL", "database", f"not found at {db_path}"))
        lines.append(_line("FAIL", "latest archive", missing))
        lines.append(_line("FAIL", "job-end actuals", missing))
        lines.append(_line("FAIL", "cancel reason", missing))
        lines.append(_line("FAIL", "service polling", missing))
    else:
        try:
            conn = connect_readonly(db_path)
        except sqlite3.Error as exc:
            db_ok = False
            lines.append(_line("FAIL", "database", f"could not open {db_path}: {type(exc).__name__}"))

    secrets, serials = collect_redaction_values(config, conn)

    if conn is not None:
        try:
            lines.append(_line("PASS", "database", f"opened {db_path}"))
            status, reason = check_archive(conn, resolved_inbox)
            lines.append(_line(status, "latest archive", reason))
            status, reason = check_job_end_actuals(conn)
            lines.append(_line(status, "job-end actuals", reason))
            status, reason = check_cancel_reason(db_path, conn, write_test=write_test)
            lines.append(_line(status, "cancel reason", reason))
            status, reason = check_polling(conn, config, stamp)
            lines.append(_line(status, "service polling", reason))
        except sqlite3.Error as exc:
            lines.append(
                _line("FAIL", "database checks", f"query failed on {db_path}: {type(exc).__name__}")
            )

    if not config_ok:
        lines.append(_line("FAIL", "recent log errors", "skipped because config is missing or invalid"))
    else:
        status, reason = check_log_errors(log_path, stamp)
        lines.append(_line(status, "recent log errors", reason))

    if conn is not None:
        try:
            status, reason = check_audit_unresolved(db_path, conn)
            lines.append(_line(status, "audit and unresolved", reason))
        except sqlite3.Error as exc:
            lines.append(
                _line(
                    "FAIL",
                    "audit and unresolved",
                    f"query failed on {db_path}: {type(exc).__name__}",
                )
            )
    elif not db_ok:
        lines.append(
            _line("FAIL", "audit and unresolved", f"database not found at {db_path}")
        )

    if config_ok:
        try:
            status, reason = check_snapshots(
                conn, config, db_path=db_path, inbox_dir=resolved_inbox, now=stamp
            )
            lines.append(_line(status, "snapshots", reason))
        except sqlite3.Error as exc:
            lines.append(
                _line("FAIL", "snapshots", f"query failed on {db_path}: {type(exc).__name__}")
            )

    if conn is not None:
        conn.close()
        conn = None

    redacted = [redact_line(line, secrets, serials) for line in lines]
    leaked = secrets_leaked("\n".join(redacted), list(secrets) + list(serials))
    if leaked or not config_ok:
        redacted.append("secrets check: FAIL")
    else:
        redacted.append("secrets check: PASS")

    failed = any(line.startswith("FAIL") or line.startswith("WARN") for line in redacted)
    if redacted[-1] != "secrets check: PASS":
        failed = True
    return redacted, (1 if failed else 0)


def format_report(lines: Sequence[str]) -> str:
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Station self-check report")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--log", default=str(DEFAULT_LOG))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--inbox", default=None)
    parser.add_argument(
        "--write-test",
        action="store_true",
        help="Write and roll back a synthetic cancel reason. Leaves no trace.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    inbox = Path(args.inbox) if args.inbox else None
    try:
        lines, code = run_checks(
            db_path=Path(args.db),
            log_path=Path(args.log),
            config_path=Path(args.config),
            inbox_dir=inbox,
            write_test=bool(args.write_test),
        )
    except Exception as exc:  # noqa: BLE001 — the command must not crash
        db_path = Path(args.db)
        log_path = Path(args.log)
        config_path = Path(args.config)
        loaded, _error = load_config(config_path)
        if loaded is None:
            print(f"FAIL self-check: {type(exc).__name__}")
            print("secrets check: FAIL")
            return 1
        conn: Optional[sqlite3.Connection] = None
        try:
            if db_path.is_file():
                conn = connect_readonly(db_path)
            secrets, serials = collect_redaction_values(loaded, conn)
        except sqlite3.Error:
            secrets, serials = collect_redaction_values(loaded, None)
        finally:
            if conn is not None:
                conn.close()
        detail = redact_line(f"{type(exc).__name__}: {exc}", secrets, serials)
        if isinstance(exc, sqlite3.Error) or not db_path.is_file():
            print(f"FAIL self-check: {detail} (looked for {db_path})")
        elif not log_path.is_file():
            print(f"FAIL self-check: {detail} (looked for {log_path})")
        else:
            print(f"FAIL self-check: {detail}")
        print("secrets check: FAIL")
        return 1
    print(format_report(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
