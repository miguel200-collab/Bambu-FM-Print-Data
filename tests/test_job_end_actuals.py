"""Job-end actuals: progress, printer serial, loaded filament, sliced filament."""

from __future__ import annotations

import json
import queue
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import database as db
from mqtt_listener import PrinterMonitor
from station.gcode_features import EXTRACTOR_VERSION

T0 = datetime(2026, 10, 1, 9, 0, 0, tzinfo=timezone.utc)
SHA_PETG = "ab" * 32
SHA_PLA = "cd" * 32


class Msg:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()


@pytest.fixture
def mon(tmp_db):
    q: queue.Queue = queue.Queue()
    m = PrinterMonitor(
        hostname="10.0.0.9",
        serial="SER_ACTUAL",
        access_code="12345678",
        name="The Allee",
        event_queue=q,
    )
    m.q = q
    return m


def feed(m, **print_fields):
    m._on_message(None, None, Msg({"print": print_fields}))


def jobs():
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("SELECT * FROM print_jobs ORDER BY start_time").fetchall()
    finally:
        conn.close()


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _seed_sliced_upload(
    *,
    upload_id: str = "u-decl",
    student: str = "ab123",
    target_printer: str = "SER_TARGET",
    pushed_serial: str = "SER_PUSH",
    sliced_filament: str = "PETG",
    filename: str = "ab123_bracket.gcode.3mf",
    sha: str = SHA_PETG,
) -> None:
    received = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.create_upload(
        upload_id,
        f"incoming/{student}__any__{filename}",
        student,
        filename,
        filename,
        target_printer,
        _iso(received),
    )
    db.mark_uploaded(upload_id, pushed_serial, _iso(received + timedelta(minutes=1)), status="done")
    db.set_upload_archive(upload_id, f"{student}/{filename}", sha, 12)
    conn = sqlite3.connect(db.DB_PATH)
    try:
        conn.execute(
            """INSERT OR REPLACE INTO file_features
               (file_sha256, extractor_version, extracted_at, is_sliced, filament_type, raw_json)
               VALUES (?, ?, ?, 1, ?, ?)""",
            (
                sha,
                EXTRACTOR_VERSION,
                _iso(T0),
                sliced_filament,
                json.dumps({"curated": {"filament_type": sliced_filament}}),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _ams_payload(*, tray_now, trays, vt_type=None):
    payload = {
        "ams": {
            "tray_now": tray_now,
            "ams": [{"id": "0", "tray": trays}],
        }
    }
    if vt_type is not None:
        payload["vt_tray"] = {"id": "254", "tray_type": vt_type}
    return payload


# --------------------------------------------------------------------------- (a)


@pytest.mark.parametrize(
    "end_state,final_state,end_percent",
    [
        ("FINISH", "FINISH", 100),
        ("FAILED", "FAILED", 41),
        ("IDLE", "CANCELED", 37),
    ],
)
def test_progress_pct_at_end_from_last_printer_report(mon, end_state, final_state, end_percent):
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", subtask_name="ab123_bracket", mc_percent=12)
    feed(mon, gcode_state="RUNNING", mc_percent=end_percent)
    feed(mon, gcode_state=end_state, mc_percent=end_percent)
    (job,) = jobs()
    assert job["final_state"] == final_state
    assert job["progress_pct_at_end"] == end_percent


def test_progress_pct_at_end_uses_last_running_report_when_end_omits_percent(mon):
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", mc_percent=64)
    feed(mon, gcode_state="FINISH")
    assert jobs()[0]["progress_pct_at_end"] == 64


def test_failed_end_percent_wins_over_earlier_running_percents(mon):
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", mc_percent=10)
    feed(mon, gcode_state="RUNNING", mc_percent=55)
    feed(mon, gcode_state="FAILED", mc_percent=57)
    (job,) = jobs()
    assert job["final_state"] == "FAILED"
    assert job["progress_pct_at_end"] == 57


def test_failed_without_end_percent_keeps_last_running_percent(mon):
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", mc_percent=10)
    feed(mon, gcode_state="RUNNING", mc_percent=55)
    feed(mon, gcode_state="FAILED")
    (job,) = jobs()
    assert job["final_state"] == "FAILED"
    assert job["progress_pct_at_end"] == 55


def test_idle_cancel_without_end_percent_keeps_last_running_percent(mon):
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", mc_percent=10)
    feed(mon, gcode_state="RUNNING", mc_percent=55)
    feed(mon, gcode_state="IDLE")
    (job,) = jobs()
    assert job["final_state"] == "CANCELED"
    assert job["progress_pct_at_end"] == 55


# --------------------------------------------------------------------------- (b)


def test_actual_serial_comes_from_the_printer_that_ran_the_job(mon):
    _seed_sliced_upload(target_printer="SER_TARGET", pushed_serial="SER_PUSH")
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", subtask_name="ab123_bracket")
    feed(mon, gcode_state="FINISH")
    (job,) = jobs()
    assert job["actual_printer_serial"] == "SER_ACTUAL"
    assert job["printer_serial"] == "SER_ACTUAL"
    assert job["declared_printer_serial"] == "SER_TARGET"
    assert job["actual_printer_serial"] != job["declared_printer_serial"]
    upload = db.list_recent_uploads()[0]
    assert upload["target_printer"] == "SER_TARGET"
    assert upload["printer_serial"] == "SER_PUSH"


# --------------------------------------------------------------------------- (c)


def test_actual_filament_from_ams_tray_now_leaves_sliced_filament_untouched(mon):
    _seed_sliced_upload(sliced_filament="PETG")
    trays = [
        {"id": "0", "tray_type": "PLA"},
        {"id": "1", "tray_type": "ABS"},
    ]
    feed(mon, gcode_state="IDLE")
    feed(
        mon,
        gcode_state="RUNNING",
        subtask_name="ab123_bracket",
        **_ams_payload(tray_now="1", trays=trays, vt_type="PLA"),
    )
    feed(mon, gcode_state="FINISH")
    (job,) = jobs()
    assert job["actual_filament_type"] == "ABS"
    assert job["sliced_filament_type"] == "PETG"
    feats = db.get_file_features(SHA_PETG)
    assert feats is not None
    assert feats["curated"]["filament_type"] == "PETG"
    conn = sqlite3.connect(db.DB_PATH)
    try:
        stored = conn.execute(
            "SELECT filament_type FROM file_features WHERE file_sha256 = ?", (SHA_PETG,)
        ).fetchone()[0]
    finally:
        conn.close()
    assert stored == "PETG"


def test_actual_filament_from_external_spool_when_tray_now_is_254(mon):
    _seed_sliced_upload(sliced_filament="PETG")
    trays = [{"id": "0", "tray_type": "PLA"}]
    feed(mon, gcode_state="IDLE")
    feed(
        mon,
        gcode_state="RUNNING",
        subtask_name="ab123_bracket",
        **_ams_payload(tray_now=254, trays=trays, vt_type="TPU"),
    )
    feed(mon, gcode_state="FAILED")
    (job,) = jobs()
    assert job["actual_filament_type"] == "TPU"
    assert job["sliced_filament_type"] == "PETG"


def test_second_ams_tray_offset_uses_global_tray_now(mon):
    feed(mon, gcode_state="IDLE")
    feed(
        mon,
        gcode_state="RUNNING",
        ams={
            "tray_now": "4",
            "ams": [
                {"id": "0", "tray": [{"id": "0", "tray_type": "PLA"}]},
                {"id": "1", "tray": [{"id": "0", "tray_type": "PETG"}]},
            ],
        },
        vt_tray={"tray_type": "ABS"},
    )
    feed(mon, gcode_state="FINISH")
    assert jobs()[0]["actual_filament_type"] == "PETG"


def test_loaded_filament_resets_between_jobs(mon):
    feed(mon, gcode_state="IDLE")
    feed(
        mon,
        gcode_state="RUNNING",
        subtask_name="first",
        **_ams_payload(tray_now="1", trays=[{"id": "1", "tray_type": "ABS"}]),
    )
    feed(mon, gcode_state="FINISH")
    feed(mon, gcode_state="RUNNING", subtask_name="second", mc_percent=9)
    feed(mon, gcode_state="FINISH", mc_percent=9)
    first, second = jobs()
    assert first["actual_filament_type"] == "ABS"
    assert second["actual_filament_type"] is None
    assert second["progress_pct_at_end"] == 9


def test_ambiguous_match_leaves_sliced_fields_empty_and_keeps_progress(mon):
    _seed_sliced_upload(
        upload_id="u-ab",
        student="ab123",
        filename="shared.gcode.3mf",
        sliced_filament="PETG",
        sha=SHA_PETG,
        target_printer="SER_TARGET",
    )
    _seed_sliced_upload(
        upload_id="u-cd",
        student="cd456",
        filename="shared.gcode.3mf",
        sliced_filament="PLA",
        sha=SHA_PLA,
        target_printer="SER_OTHER",
        pushed_serial="SER_OTHER",
    )
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", subtask_name="shared", mc_percent=10)
    feed(mon, gcode_state="RUNNING", mc_percent=55)
    feed(mon, gcode_state="FAILED", mc_percent=57)
    (job,) = jobs()
    match = db.find_upload_for_job(job["subtask_name"], job["start_time"])
    assert match.confidence == "ambiguous"
    assert job["sliced_filament_type"] is None
    assert job["declared_printer_serial"] is None
    assert job["progress_pct_at_end"] == 57
    assert job["actual_printer_serial"] == "SER_ACTUAL"


def test_loaded_filament_picker_logs_tray_now_choice():
    filament, reason = PrinterMonitor._extract_loaded_filament(
        _ams_payload(
            tray_now="1",
            trays=[{"id": "0", "tray_type": "PLA"}, {"id": "1", "tray_type": "ABS"}],
            vt_type="PETG",
        )
    )
    assert filament == "ABS"
    assert "tray_now=1" in reason
    ext, ext_reason = PrinterMonitor._extract_loaded_filament(
        {"ams": {"tray_now": "254"}, "vt_tray": {"tray_type": "TPU"}}
    )
    assert ext == "TPU"
    assert "254" in ext_reason


# --------------------------------------------------------------------------- (d)


@pytest.mark.parametrize(
    "bad_fields",
    [
        {"mc_percent": "nope", "ams": "garbage", "vt_tray": "PLA"},
        {"mc_percent": {"pct": 10}, "ams": {"tray_now": [], "ams": "nope"}, "vt_tray": ["PETG"]},
        {"mc_percent": True, "ams": {"ams": [{"tray": ["PLA", 3]}]}, "vt_tray": {"tray_type": 9}},
    ],
)
def test_missing_or_malformed_end_fields_store_null_without_crash(mon, bad_fields):
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", subtask_name="ab123_bracket", **bad_fields)
    feed(mon, gcode_state="FINISH", **bad_fields)
    (job,) = jobs()
    assert job["final_state"] == "FINISH"
    assert job["progress_pct_at_end"] is None
    assert job["actual_filament_type"] is None
    assert job["actual_printer_serial"] == "SER_ACTUAL"
    feed(mon, gcode_state="RUNNING", subtask_name="next", mc_percent=8, vt_tray={"tray_type": "PLA"})
    feed(mon, gcode_state="FINISH", mc_percent=8)
    first, second = jobs()
    assert first["progress_pct_at_end"] is None
    assert second["progress_pct_at_end"] == 8
    assert second["actual_filament_type"] == "PLA"


def test_non_string_gcode_state_does_not_crash_or_end_job(mon):
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", mc_percent=20)
    mon._on_message(None, None, Msg({"print": {"gcode_state": ["FINISH"], "mc_percent": 20}}))
    (job,) = jobs()
    assert job["end_time"] is None
    feed(mon, gcode_state="FINISH", mc_percent=20)
    assert jobs()[0]["progress_pct_at_end"] == 20


def test_telemetry_exception_does_not_kill_the_listener(mon, monkeypatch):
    feed(mon, gcode_state="IDLE")
    original = mon._update_telemetry

    def boom(_print_data):
        raise RuntimeError("telemetry boom")

    monkeypatch.setattr(mon, "_update_telemetry", boom)
    feed(mon, gcode_state="RUNNING", subtask_name="ab123_bracket", mc_percent=10)
    assert jobs() == []
    monkeypatch.setattr(mon, "_update_telemetry", original)
    feed(mon, gcode_state="RUNNING", subtask_name="ab123_bracket", mc_percent=22)
    feed(mon, gcode_state="FINISH", mc_percent=22)
    (job,) = jobs()
    assert job["final_state"] == "FINISH"
    assert job["progress_pct_at_end"] == 22


def test_actuals_write_exception_does_not_kill_the_listener(mon, monkeypatch):
    feed(mon, gcode_state="IDLE")
    feed(mon, gcode_state="RUNNING", subtask_name="first", mc_percent=33)
    original = db.record_job_end_actuals

    def boom(*_args, **_kwargs):
        raise RuntimeError("actuals boom")

    monkeypatch.setattr(db, "record_job_end_actuals", boom)
    feed(mon, gcode_state="FINISH", mc_percent=33)
    (job,) = jobs()
    assert job["final_state"] == "FINISH"
    assert job["end_time"]
    monkeypatch.setattr(db, "record_job_end_actuals", original)
    feed(mon, gcode_state="RUNNING", subtask_name="second", mc_percent=44)
    feed(mon, gcode_state="FINISH", mc_percent=44)
    first, second = jobs()
    assert first["progress_pct_at_end"] is None
    assert second["final_state"] == "FINISH"
    assert second["progress_pct_at_end"] == 44


# --------------------------------------------------------------------------- (e)


def _base_branch_schema(path) -> None:
    """Schema of main at 152c5bf (PR #15 squash), plus one job and one upload."""
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE print_jobs (job_id TEXT PRIMARY KEY, printer_serial TEXT NOT NULL,"
        " printer_ip TEXT NOT NULL, subtask_name TEXT, gcode_file TEXT, start_time TEXT,"
        " end_time TEXT, final_state TEXT, print_error INTEGER, nozzle_temper REAL,"
        " bed_temper REAL, filament_type TEXT, user_label INTEGER, label_time TEXT,"
        " label_source TEXT, era INTEGER, layer_height REAL, infill_density REAL, wall_loops INTEGER)"
    )
    conn.execute(
        "CREATE TABLE uploads (upload_id TEXT PRIMARY KEY, blob_key TEXT NOT NULL, student_name TEXT,"
        " original_filename TEXT, renamed_filename TEXT, target_printer TEXT, printer_serial TEXT,"
        " upload_status TEXT NOT NULL, error_message TEXT, received_at TEXT, uploaded_at TEXT,"
        " era INTEGER, file_sha256 TEXT, gcode_md5 TEXT, design_family_id TEXT, attempt_index INTEGER,"
        " config_diff TEXT, blob_deleted INTEGER, archive_path TEXT, blob_url TEXT,"
        " archive_file_size INTEGER, label_token TEXT)"
    )
    conn.execute(
        "CREATE TABLE design_families (family_id TEXT PRIMARY KEY, student_name TEXT NOT NULL,"
        " created_at TEXT NOT NULL, last_upload_at TEXT NOT NULL, fingerprint_json TEXT NOT NULL,"
        " upload_count INTEGER NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE file_features (file_sha256 TEXT PRIMARY KEY, gcode_md5 TEXT,"
        " extractor_version INTEGER NOT NULL, extracted_at TEXT NOT NULL, is_sliced INTEGER NOT NULL,"
        " error TEXT, plate_count INTEGER, raw_json TEXT)"
    )
    conn.execute(
        "CREATE TABLE gcode_archives (archive_id TEXT PRIMARY KEY, upload_id TEXT NOT NULL,"
        " job_id TEXT, file_sha256 TEXT NOT NULL, archive_path TEXT NOT NULL, inbox_path TEXT,"
        " archive_file_size INTEGER, archived_at TEXT NOT NULL, linked_at TEXT)"
    )
    conn.execute(
        "INSERT INTO print_jobs (job_id, printer_serial, printer_ip, subtask_name, start_time,"
        " filament_type) VALUES ('job-old', 'SER1', '10.0.0.1', 'ab123_bracket',"
        " '2026-10-01T10:00:00+00:00', 'PLA')"
    )
    conn.execute(
        "INSERT INTO uploads (upload_id, blob_key, student_name, renamed_filename, upload_status,"
        " received_at, target_printer, printer_serial) VALUES ('u-old', 'k', 'ab123',"
        " 'ab123_bracket.gcode.3mf', 'done', '2026-10-01T09:00:00+00:00', 'SER_TARGET', 'SER_PUSH')"
    )
    conn.commit()
    conn.close()


def test_migration_on_base_schema_is_rerunnable(tmp_path, monkeypatch):
    path = tmp_path / "base-schema.db"
    _base_branch_schema(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    db.init_db()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(print_jobs)")}
        job = conn.execute("SELECT * FROM print_jobs WHERE job_id = 'job-old'").fetchone()
        upload = conn.execute(
            "SELECT target_printer, printer_serial FROM uploads WHERE upload_id = 'u-old'"
        ).fetchone()
        n_jobs = conn.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0]
        archives = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='gcode_archives'"
        ).fetchone()
    finally:
        conn.close()
    assert {
        "progress_pct_at_end",
        "actual_printer_serial",
        "actual_filament_type",
        "sliced_filament_type",
        "declared_printer_serial",
    } <= cols
    assert "declared_filament_type" not in cols
    assert job["filament_type"] == "PLA"
    assert job["subtask_name"] == "ab123_bracket"
    assert job["progress_pct_at_end"] is None
    assert job["actual_printer_serial"] is None
    assert job["actual_filament_type"] is None
    assert job["sliced_filament_type"] is None
    assert upload["target_printer"] == "SER_TARGET"
    assert n_jobs == 1
    assert archives is not None
    db.init_db()
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0] == 1
        assert conn.execute("SELECT filament_type FROM print_jobs WHERE job_id = 'job-old'").fetchone()[0] == "PLA"
    finally:
        conn.close()


def test_fresh_db_creates_sliced_filament_type_not_declared_filament_type(tmp_db):
    conn = sqlite3.connect(tmp_db)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(print_jobs)")}
    finally:
        conn.close()
    assert "sliced_filament_type" in cols
    assert "declared_filament_type" not in cols
