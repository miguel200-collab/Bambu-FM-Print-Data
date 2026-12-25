"""
database.py — SQLite helpers for the MakerLAB print-failure dataset.

All SQL lives here; no other module should touch the database directly.

Migrations are strictly ADDITIVE (new columns/tables only — never drop, rename
or rewrite existing data), because print_dataset.db exists only on the lab laptop.

Data eras
---------
Every print job and upload is stamped with an ``era``:

  era 1  everything collected before the "Label my print" web page went live.
         Its popup labels were routinely mass-clicked, so it is quarantined:
         used for the audit write-up and pipeline tests, never for training.
  era 2  everything collected after launch (human labels via the web page, plus
         the printer's own verdict).

Old rows are backfilled to era 1 when the column is first added. New rows get the
era set with ``set_current_era`` (main.py reads it from config ``labels.era``);
it defaults to 1 so nothing is ever counted as "clean" by accident.
"""

import hmac
import json
import logging
import random
import secrets
import sqlite3
import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, cast

from station import families
from station.gcode_features import CURATED_COLUMNS, EXTRACTOR_VERSION
from station.matching import AMBIGUOUS, JobMatch, is_calibration_job, normalize_netid, parse_ts, pick_upload

log = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "print_dataset.db"

# Era stamped on newly created rows (see module docstring).
_current_era = 1

# A finished print can be labeled for this long after it ended.
LABEL_WINDOW_DAYS = 14

DEFAULT_AUDIT_RATE = 0.2
_audit_rate = DEFAULT_AUDIT_RATE
_audit_rng: random.Random = random.Random()

_CREATE_PRINT_JOBS = """
CREATE TABLE IF NOT EXISTS print_jobs (
    job_id          TEXT PRIMARY KEY,
    printer_serial  TEXT NOT NULL,
    printer_ip      TEXT NOT NULL,
    subtask_name    TEXT,
    gcode_file      TEXT,
    start_time      TEXT,
    end_time        TEXT,
    final_state     TEXT,
    print_error     INTEGER,
    nozzle_temper   REAL,
    bed_temper      REAL,
    filament_type   TEXT,
    user_label      INTEGER,
    label_time      TEXT,
    label_source    TEXT,            -- 'popup' | 'web' | 'email'
    era             INTEGER,         -- 1 = quarantined, 2 = clean era
    layer_height    REAL,
    infill_density  REAL,
    wall_loops      INTEGER,
    progress_pct_at_end     INTEGER,  -- last mc_percent when the job ended
    layer_num_at_end        INTEGER,  -- last layer_num when the job ended
    total_layer_num         INTEGER,  -- total layers reported by the printer
    actual_printer_serial   TEXT,     -- MQTT monitor that saw the end report
    actual_filament_type    TEXT,     -- loaded tray / external spool at end
    sliced_filament_type    TEXT,     -- slicer filament from the matched upload
    declared_printer_serial TEXT,     -- student target, or the printer the file was pushed to
    cancel_reason           TEXT,     -- machine code for a failed/canceled human label
    cancel_reason_text      TEXT,     -- stripped note, only when cancel_reason is other
    audit_selected          INTEGER,  -- NULL = not yet rolled, 0 = skipped, 1 = picked
    audit_selected_at       TEXT,     -- when the one-time audit pick ran
    unresolved_reason       TEXT,     -- non-final reason when the job never reached FINISH/FAILED/CANCELED
    unresolved_detail       TEXT,     -- evidence checked for that reason
    unresolved_at           TEXT      -- when the sweep first marked the job
);
"""

_CREATE_AUDIT_LABELS = """
CREATE TABLE IF NOT EXISTS audit_labels (
    job_id                   TEXT PRIMARY KEY,
    audit_label              INTEGER NOT NULL,  -- 0 = succeeded, 1 = failed
    audit_cancel_reason      TEXT,
    audit_cancel_reason_text TEXT,
    audit_labeled_at         TEXT NOT NULL,
    audit_labeler_id         TEXT NOT NULL
);
"""

_CREATE_UPLOADS = """
CREATE TABLE IF NOT EXISTS uploads (
    upload_id           TEXT PRIMARY KEY,
    blob_key            TEXT NOT NULL,
    student_name        TEXT,
    original_filename   TEXT,
    renamed_filename    TEXT,
    target_printer      TEXT,
    printer_serial      TEXT,
    upload_status       TEXT NOT NULL,   -- 'pending' | 'uploading' | 'done' | 'failed'
    error_message       TEXT,
    received_at         TEXT,
    uploaded_at         TEXT,
    era                 INTEGER,
    -- identity of the submitted file (filled by the feature pipeline)
    file_sha256         TEXT,            -- exact same file
    gcode_md5           TEXT,            -- same sliced toolpath
    design_family_id    TEXT,            -- "same thing, tweaked" (per student)
    attempt_index       INTEGER,         -- 1 = first upload of the family
    config_diff         TEXT,            -- JSON: settings changed vs. previous attempt
    blob_deleted        INTEGER          -- 1 once the Vercel blob was deleted after archiving
);
"""

_CREATE_DESIGN_FAMILIES = """
CREATE TABLE IF NOT EXISTS design_families (
    family_id        TEXT PRIMARY KEY,
    student_name     TEXT NOT NULL,      -- normalized NetID: families never span students
    created_at       TEXT NOT NULL,
    last_upload_at   TEXT NOT NULL,
    fingerprint_json TEXT NOT NULL,      -- names/area/bbox/max_z of the LATEST upload
    upload_count     INTEGER NOT NULL
);
"""


def _create_file_features_sql() -> str:
    # One row per distinct file (keyed by sha256); the promoted columns come from
    # gcode_features.CURATED_COLUMNS, everything else lives in raw_json.
    cols = ",\n    ".join(f"{name} {sql_type}" for name, sql_type in CURATED_COLUMNS.items())
    return f"""
CREATE TABLE IF NOT EXISTS file_features (
    file_sha256        TEXT PRIMARY KEY,
    gcode_md5          TEXT,
    extractor_version  INTEGER NOT NULL,
    extracted_at       TEXT NOT NULL,
    is_sliced          INTEGER NOT NULL,
    error              TEXT,
    plate_count        INTEGER,
    {cols},
    raw_json           TEXT
);
"""

_CREATE_STATION_RUNTIME = """
CREATE TABLE IF NOT EXISTS station_runtime (
    id               INTEGER PRIMARY KEY CHECK (id = 1),
    started_at       TEXT NOT NULL,
    last_seen_at     TEXT NOT NULL,
    first_started_at TEXT
);
"""

_CREATE_STATION_GAPS = """
CREATE TABLE IF NOT EXISTS station_gaps (
    gap_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    gap_start  TEXT NOT NULL,
    gap_end    TEXT NOT NULL
);
"""

_CREATE_PRINTER_LINK = """
CREATE TABLE IF NOT EXISTS printer_link (
    printer_serial     TEXT PRIMARY KEY,
    last_message_at    TEXT,
    last_connect_at    TEXT,
    last_disconnect_at TEXT,
    connected          INTEGER,
    last_gcode_state   TEXT,
    last_subtask_name  TEXT,
    last_mc_percent    INTEGER,
    last_error         TEXT
);
"""

_CREATE_JOB_SNAPSHOTS = """
CREATE TABLE IF NOT EXISTS job_snapshots (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      TEXT NOT NULL,
    trigger     TEXT NOT NULL CHECK (trigger IN ('first_layer', 'mid', 'end')),
    captured_at TEXT NOT NULL,
    layer_num   INTEGER,
    mc_percent  INTEGER,
    gcode_state TEXT,
    path        TEXT,
    sha256      TEXT,
    bytes       INTEGER,
    status      TEXT NOT NULL CHECK (status IN ('ok', 'failed', 'deleted')),
    error       TEXT,
    UNIQUE(job_id, trigger)
);
"""

VALID_MODEL_LABELS: tuple[str, ...] = (
    "success",
    "real_failure",
    "cancel_no_failure",
    "unclear",
)

_CREATE_MODEL_LABELS = """
CREATE TABLE IF NOT EXISTS model_labels (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id         TEXT NOT NULL,
    model          TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    label          TEXT NOT NULL CHECK (label IN ('success', 'real_failure', 'cancel_no_failure', 'unclear')),
    confidence     REAL CHECK (
        confidence IS NULL
        OR (confidence = confidence AND confidence >= 0.0 AND confidence <= 1.0)
    ),
    rationale      TEXT,
    created_at     TEXT NOT NULL
);
"""

_CREATE_GCODE_ARCHIVES = """
CREATE TABLE IF NOT EXISTS gcode_archives (
    archive_id         TEXT PRIMARY KEY,
    upload_id          TEXT NOT NULL,
    job_id             TEXT,
    file_sha256        TEXT NOT NULL,
    archive_path       TEXT NOT NULL,
    inbox_path         TEXT,
    archive_file_size  INTEGER,
    archived_at        TEXT NOT NULL,
    linked_at          TEXT
);
"""

# Columns added after the first release. (table -> {column: sqlite type})
_COLUMN_MIGRATIONS: dict[str, dict[str, str]] = {
    "print_jobs": {
        "print_error": "INTEGER",
        "label_source": "TEXT",
        "era": "INTEGER",
        "progress_pct_at_end": "INTEGER",
        "layer_num_at_end": "INTEGER",
        "total_layer_num": "INTEGER",
        "actual_printer_serial": "TEXT",
        "actual_filament_type": "TEXT",
        "sliced_filament_type": "TEXT",
        "declared_printer_serial": "TEXT",
        "cancel_reason": "TEXT",
        "cancel_reason_text": "TEXT",
        "audit_selected": "INTEGER",
        "audit_selected_at": "TEXT",
        "unresolved_reason": "TEXT",
        "unresolved_detail": "TEXT",
        "unresolved_at": "TEXT",
    },
    "uploads": {
        "era": "INTEGER",
        "file_sha256": "TEXT",
        "gcode_md5": "TEXT",
        "design_family_id": "TEXT",
        "attempt_index": "INTEGER",
        "config_diff": "TEXT",
        "blob_deleted": "INTEGER",
        "archive_path": "TEXT",
        "blob_url": "TEXT",
        "archive_file_size": "INTEGER",
        "label_token": "TEXT",
    },
    "file_features": dict(CURATED_COLUMNS),
    "station_runtime": {
        "first_started_at": "TEXT",
    },
}

_INDEX_MIGRATIONS: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_uploads_done_undeleted "
    "ON uploads(upload_status, blob_deleted)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_gcode_archives_job "
    "ON gcode_archives(job_id) WHERE job_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_gcode_archives_upload "
    "ON gcode_archives(upload_id)",
    "CREATE INDEX IF NOT EXISTS idx_gcode_archives_sha "
    "ON gcode_archives(file_sha256)",
    "CREATE INDEX IF NOT EXISTS idx_print_jobs_unresolved "
    "ON print_jobs(unresolved_reason) WHERE unresolved_reason IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_job_snapshots_job "
    "ON job_snapshots(job_id)",
    "CREATE INDEX IF NOT EXISTS idx_job_snapshots_captured "
    "ON job_snapshots(captured_at)",
    "CREATE INDEX IF NOT EXISTS idx_model_labels_job "
    "ON model_labels(job_id)",
)

# One-off backfills, run ONLY at the moment the column is first added, so they
# can never overwrite data written later.
_BACKFILLS: dict[tuple[str, str], str] = {
    ("print_jobs", "label_source"):
        "UPDATE print_jobs SET label_source = 'popup' WHERE user_label IS NOT NULL",
    ("print_jobs", "era"): "UPDATE print_jobs SET era = 1",
    ("uploads", "era"): "UPDATE uploads SET era = 1",
    # Every upload archived before this column existed had its blob deleted (a
    # failed delete was never recorded), so treat them as deleted: otherwise a
    # student re-uploading an old filename would be mistaken for a duplicate.
    ("uploads", "blob_deleted"): "UPDATE uploads SET blob_deleted = 1 WHERE upload_status = 'done'",
    # Jobs that already finished before this column existed were never offered
    # for audit. Mark them skipped so the first startup does not roll the
    # historical dataset. Only runs when the column is first added.
    ("print_jobs", "audit_selected"):
        "UPDATE print_jobs SET audit_selected = 0 "
        "WHERE final_state IS NOT NULL AND audit_selected IS NULL",
    ("station_runtime", "first_started_at"):
        "UPDATE station_runtime SET first_started_at = started_at "
        "WHERE first_started_at IS NULL",
}


def set_current_era(era: int) -> None:
    """Set the era stamped on newly created jobs/uploads (from config ``labels.era``)."""
    global _current_era
    _current_era = int(era)
    log.info("Data era for new rows: %d", _current_era)


def get_current_era() -> int:
    return _current_era


def set_audit_rate(rate: float) -> None:
    """Set the share of finished jobs picked for a second label (from config)."""
    global _audit_rate
    value = float(rate)
    if value < 0.0:
        value = 0.0
    elif value > 1.0:
        value = 1.0
    _audit_rate = value
    log.info("Audit selection rate: %s", _audit_rate)


def get_audit_rate() -> float:
    return _audit_rate


def set_audit_rng(rng: random.Random) -> None:
    """Replace the RNG used for audit selection. Tests inject a seeded Random."""
    global _audit_rng
    _audit_rng = rng


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, and always close (unlike sqlite3's CM)."""
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        # WAL lets multiple printer threads write concurrently without "database is
        # locked" errors; busy_timeout is a second safety net at the engine level.
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create the database and tables if they don't already exist, and apply
    lightweight column migrations for databases created by older versions."""
    with _connect() as conn:
        conn.execute(_CREATE_PRINT_JOBS)
        conn.execute(_CREATE_UPLOADS)
        conn.execute(_CREATE_DESIGN_FAMILIES)
        conn.execute(_create_file_features_sql())
        conn.execute(_CREATE_GCODE_ARCHIVES)
        conn.execute(_CREATE_AUDIT_LABELS)
        conn.execute(_CREATE_STATION_RUNTIME)
        conn.execute(_CREATE_STATION_GAPS)
        conn.execute(_CREATE_PRINTER_LINK)
        conn.execute(_CREATE_JOB_SNAPSHOTS)
        conn.execute(_CREATE_MODEL_LABELS)
        _migrate(conn)
    log.info("Database initialised at %s", DB_PATH)


def _migrate(conn: sqlite3.Connection) -> None:
    """Add any columns missing from older databases (idempotent, additive only)."""
    for table, wanted in _COLUMN_MIGRATIONS.items():
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for col, col_type in wanted.items():
            if col in existing:
                continue
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
            log.info("Migrated database: added column %s.%s", table, col)
            backfill = _BACKFILLS.get((table, col))
            if backfill:
                conn.execute(backfill)
                log.info("Migrated database: backfilled %s.%s", table, col)
            if table == "uploads" and col == "label_token":
                _backfill_label_tokens(conn)
    _migrate_model_labels_check(conn)
    for ddl in _INDEX_MIGRATIONS:
        conn.execute(ddl)


def _migrate_model_labels_check(conn: sqlite3.Connection) -> None:
    """Rebuild ``model_labels`` if its CHECK lacks ``confidence = confidence`` (idempotent)."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'model_labels'"
    ).fetchone()
    if row is None or not isinstance(row["sql"], str):
        return
    if "confidence = confidence" in row["sql"]:
        return
    conn.execute("DROP TABLE IF EXISTS model_labels_new")
    conn.execute(
        _CREATE_MODEL_LABELS.replace(
            "CREATE TABLE IF NOT EXISTS model_labels",
            "CREATE TABLE model_labels_new",
        )
    )
    conn.execute(
        """INSERT INTO model_labels_new
               (id, job_id, model, prompt_version, label, confidence, rationale, created_at)
           SELECT id, job_id, model, prompt_version, label, confidence, rationale, created_at
           FROM model_labels"""
    )
    conn.execute("DROP TABLE model_labels")
    conn.execute("ALTER TABLE model_labels_new RENAME TO model_labels")
    log.info("Migrated database: updated model_labels confidence CHECK constraint")


def _new_label_token() -> str:
    return secrets.token_urlsafe(32)


def _backfill_label_tokens(conn: sqlite3.Connection) -> None:
    """Give every upload row an unguessable label token (idempotent)."""
    rows = conn.execute(
        "SELECT upload_id FROM uploads WHERE label_token IS NULL OR label_token = ''"
    ).fetchall()
    for row in rows:
        conn.execute(
            "UPDATE uploads SET label_token = ? WHERE upload_id = ?",
            (_new_label_token(), row["upload_id"]),
        )
    if rows:
        log.info("Migrated database: backfilled label_token on %d upload(s)", len(rows))


def create_job(
    job_id: str,
    printer_serial: str,
    printer_ip: str,
    start_time: str,
    subtask_name: Optional[str] = None,
    gcode_file: Optional[str] = None,
    nozzle_temper: Optional[float] = None,
    bed_temper: Optional[float] = None,
    filament_type: Optional[str] = None,
) -> None:
    """Insert a new print job row when the printer transitions to RUNNING."""
    sql = """
        INSERT OR IGNORE INTO print_jobs
            (job_id, printer_serial, printer_ip, start_time,
             subtask_name, gcode_file, nozzle_temper, bed_temper, filament_type, era)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    with _connect() as conn:
        conn.execute(sql, (
            job_id, printer_serial, printer_ip, start_time,
            subtask_name, gcode_file, nozzle_temper, bed_temper, filament_type,
            _current_era,
        ))
    log.info("[%s] Job created: %s  file=%s", printer_serial, job_id, subtask_name)


def update_job_end(
    job_id: str,
    end_time: str,
    final_state: str,
    subtask_name: Optional[str] = None,
    gcode_file: Optional[str] = None,
    nozzle_temper: Optional[float] = None,
    bed_temper: Optional[float] = None,
    filament_type: Optional[str] = None,
    print_error: Optional[int] = None,
) -> None:
    """
    Fill in end-of-print fields when the printer transitions to FINISH or FAILED.

    Non-None values for the metadata fields overwrite whatever was captured at
    job creation, ensuring the most-recent telemetry snapshot is stored.
    """
    # Build a dynamic SET clause so we only overwrite columns that have a value.
    updates: dict[str, Any] = {"end_time": end_time, "final_state": final_state}
    if subtask_name is not None:
        updates["subtask_name"] = subtask_name
    if gcode_file is not None:
        updates["gcode_file"] = gcode_file
    if nozzle_temper is not None:
        updates["nozzle_temper"] = nozzle_temper
    if bed_temper is not None:
        updates["bed_temper"] = bed_temper
    if filament_type is not None:
        updates["filament_type"] = filament_type
    if print_error is not None:
        updates["print_error"] = print_error

    updates["unresolved_reason"] = None
    updates["unresolved_detail"] = None
    updates["unresolved_at"] = None
    set_clause = ", ".join(f"{col} = ?" for col in updates)
    values = list(updates.values()) + [job_id]

    sql = f"UPDATE print_jobs SET {set_clause} WHERE job_id = ?"
    with _connect() as conn:
        conn.execute(sql, values)
    log.info("Job ended: %s  state=%s", job_id, final_state)


def record_job_end_actuals(
    job_id: str,
    *,
    progress_pct_at_end: Optional[int],
    actual_printer_serial: Optional[str],
    actual_filament_type: Optional[str],
    layer_num_at_end: Optional[int] = None,
    total_layer_num: Optional[int] = None,
) -> None:
    """Store printer-reported end facts. NULL is written when a field is missing.

    Does not touch ``sliced_filament_type``, ``declared_printer_serial``,
    ``filament_type``, or ``printer_serial``.
    """
    sql = """
        UPDATE print_jobs
        SET progress_pct_at_end = ?,
            actual_printer_serial = ?,
            actual_filament_type = ?,
            layer_num_at_end = ?,
            total_layer_num = ?
        WHERE job_id = ?
    """
    with _connect() as conn:
        conn.execute(
            sql,
            (
                progress_pct_at_end,
                actual_printer_serial,
                actual_filament_type,
                layer_num_at_end,
                total_layer_num,
                job_id,
            ),
        )
    log.info(
        "Job end actuals: %s  progress=%s  serial=%s  filament=%s  layer=%s/%s",
        job_id, progress_pct_at_end, actual_printer_serial, actual_filament_type,
        layer_num_at_end, total_layer_num,
    )


def fill_declared_job_fields(job_id: str) -> None:
    """Copy the slicer filament and declared printer onto the job if still empty.

    ``sliced_filament_type`` is the slicer setting in the uploaded file, read
    from the matched upload's ``file_features``. Declared printer is
    ``uploads.target_printer`` when that is a real serial, otherwise
    ``uploads.printer_serial`` (the printer the file was pushed to). Ambiguous
    matches leave both columns unchanged. Never overwrites a value already stored.
    """
    job = get_job(job_id)
    if job is None:
        return
    match = find_upload_for_job(job["subtask_name"], job["start_time"])
    if match.upload is None or match.confidence == AMBIGUOUS:
        return
    upload_id = match.upload["upload_id"]
    with _connect() as conn:
        upload = conn.execute(
            """SELECT target_printer, printer_serial, file_sha256
               FROM uploads WHERE upload_id = ?""",
            (upload_id,),
        ).fetchone()
        if upload is None:
            return
        declared_printer: Optional[str] = None
        target = (upload["target_printer"] or "").strip()
        if target and target.lower() != "any":
            declared_printer = target
        elif upload["printer_serial"]:
            declared_printer = str(upload["printer_serial"])
        sliced_filament: Optional[str] = None
        sha = upload["file_sha256"]
        if sha:
            feat = conn.execute(
                "SELECT filament_type, raw_json FROM file_features WHERE file_sha256 = ?",
                (sha,),
            ).fetchone()
            if feat is not None:
                raw_type = feat["filament_type"]
                if isinstance(raw_type, str) and raw_type.strip():
                    sliced_filament = raw_type.strip()
                elif feat["raw_json"]:
                    try:
                        payload = json.loads(feat["raw_json"])
                    except (TypeError, ValueError, json.JSONDecodeError):
                        payload = None
                    if isinstance(payload, dict):
                        curated = payload.get("curated")
                        if isinstance(curated, dict):
                            cand = curated.get("filament_type")
                            if isinstance(cand, str) and cand.strip():
                                sliced_filament = cand.strip()
        current = conn.execute(
            """SELECT sliced_filament_type, declared_printer_serial
               FROM print_jobs WHERE job_id = ?""",
            (job_id,),
        ).fetchone()
        if current is None:
            return
        new_filament = current["sliced_filament_type"] or sliced_filament
        new_printer = current["declared_printer_serial"] or declared_printer
        conn.execute(
            """UPDATE print_jobs
               SET sliced_filament_type = ?, declared_printer_serial = ?
               WHERE job_id = ?""",
            (new_filament, new_printer, job_id),
        )


def get_job(job_id: str) -> Optional[sqlite3.Row]:
    """Return one print job row, or None."""
    with _connect() as conn:
        return conn.execute("SELECT * FROM print_jobs WHERE job_id = ?", (job_id,)).fetchone()


def write_label(
    job_id: str,
    user_label: int,
    label_time: str,
    source: str,
    cancel_reason: Optional[str] = None,
    cancel_reason_text: Optional[str] = None,
) -> bool:
    """
    Write the human label for a completed print job.

    Parameters
    ----------
    job_id      : UUID of the job row.
    user_label  : 0 = print succeeded, 1 = print failed.
    label_time  : ISO-8601 timestamp when the label was given.
    source      : where the label came from: 'popup' | 'web' | 'email'.
    cancel_reason : machine code when user_label is 1; cleared on success.
    cancel_reason_text : stripped note when cancel_reason is other.

    Returns True if a job row was updated, False if the job_id doesn't exist.
    """
    if user_label == 0:
        cancel_reason = None
        cancel_reason_text = None
    sql = """
        UPDATE print_jobs
        SET user_label = ?, label_time = ?, label_source = ?,
            cancel_reason = ?, cancel_reason_text = ?
        WHERE job_id = ?
    """
    with _connect() as conn:
        updated = conn.execute(
            sql,
            (user_label, label_time, source, cancel_reason, cancel_reason_text, job_id),
        ).rowcount
    log.info("Label written: job=%s  label=%d  source=%s  updated=%d",
             job_id, user_label, source, updated)
    return updated > 0


def maybe_select_for_audit(
    job_id: str,
    now: Optional[datetime] = None,
) -> Optional[bool]:
    """Pick a finished job for audit once. Later calls return the stored pick.

    Returns True if the job is selected, False if it was rolled and skipped,
    and None if the job is missing or has not finished.
    """
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat()
    with _connect() as conn:
        job = conn.execute(
            "SELECT job_id, subtask_name, final_state, audit_selected FROM print_jobs WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if job is None or job["final_state"] is None:
            return None
        if job["audit_selected"] is not None:
            return bool(job["audit_selected"])
        if is_calibration_job(job["subtask_name"]):
            conn.execute(
                """UPDATE print_jobs
                   SET audit_selected = 0, audit_selected_at = ?
                   WHERE job_id = ? AND audit_selected IS NULL""",
                (stamp, job_id),
            )
            return False
        selected = 1 if _audit_rng.random() < _audit_rate else 0
        updated = conn.execute(
            """UPDATE print_jobs
               SET audit_selected = ?, audit_selected_at = ?
               WHERE job_id = ? AND audit_selected IS NULL""",
            (selected, stamp, job_id),
        ).rowcount
        if updated:
            log.info("Audit pick: job=%s selected=%d", job_id, selected)
            return bool(selected)
        stored = conn.execute(
            "SELECT audit_selected FROM print_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if stored is None or stored["audit_selected"] is None:
            return None
        return bool(stored["audit_selected"])


def select_pending_audits(now: Optional[datetime] = None) -> int:
    """Roll every finished job that has never been considered. Idempotent."""
    now = now or datetime.now(timezone.utc)
    with _connect() as conn:
        rows = conn.execute(
            """SELECT job_id FROM print_jobs
               WHERE final_state IS NOT NULL AND audit_selected IS NULL
               ORDER BY end_time ASC, job_id ASC"""
        ).fetchall()
    picked = 0
    for row in rows:
        if maybe_select_for_audit(row["job_id"], now=now):
            picked += 1
    return picked


def get_audit_label(job_id: str) -> Optional[sqlite3.Row]:
    """Return the second label for a job, or None."""
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM audit_labels WHERE job_id = ?", (job_id,)
        ).fetchone()


def write_audit_label(
    job_id: str,
    audit_label: int,
    labeled_at: str,
    labeler_id: str,
    cancel_reason: Optional[str] = None,
    cancel_reason_text: Optional[str] = None,
) -> bool:
    """Store the second label. Never writes student label columns."""
    if audit_label == 0:
        cancel_reason = None
        cancel_reason_text = None
    sql = """
        INSERT INTO audit_labels (
            job_id, audit_label, audit_cancel_reason, audit_cancel_reason_text,
            audit_labeled_at, audit_labeler_id
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(job_id) DO UPDATE SET
            audit_label = excluded.audit_label,
            audit_cancel_reason = excluded.audit_cancel_reason,
            audit_cancel_reason_text = excluded.audit_cancel_reason_text,
            audit_labeled_at = excluded.audit_labeled_at,
            audit_labeler_id = excluded.audit_labeler_id
    """
    with _connect() as conn:
        job = conn.execute(
            "SELECT audit_selected FROM print_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if job is None or job["audit_selected"] != 1:
            return False
        conn.execute(
            sql,
            (job_id, audit_label, cancel_reason, cancel_reason_text, labeled_at, labeler_id),
        )
    log.info("Audit label written: job=%s label=%d", job_id, audit_label)
    return True


def list_audit_queue(
    days: int = LABEL_WINDOW_DAYS, now: Optional[datetime] = None
) -> list[dict[str, Any]]:
    """Selected finished jobs that still have no second label, newest first."""
    now = now or datetime.now(timezone.utc)
    cutoff = now.timestamp() - days * 86400
    with _connect() as conn:
        uploads = _done_uploads(conn)
        jobs = conn.execute(
            """SELECT print_jobs.* FROM print_jobs
               LEFT JOIN audit_labels ON audit_labels.job_id = print_jobs.job_id
               WHERE print_jobs.audit_selected = 1
                 AND print_jobs.final_state IS NOT NULL
                 AND audit_labels.job_id IS NULL
               ORDER BY print_jobs.start_time DESC, print_jobs.job_id DESC"""
        ).fetchall()

    out: list[dict[str, Any]] = []
    for job in jobs:
        ended = parse_ts(job["end_time"])
        if ended is None or ended.timestamp() < cutoff:
            continue
        if is_calibration_job(job["subtask_name"]):
            continue
        match = pick_upload(
            job["subtask_name"],
            parse_ts(job["start_time"]),
            cast(Iterable[Mapping[str, Any]], uploads),
        )
        filename = None
        if match.upload is not None:
            filename = match.upload["renamed_filename"]
        out.append({
            "job_id": job["job_id"],
            "filename": filename or job["subtask_name"],
            "subtask_name": job["subtask_name"],
            "printer_serial": job["printer_serial"],
            "start_time": job["start_time"],
        })
    return out


# ---------------------------------------------------------------------------
# uploads table — student-submitted files pulled from Vercel Blob
# ---------------------------------------------------------------------------

def create_upload(
    upload_id: str,
    blob_key: str,
    student_name: Optional[str],
    original_filename: Optional[str],
    renamed_filename: Optional[str],
    target_printer: Optional[str],
    received_at: str,
    upload_status: str = "pending",
    era: Optional[int] = None,
    blob_url: Optional[str] = None,
    label_token: Optional[str] = None,
) -> None:
    """Insert a row for a file the station just pulled from Vercel Blob.

    ``era`` defaults to the current era; the backfill passes 1 explicitly.
    """
    token = label_token if label_token else _new_label_token()
    sql = """
        INSERT OR IGNORE INTO uploads
            (upload_id, blob_key, student_name, original_filename,
             renamed_filename, target_printer, upload_status, received_at, era,
             blob_url, label_token)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    with _connect() as conn:
        conn.execute(sql, (
            upload_id, blob_key, student_name, original_filename,
            renamed_filename, target_printer, upload_status, received_at,
            _current_era if era is None else era, blob_url, token,
        ))
    log.info("Upload recorded: %s  blob=%s  file=%s", upload_id, blob_key, renamed_filename)


def mark_uploaded(
    upload_id: str,
    printer_serial: Optional[str],
    uploaded_at: str,
    status: str = "done",
    error_message: Optional[str] = None,
) -> None:
    """Update an upload row after the printer upload succeeded or failed."""
    sql = """
        UPDATE uploads
        SET printer_serial = ?, uploaded_at = ?, upload_status = ?, error_message = ?
        WHERE upload_id = ?
    """
    with _connect() as conn:
        conn.execute(sql, (printer_serial, uploaded_at, status, error_message, upload_id))
    log.info("Upload %s marked %s on %s", upload_id, status, printer_serial or "n/a")


def latest_upload_for_blob(blob_key: str) -> Optional[sqlite3.Row]:
    """Most recent in-flight or archived upload row for a blob pathname, or None."""
    with _connect() as conn:
        return conn.execute(
            """SELECT upload_id, upload_status, received_at, uploaded_at, blob_deleted
               FROM uploads
               WHERE blob_key = ? AND upload_status IN ('done', 'uploading')
               ORDER BY received_at DESC LIMIT 1""",
            (blob_key,),
        ).fetchone()


def set_blob_deleted(upload_id: str, deleted: bool) -> None:
    """Record whether the Vercel blob was deleted after the file was archived."""
    with _connect() as conn:
        conn.execute(
            "UPDATE uploads SET blob_deleted = ? WHERE upload_id = ?",
            (1 if deleted else 0, upload_id),
        )


def set_upload_archive(
    upload_id: str,
    archive_path: str,
    file_sha256: str,
    archive_file_size: int,
    *,
    renamed_filename: Optional[str] = None,
) -> None:
    """Record inbox path, hash, and size before blob delete (fail-closed retry guards)."""
    if renamed_filename is not None:
        sql = """
            UPDATE uploads
            SET archive_path = ?, file_sha256 = ?, archive_file_size = ?, renamed_filename = ?
            WHERE upload_id = ?
        """
        args: tuple = (archive_path, file_sha256, archive_file_size, renamed_filename, upload_id)
    else:
        sql = """
            UPDATE uploads
            SET archive_path = ?, file_sha256 = ?, archive_file_size = ?
            WHERE upload_id = ?
        """
        args = (archive_path, file_sha256, archive_file_size, upload_id)
    with _connect() as conn:
        conn.execute(sql, args)


def done_upload_for_blob_key(blob_key: str) -> Optional[sqlite3.Row]:
    """Most recent ``done`` upload row for this exact blob identity, or None."""
    with _connect() as conn:
        return conn.execute(
            """
            SELECT upload_id, blob_key, blob_url, archive_path, archive_file_size, file_sha256,
                   upload_status, received_at, uploaded_at, blob_deleted, error_message
            FROM uploads
            WHERE blob_key = ? AND upload_status = 'done'
            ORDER BY uploaded_at DESC, received_at DESC
            LIMIT 1
            """,
            (blob_key,),
        ).fetchone()


def latest_upload_row_for_blob_key(blob_key: str) -> Optional[sqlite3.Row]:
    """Most recent upload row for this blob identity (any status)."""
    with _connect() as conn:
        return conn.execute(
            """
            SELECT upload_id, blob_key, blob_url, upload_status, received_at,
                   uploaded_at, error_message
            FROM uploads
            WHERE blob_key = ?
            ORDER BY received_at DESC
            LIMIT 1
            """,
            (blob_key,),
        ).fetchone()


def list_uploads_needing_blob_delete() -> list[sqlite3.Row]:
    """Done uploads whose Vercel blob may still exist (for retry passes)."""
    sql = """
        SELECT upload_id, blob_key, blob_url, archive_path, file_sha256, archive_file_size,
               renamed_filename, student_name
        FROM uploads
        WHERE upload_status = 'done'
          AND (blob_deleted IS NULL OR blob_deleted = 0)
        ORDER BY uploaded_at ASC
    """
    with _connect() as conn:
        return conn.execute(sql).fetchall()


def list_recent_uploads(limit: int = 50) -> list[sqlite3.Row]:
    """Return the most recent upload rows (for a future station UI / log view)."""
    sql = """
        SELECT upload_id, blob_key, student_name, original_filename, renamed_filename,
               target_printer, printer_serial, upload_status, error_message,
               received_at, uploaded_at, era, file_sha256, gcode_md5,
               design_family_id, attempt_index, blob_deleted
        FROM uploads
        ORDER BY received_at DESC
        LIMIT ?
    """
    with _connect() as conn:
        return conn.execute(sql, (limit,)).fetchall()


# ---------------------------------------------------------------------------
# Join: print job <-> upload   (rules live in station/matching.py)
# ---------------------------------------------------------------------------

_UPLOAD_MATCH_COLUMNS = (
    "upload_id, student_name, renamed_filename, received_at, label_token"
)


def _done_uploads(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    # Only uploads that were fully archived can have been printed from the inbox.
    return conn.execute(
        f"SELECT {_UPLOAD_MATCH_COLUMNS} FROM uploads WHERE upload_status = 'done'"
    ).fetchall()


def find_upload_for_job(
    subtask_name: Optional[str], start_time: Optional[str]
) -> JobMatch:
    """
    Find the upload a print job most likely ran, by filename + time window.

    Returns a ``JobMatch`` whose ``confidence`` is ``exact`` / ``normalized`` /
    ``ambiguous`` / ``none`` (see station/matching.py). Printer-initiated
    calibration jobs never match.
    """
    with _connect() as conn:
        uploads = _done_uploads(conn)
    return pick_upload(
        subtask_name, parse_ts(start_time), cast(Iterable[Mapping[str, Any]], uploads)
    )


def list_jobs_for_netid(
    netid: str, days: int = LABEL_WINDOW_DAYS, now: Optional[datetime] = None
) -> list[dict[str, Any]]:
    """
    A student's recently ENDED print jobs (newest first), found by joining each
    job to the uploads table by filename. Used by the "Label my print" page.
    """
    key = normalize_netid(netid)
    if not key:
        return []
    now = now or datetime.now(timezone.utc)
    cutoff = now.timestamp() - days * 86400

    with _connect() as conn:
        uploads = _done_uploads(conn)
        jobs = conn.execute(
            "SELECT * FROM print_jobs WHERE final_state IS NOT NULL ORDER BY end_time DESC"
        ).fetchall()

    out: list[dict[str, Any]] = []
    for job in jobs:
        ended = parse_ts(job["end_time"])
        if ended is None or ended.timestamp() < cutoff:
            continue
        if is_calibration_job(job["subtask_name"]):
            continue
        match = pick_upload(
            job["subtask_name"],
            parse_ts(job["start_time"]),
            cast(Iterable[Mapping[str, Any]], uploads),
        )
        if match.upload is None or normalize_netid(match.student_name) != key:
            continue
        out.append({
            "job_id": job["job_id"],
            "subtask_name": job["subtask_name"],
            "filename": match.upload["renamed_filename"],
            "printer_serial": job["printer_serial"],
            "start_time": job["start_time"],
            "end_time": job["end_time"],
            "final_state": job["final_state"],
            "user_label": job["user_label"],
            "label_source": job["label_source"],
            "cancel_reason": job["cancel_reason"],
            "cancel_reason_text": job["cancel_reason_text"],
            "match_confidence": match.confidence,
        })
    return out


def ensure_label_token(upload_id: str) -> str:
    """Return the upload's label token, creating one if an older row has none."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT label_token FROM uploads WHERE upload_id = ?", (upload_id,)
        ).fetchone()
        if row is None:
            return ""
        existing = row["label_token"]
        if existing:
            return str(existing)
        token = _new_label_token()
        conn.execute(
            "UPDATE uploads SET label_token = ? WHERE upload_id = ?",
            (token, upload_id),
        )
        return token


def record_gcode_archive(
    upload_id: str,
    file_sha256: str,
    archive_path: str,
    archive_file_size: int,
    archived_at: str,
    *,
    inbox_path: Optional[str] = None,
) -> str:
    """Record the research archive for one processed upload. ``job_id`` stays NULL.

    Idempotent: a second call for the same upload updates the unmatched row and
    leaves any already-linked job rows pointing at the same SHA-256 path.
    """
    from station.gcode_archive import research_relpath

    archive_path = research_relpath(file_sha256)
    archive_id = f"upload:{upload_id}"
    with _connect() as conn:
        existing = conn.execute(
            "SELECT archive_id FROM gcode_archives WHERE archive_id = ?",
            (archive_id,),
        ).fetchone()
        if existing is None:
            conn.execute(
                """INSERT INTO gcode_archives
                   (archive_id, upload_id, job_id, file_sha256, archive_path,
                    inbox_path, archive_file_size, archived_at, linked_at)
                   VALUES (?, ?, NULL, ?, ?, ?, ?, ?, NULL)""",
                (
                    archive_id, upload_id, file_sha256, archive_path,
                    inbox_path, archive_file_size, archived_at,
                ),
            )
        conn.execute(
            """UPDATE gcode_archives
               SET file_sha256 = ?, archive_path = ?, inbox_path = ?,
                   archive_file_size = ?
               WHERE upload_id = ?""",
            (file_sha256, archive_path, inbox_path, archive_file_size, upload_id),
        )
    return archive_id


def gcode_archive_for_upload(upload_id: str) -> Optional[sqlite3.Row]:
    """Unmatched or latest archive row for an upload, or None."""
    with _connect() as conn:
        return conn.execute(
            """SELECT * FROM gcode_archives WHERE upload_id = ?
               ORDER BY CASE WHEN job_id IS NULL THEN 0 ELSE 1 END, archived_at DESC
               LIMIT 1""",
            (upload_id,),
        ).fetchone()


def gcode_archive_for_job(job_id: str, *, link: bool = True) -> Optional[sqlite3.Row]:
    """Research archive row for a print job, linking the match first when asked."""
    if link:
        link_job_gcode_archive(job_id)
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM gcode_archives WHERE job_id = ?", (job_id,)
        ).fetchone()


def link_job_gcode_archive(job_id: str) -> Optional[sqlite3.Row]:
    """Attach ``job_id`` to the matched upload's research archive.

    ``job_id`` is unknown when the file is archived, so the link is written here
    at match time. Ambiguous matches are left unlinked. A reprint of the same
    upload inserts a second row that shares the SHA-256 path. Idempotent.
    """
    with _connect() as conn:
        already = conn.execute(
            "SELECT * FROM gcode_archives WHERE job_id = ?", (job_id,)
        ).fetchone()
        if already is not None:
            sha = already["file_sha256"]
            if sha:
                from station.gcode_archive import research_relpath

                expected = research_relpath(str(sha))
                if already["archive_path"] != expected:
                    conn.execute(
                        "UPDATE gcode_archives SET archive_path = ? WHERE job_id = ?",
                        (expected, job_id),
                    )
                    already = conn.execute(
                        "SELECT * FROM gcode_archives WHERE job_id = ?", (job_id,)
                    ).fetchone()
            return already

    job = get_job(job_id)
    if job is None:
        return None
    match = find_upload_for_job(job["subtask_name"], job["start_time"])
    if match.upload is None or match.confidence == AMBIGUOUS:
        return None
    upload_id = match.upload["upload_id"]
    with _connect() as conn:
        upload = conn.execute(
            """SELECT upload_id, file_sha256, archive_path, archive_file_size
               FROM uploads WHERE upload_id = ?""",
            (upload_id,),
        ).fetchone()
        source = conn.execute(
            """SELECT * FROM gcode_archives WHERE upload_id = ?
               ORDER BY CASE WHEN job_id IS NULL THEN 0 ELSE 1 END, archived_at ASC
               LIMIT 1""",
            (upload_id,),
        ).fetchone()
        from station.gcode_archive import research_relpath

        if source is None:
            if upload is None or not upload["file_sha256"]:
                return None
            file_sha256 = str(upload["file_sha256"])
            archive_path = research_relpath(file_sha256)
            size = upload["archive_file_size"]
            inbox_path = str(upload["archive_path"]) if upload["archive_path"] else None
            archived_at = datetime.now(timezone.utc).isoformat()
        else:
            file_sha256 = str(source["file_sha256"])
            archive_path = research_relpath(file_sha256)
            size = source["archive_file_size"]
            inbox_path = source["inbox_path"]
            archived_at = str(source["archived_at"])

        unmatched = conn.execute(
            "SELECT archive_id FROM gcode_archives WHERE upload_id = ? AND job_id IS NULL",
            (upload_id,),
        ).fetchone()
        linked_at = datetime.now(timezone.utc).isoformat()
        if unmatched is not None:
            conn.execute(
                """UPDATE gcode_archives
                   SET job_id = ?, linked_at = ?, file_sha256 = ?, archive_path = ?
                   WHERE archive_id = ? AND job_id IS NULL""",
                (job_id, linked_at, file_sha256, archive_path, unmatched["archive_id"]),
            )
        else:
            conn.execute(
                """INSERT OR IGNORE INTO gcode_archives
                   (archive_id, upload_id, job_id, file_sha256, archive_path,
                    inbox_path, archive_file_size, archived_at, linked_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"job:{job_id}", upload_id, job_id, file_sha256, archive_path,
                    inbox_path, size, archived_at, linked_at,
                ),
            )
        return conn.execute(
            "SELECT * FROM gcode_archives WHERE job_id = ?", (job_id,)
        ).fetchone()


def list_done_uploads_for_gcode_catch_up() -> list[sqlite3.Row]:
    """Done uploads that have an inbox path, oldest first."""
    with _connect() as conn:
        return conn.execute(
            """SELECT upload_id, archive_path, file_sha256, archive_file_size, received_at
               FROM uploads
               WHERE upload_status = 'done' AND archive_path IS NOT NULL
               ORDER BY received_at ASC, upload_id ASC"""
        ).fetchall()


def list_job_ids_without_gcode_archive() -> list[str]:
    """Print job ids that do not yet have a research-archive link."""
    with _connect() as conn:
        rows = conn.execute(
            """SELECT j.job_id FROM print_jobs j
               LEFT JOIN gcode_archives g ON g.job_id = j.job_id
               WHERE g.job_id IS NULL
               ORDER BY j.start_time ASC, j.job_id ASC"""
        ).fetchall()
    return [str(row["job_id"]) for row in rows]


def archive_for_job(job_id: str) -> Optional[tuple[str, str]]:
    """Return ``(normalized netid, archive_path)`` for a print job, or None."""
    job = get_job(job_id)
    if job is None:
        return None
    match = find_upload_for_job(job["subtask_name"], job["start_time"])
    if match.upload is None:
        return None
    upload_id = match.upload["upload_id"]
    with _connect() as conn:
        row = conn.execute(
            "SELECT student_name, archive_path FROM uploads WHERE upload_id = ?",
            (upload_id,),
        ).fetchone()
    if row is None or not row["archive_path"]:
        return None
    student = normalize_netid(row["student_name"])
    if not student:
        return None
    return student, str(row["archive_path"])


def list_jobs_for_netid_with_label_tokens(
    netid: str,
    label_tokens: list[str],
    days: int = LABEL_WINDOW_DAYS,
    now: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    """Prints for ``netid`` where at least one ``label_token`` matches the upload."""
    tokens = [t for t in label_tokens if t]
    if not tokens:
        return []
    prints = list_jobs_for_netid(netid, days=days, now=now)
    return [p for p in prints if any(verify_label_token(p["job_id"], t) for t in tokens)]


def verify_label_token(job_id: str, token: str) -> bool:
    """True when ``token`` matches the upload tied to this ended job."""
    if not token:
        return False
    job = get_job(job_id)
    if job is None:
        return False
    match = find_upload_for_job(job["subtask_name"], job["start_time"])
    if match.upload is None:
        return False
    expected = match.upload["label_token"]
    if not expected:
        return False
    a = token.encode("utf-8")
    b = str(expected).encode("utf-8")
    if len(a) != len(b):
        return False
    return hmac.compare_digest(a, b)


# ---------------------------------------------------------------------------
# File features + design families (see station/gcode_features.py, families.py)
# ---------------------------------------------------------------------------

def get_file_features(file_sha256: str) -> Optional[dict[str, Any]]:
    """
    The stored extraction for a file, or None if it was never extracted (or was
    extracted by an older extractor version and should be redone).
    """
    with _connect() as conn:
        row = conn.execute(
            "SELECT extractor_version, raw_json FROM file_features WHERE file_sha256 = ?",
            (file_sha256,),
        ).fetchone()
    if row is None or row["extractor_version"] != EXTRACTOR_VERSION or not row["raw_json"]:
        return None
    return json.loads(row["raw_json"])


def _save_file_features(conn: sqlite3.Connection, file_sha256: str, features: dict[str, Any]) -> None:
    columns = list(CURATED_COLUMNS)
    curated = features.get("curated") or {}
    placeholders = ", ".join("?" for _ in columns)
    conn.execute(
        f"""INSERT OR REPLACE INTO file_features
            (file_sha256, gcode_md5, extractor_version, extracted_at, is_sliced, error,
             plate_count, {", ".join(columns)}, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, {placeholders}, ?)""",
        (
            file_sha256,
            features.get("gcode_md5"),
            features.get("extractor_version", EXTRACTOR_VERSION),
            datetime.now(timezone.utc).isoformat(),
            1 if features.get("is_sliced") else 0,
            features.get("error"),
            features.get("plate_count"),
            *[curated.get(c) for c in columns],
            json.dumps(features, default=str),
        ),
    )


def _assign_family(
    conn: sqlite3.Connection, upload: sqlite3.Row, features: dict[str, Any]
) -> tuple[str, int, Optional[dict]]:
    """Put an upload into the student's closest design family (or a new one)."""
    student = normalize_netid(upload["student_name"])
    received = parse_ts(upload["received_at"]) or datetime.now(timezone.utc)
    fingerprint = families.fingerprint(features)

    candidates = []
    for row in conn.execute(
        "SELECT family_id, fingerprint_json, last_upload_at FROM design_families WHERE student_name = ?",
        (student,),
    ):
        last = parse_ts(row["last_upload_at"])
        if last is not None:
            candidates.append((row["family_id"], json.loads(row["fingerprint_json"]), last))

    family_id = families.choose_family(fingerprint, received, candidates)
    now_iso = received.isoformat()

    if family_id is None:
        family_id = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO design_families
               (family_id, student_name, created_at, last_upload_at, fingerprint_json, upload_count)
               VALUES (?, ?, ?, ?, ?, 1)""",
            (family_id, student, now_iso, now_iso, json.dumps(fingerprint)),
        )
        return family_id, 1, None

    previous = conn.execute(
        """SELECT u.attempt_index AS attempt_index, ff.raw_json AS raw_json
           FROM uploads u LEFT JOIN file_features ff ON ff.file_sha256 = u.file_sha256
           WHERE u.design_family_id = ? AND u.upload_id != ?
           ORDER BY u.attempt_index DESC, u.received_at DESC LIMIT 1""",
        (family_id, upload["upload_id"]),
    ).fetchone()
    attempt = ((previous["attempt_index"] or 0) + 1) if previous else 2
    diff: Optional[dict] = None
    if previous is not None and previous["raw_json"]:
        previous_config = json.loads(previous["raw_json"]).get("config") or {}
        diff = families.config_diff(previous_config, features.get("config") or {})

    conn.execute(
        """UPDATE design_families
           SET fingerprint_json = ?, upload_count = upload_count + 1,
               last_upload_at = CASE WHEN last_upload_at < ? THEN ? ELSE last_upload_at END
           WHERE family_id = ?""",
        (json.dumps(fingerprint), now_iso, now_iso, family_id),
    )
    return family_id, attempt, diff


def record_upload_features(
    upload_id: str, file_sha256: str, features: dict[str, Any]
) -> dict[str, Any]:
    """
    Attach an extraction to an upload: store the features (once per distinct
    file), record the file's sha256 / gcode md5 on the upload, and assign it to a
    design family. Idempotent: an upload that already has a family keeps it.

    Returns ``{"design_family_id", "attempt_index", "config_diff"}``.
    """
    with _connect() as conn:
        upload = conn.execute(
            """SELECT upload_id, student_name, received_at, design_family_id,
                      attempt_index, config_diff
               FROM uploads WHERE upload_id = ?""",
            (upload_id,),
        ).fetchone()
        if upload is None:
            raise KeyError(f"unknown upload: {upload_id}")

        _save_file_features(conn, file_sha256, features)

        if upload["design_family_id"] is not None:        # already assigned
            conn.execute(
                "UPDATE uploads SET file_sha256 = ?, gcode_md5 = ? WHERE upload_id = ?",
                (file_sha256, features.get("gcode_md5"), upload_id),
            )
            return {
                "design_family_id": upload["design_family_id"],
                "attempt_index": upload["attempt_index"],
                "config_diff": json.loads(upload["config_diff"]) if upload["config_diff"] else None,
            }

        family_id: Optional[str] = None
        attempt: Optional[int] = None
        diff: Optional[dict] = None
        if features.get("is_sliced") and not features.get("error"):
            family_id, attempt, diff = _assign_family(conn, upload, features)

        conn.execute(
            """UPDATE uploads
               SET file_sha256 = ?, gcode_md5 = ?, design_family_id = ?,
                   attempt_index = ?, config_diff = ?
               WHERE upload_id = ?""",
            (
                file_sha256, features.get("gcode_md5"), family_id, attempt,
                json.dumps(diff) if diff is not None else None, upload_id,
            ),
        )
    log.info("Upload %s: sha256=%s family=%s attempt=%s", upload_id, file_sha256[:12], family_id, attempt)
    return {"design_family_id": family_id, "attempt_index": attempt, "config_diff": diff}


def list_uploads_for_backfill() -> list[sqlite3.Row]:
    """All archived uploads (oldest first) with whether features were recorded yet."""
    with _connect() as conn:
        return conn.execute(
            """SELECT upload_id, student_name, renamed_filename, received_at, file_sha256
               FROM uploads WHERE upload_status = 'done'
               ORDER BY received_at ASC, upload_id ASC"""
        ).fetchall()


def _iso_now(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def record_station_start(now: Optional[datetime] = None) -> None:
    """Record a new process start and close any gap since the last heartbeat."""
    stamp = _iso_now(now)
    with _connect() as conn:
        row = conn.execute(
            "SELECT last_seen_at, first_started_at FROM station_runtime WHERE id = 1"
        ).fetchone()
        if row is not None and row["last_seen_at"] and row["last_seen_at"] < stamp:
            conn.execute(
                "INSERT INTO station_gaps (gap_start, gap_end) VALUES (?, ?)",
                (row["last_seen_at"], stamp),
            )
        first = stamp
        if row is not None and row["first_started_at"]:
            first = row["first_started_at"]
        conn.execute(
            """INSERT INTO station_runtime (id, started_at, last_seen_at, first_started_at)
               VALUES (1, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET started_at = excluded.started_at,
                                            last_seen_at = excluded.last_seen_at,
                                            first_started_at = COALESCE(
                                                station_runtime.first_started_at,
                                                excluded.first_started_at
                                            )""",
            (stamp, stamp, first),
        )


def record_station_heartbeat(now: Optional[datetime] = None) -> None:
    """Refresh the station last-seen stamp. Creates the runtime row if missing."""
    stamp = _iso_now(now)
    with _connect() as conn:
        conn.execute(
            """INSERT INTO station_runtime (id, started_at, last_seen_at, first_started_at)
               VALUES (1, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET last_seen_at = excluded.last_seen_at,
                                            first_started_at = COALESCE(
                                                station_runtime.first_started_at,
                                                excluded.first_started_at
                                            )""",
            (stamp, stamp, stamp),
        )


def get_station_runtime() -> Optional[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute("SELECT * FROM station_runtime WHERE id = 1").fetchone()


def list_station_gaps() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT gap_start, gap_end FROM station_gaps ORDER BY gap_id ASC"
        ).fetchall()


def record_printer_link(
    printer_serial: str,
    *,
    last_message_at: Optional[str] = None,
    last_connect_at: Optional[str] = None,
    last_disconnect_at: Optional[str] = None,
    connected: Optional[bool] = None,
    last_gcode_state: Optional[str] = None,
    last_subtask_name: Optional[str] = None,
    last_mc_percent: Optional[int] = None,
    last_error: Optional[str] = None,
) -> None:
    """Upsert the last MQTT observation for one printer. Never stores secrets."""
    with _connect() as conn:
        current = conn.execute(
            "SELECT * FROM printer_link WHERE printer_serial = ?",
            (printer_serial,),
        ).fetchone()
        if current is None:
            conn.execute(
                """INSERT INTO printer_link (
                       printer_serial, last_message_at, last_connect_at, last_disconnect_at,
                       connected, last_gcode_state, last_subtask_name, last_mc_percent, last_error
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    printer_serial,
                    last_message_at,
                    last_connect_at,
                    last_disconnect_at,
                    None if connected is None else (1 if connected else 0),
                    last_gcode_state,
                    last_subtask_name,
                    last_mc_percent,
                    last_error,
                ),
            )
            return
        conn.execute(
            """UPDATE printer_link SET
                   last_message_at = COALESCE(?, last_message_at),
                   last_connect_at = COALESCE(?, last_connect_at),
                   last_disconnect_at = COALESCE(?, last_disconnect_at),
                   connected = COALESCE(?, connected),
                   last_gcode_state = COALESCE(?, last_gcode_state),
                   last_subtask_name = COALESCE(?, last_subtask_name),
                   last_mc_percent = COALESCE(?, last_mc_percent),
                   last_error = COALESCE(?, last_error)
               WHERE printer_serial = ?""",
            (
                last_message_at,
                last_connect_at,
                last_disconnect_at,
                None if connected is None else (1 if connected else 0),
                last_gcode_state,
                last_subtask_name,
                last_mc_percent,
                last_error,
                printer_serial,
            ),
        )


def get_printer_link(printer_serial: str) -> Optional[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM printer_link WHERE printer_serial = ?",
            (printer_serial,),
        ).fetchone()


def list_open_jobs() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            """SELECT * FROM print_jobs
               WHERE final_state IS NULL
               ORDER BY start_time ASC, job_id ASC"""
        ).fetchall()


def later_job_on_printer(
    printer_serial: str, start_time: Optional[str], job_id: str
) -> Optional[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            """SELECT job_id, start_time, subtask_name FROM print_jobs
               WHERE printer_serial = ? AND job_id != ?
                 AND start_time IS NOT NULL
                 AND (? IS NULL OR start_time > ? OR (start_time = ? AND job_id > ?))
               ORDER BY start_time ASC, job_id ASC
               LIMIT 1""",
            (printer_serial, job_id, start_time, start_time, start_time, job_id),
        ).fetchone()


def clear_job_unresolved(job_id: str) -> bool:
    """Clear unresolved columns on an open job that is printing again."""
    with _connect() as conn:
        updated = conn.execute(
            """UPDATE print_jobs
               SET unresolved_reason = NULL, unresolved_detail = NULL
               WHERE job_id = ? AND final_state IS NULL AND unresolved_reason IS NOT NULL""",
            (job_id,),
        ).rowcount
    return updated > 0


def mark_job_unresolved(
    job_id: str, reason: str, detail: str, marked_at: str
) -> bool:
    """Store a non-final reason. Never writes final_state. Idempotent."""
    with _connect() as conn:
        updated = conn.execute(
            """UPDATE print_jobs
               SET unresolved_reason = ?, unresolved_detail = ?,
                   unresolved_at = COALESCE(unresolved_at, ?)
               WHERE job_id = ? AND final_state IS NULL AND unresolved_reason IS NULL""",
            (reason, detail, marked_at, job_id),
        ).rowcount
    if updated:
        log.info("Unresolved job: %s reason=%s", job_id, reason)
    return updated > 0


def list_unresolved_jobs() -> list[sqlite3.Row]:
    with _connect() as conn:
        return conn.execute(
            """SELECT job_id, printer_serial, printer_ip, start_time,
                      unresolved_reason, unresolved_at
               FROM print_jobs
               WHERE final_state IS NULL AND unresolved_reason IS NOT NULL
               ORDER BY unresolved_reason ASC, start_time ASC, job_id ASC"""
        ).fetchall()


# ---------------------------------------------------------------------------
# job_snapshots table — station-only camera frames for labeling
# ---------------------------------------------------------------------------

def record_job_snapshot(
    job_id: str,
    trigger: str,
    captured_at: str,
    *,
    layer_num: Optional[int] = None,
    mc_percent: Optional[int] = None,
    gcode_state: Optional[str] = None,
    path: Optional[str] = None,
    sha256: Optional[str] = None,
    byte_count: Optional[int] = None,
    status: str = "ok",
    error: Optional[str] = None,
) -> bool:
    """Insert one snapshot row (idempotent via UNIQUE(job_id, trigger)).

    Returns True if a new row was inserted, False if (job_id, trigger) already existed.
    """
    sql = """
        INSERT OR IGNORE INTO job_snapshots
            (job_id, trigger, captured_at, layer_num, mc_percent, gcode_state,
             path, sha256, bytes, status, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    with _connect() as conn:
        inserted = conn.execute(
            sql,
            (
                job_id,
                trigger,
                captured_at,
                layer_num,
                mc_percent,
                gcode_state,
                path,
                sha256,
                byte_count,
                status,
                error,
            ),
        ).rowcount
    return inserted > 0


def has_snapshot(job_id: str, trigger: str) -> bool:
    """True if a snapshot attempt (any status) is already recorded for (job_id, trigger)."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM job_snapshots WHERE job_id = ? AND trigger = ? LIMIT 1",
            (job_id, trigger),
        ).fetchone()
    return row is not None


def snapshot_triggers_for_job(job_id: str) -> set[str]:
    """Return the set of snapshot triggers already recorded for ``job_id``."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT trigger FROM job_snapshots WHERE job_id = ?",
            (job_id,),
        ).fetchall()
    return {str(row["trigger"]) for row in rows}


def list_snapshots_for_job(job_id: str) -> list[sqlite3.Row]:
    """Return all snapshot rows for ``job_id``."""
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM job_snapshots WHERE job_id = ? ORDER BY id ASC",
            (job_id,),
        ).fetchall()


def list_ok_snapshot_rows() -> list[sqlite3.Row]:
    """Return all ``status='ok'`` rows in ``job_snapshots`` for retention reconciliation."""
    with _connect() as conn:
        return conn.execute(
            "SELECT job_id, trigger, path FROM job_snapshots WHERE status = 'ok'"
        ).fetchall()


def mark_snapshot_deleted(job_id: str, trigger: str) -> bool:
    """Mark an ``ok`` snapshot row as deleted by retention cleanup, preserving hash/size.

    Never flips ``failed`` rows to ``deleted``.
    """
    with _connect() as conn:
        updated = conn.execute(
            """UPDATE job_snapshots
               SET status = 'deleted', path = NULL
               WHERE job_id = ? AND trigger = ? AND status = 'ok'""",
            (job_id, trigger),
        ).rowcount
    return updated > 0


def find_reattachable_open_job(
    printer_serial: str,
    subtask_name: Optional[str],
    *,
    now: Optional[datetime] = None,
    max_age_s: float = 48 * 3600,
) -> Optional[sqlite3.Row]:
    """Return an open job safe to re-attach after a station restart mid-print.

    Only returns a row when ALL of these hold:
      1. It is the most recent ``print_jobs`` row for ``printer_serial``.
      2. ``final_state`` is NULL.
      3. ``unresolved_reason`` is NULL.
      4. ``subtask_name`` is non-empty and matches exactly.
      5. ``start_time`` parses and is within the last ``max_age_s`` seconds.
    """
    if not printer_serial or not subtask_name or not subtask_name.strip():
        return None
    with _connect() as conn:
        row = conn.execute(
            """SELECT * FROM print_jobs
               WHERE printer_serial = ?
               ORDER BY start_time DESC, job_id DESC
               LIMIT 1""",
            (printer_serial,),
        ).fetchone()
    if row is None:
        return None
    if row["final_state"] is not None:
        return None
    if row["unresolved_reason"] is not None:
        return None
    if row["subtask_name"] != subtask_name:
        return None
    started = parse_ts(row["start_time"])
    if started is None:
        return None
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    if (ref - started).total_seconds() > max_age_s:
        return None
    return row


# ---------------------------------------------------------------------------
# model_labels table — vision-model labels (never writes print_jobs.user_label)
# ---------------------------------------------------------------------------

def write_model_label(
    job_id: str,
    model: str,
    prompt_version: str,
    label: str,
    confidence: Optional[float] = None,
    rationale: Optional[str] = None,
    created_at: Optional[str] = None,
) -> int:
    """Insert one vision-model label row. Never touches ``print_jobs.user_label``."""
    if label not in VALID_MODEL_LABELS:
        raise ValueError(f"invalid model label: {label!r}")
    if confidence is not None:
        if isinstance(confidence, bool) or not (0.0 <= float(confidence) <= 1.0):
            raise ValueError(f"confidence must be between 0 and 1, got {confidence!r}")
        conf_val: Optional[float] = float(confidence)
    else:
        conf_val = None
    stamp = created_at or datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO model_labels
                   (job_id, model, prompt_version, label, confidence, rationale, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (job_id, model, prompt_version, label, conf_val, rationale, stamp),
        )
        return int(cur.lastrowid or 0)


def list_model_labels_for_job(job_id: str) -> list[sqlite3.Row]:
    """Return all model label rows for ``job_id``."""
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM model_labels WHERE job_id = ? ORDER BY id ASC",
            (job_id,),
        ).fetchall()
