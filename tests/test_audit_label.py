"""Blind double-label audit: selection, queue, storage, and migration."""

from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

import database as db
from station import api_server
from tests.conftest import make_job

SECRET = "s3cret-key"
KEY = {"x-station-key": SECRET}
T0 = datetime(2026, 10, 1, 9, 0, 0, tzinfo=timezone.utc)
NOW = T0 + timedelta(days=2)

HIDDEN_FIELDS = (
    "user_label",
    "cancel_reason",
    "cancel_reason_text",
    "label_time",
    "label_source",
    "final_state",
    "print_error",
    "progress_pct_at_end",
    "actual_printer_serial",
    "actual_filament_type",
    "sliced_filament_type",
    "declared_printer_serial",
    "filament_type",
    "student_name",
    "netid",
    "match_confidence",
    "audit_label",
    "audit_cancel_reason",
    "audit_cancel_reason_text",
    "end_time",
    "unresolved_reason",
    "unresolved_detail",
    "unresolved_at",
)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def make_client(secret=SECRET):
    app = api_server.create_app(
        lambda: [],
        webhook_secret=secret,
        now_fn=lambda: NOW,
    )
    return TestClient(app)


def seed_owned_job(job_id="job-1", student="ab123", subtask="ab123_benchy"):
    db.create_upload(
        "u1", "incoming/u1", student, "benchy.gcode.3mf",
        f"{subtask}.gcode.3mf", "any", iso(T0),
    )
    db.mark_uploaded("u1", None, iso(T0), status="done")
    make_job(
        job_id, subtask,
        start=iso(T0 + timedelta(hours=1)),
        end=iso(T0 + timedelta(hours=2)),
        state="CANCELED",
        print_error=1,
    )
    db.write_label(
        job_id, 1, iso(NOW), "web",
        cancel_reason="warping", cancel_reason_text=None,
    )
    db.record_job_end_actuals(
        job_id,
        progress_pct_at_end=42,
        actual_printer_serial="SERIAL_A",
        actual_filament_type="PLA",
    )
    return db.ensure_label_token("u1")


def force_select(job_id: str) -> None:
    db.set_audit_rng(random.Random(0))
    db.set_audit_rate(1.0)
    assert db.maybe_select_for_audit(job_id, now=NOW) is True


def test_selection_at_fixed_seed_is_deterministic(tmp_db):
    db.set_audit_rate(0.2)
    expected_rng = random.Random(0)
    expected = [expected_rng.random() < 0.2 for _ in range(20)]

    db.set_audit_rng(random.Random(0))
    got = []
    for i in range(20):
        job_id = f"job-{i}"
        make_job(job_id, f"ab123_part{i}", end=iso(T0 + timedelta(hours=2)))
        got.append(db.maybe_select_for_audit(job_id, now=NOW))
    assert got == expected

    db.set_audit_rate(1.0)
    db.set_audit_rng(random.Random(0))
    make_job("job-all", "ab123_all", end=iso(T0 + timedelta(hours=2)))
    assert db.maybe_select_for_audit("job-all", now=NOW) is True

    db.set_audit_rate(0.0)
    make_job("job-none", "ab123_none", end=iso(T0 + timedelta(hours=2)))
    assert db.maybe_select_for_audit("job-none", now=NOW) is False


def test_selection_is_idempotent_across_reroll_and_restart(tmp_db):
    make_job("job-1", "ab123_benchy")
    db.set_audit_rate(1.0)
    db.set_audit_rng(random.Random(1))
    first = db.maybe_select_for_audit("job-1", now=NOW)
    first_at = db.get_job("job-1")["audit_selected_at"]
    db.set_audit_rate(0.0)
    db.set_audit_rng(random.Random(99))
    second = db.maybe_select_for_audit("job-1", now=NOW + timedelta(hours=1))
    row = db.get_job("job-1")
    assert first is True
    assert second is True
    assert row["audit_selected"] == 1
    assert row["audit_selected_at"] == first_at

    db.select_pending_audits(now=NOW + timedelta(hours=2))
    row = db.get_job("job-1")
    assert row["audit_selected"] == 1
    assert row["audit_selected_at"] == first_at


def test_startup_selects_finished_jobs_that_were_never_rolled(tmp_db):
    make_job("job-old", "ab123_benchy")
    assert db.get_job("job-old")["audit_selected"] is None
    db.set_audit_rate(1.0)
    db.set_audit_rng(random.Random(0))
    db.select_pending_audits(now=NOW)
    row = db.get_job("job-old")
    assert row["audit_selected"] == 1
    assert row["audit_selected_at"] == iso(NOW)


def test_blind_queue_omits_hidden_fields(tmp_db):
    seed_owned_job()
    force_select("job-1")
    client = make_client()
    response = client.get("/api/audit-queue", headers=KEY)
    assert response.status_code == 200
    body = response.json()
    assert len(body["jobs"]) == 1
    row = body["jobs"][0]
    assert set(row) <= {"job_id", "filename", "printer_name", "start_time", "photos"}
    assert row["job_id"] == "job-1"
    assert row["filename"]
    assert "printer_name" in row
    assert row["start_time"]
    assert "end_time" not in row
    assert row["photos"] == []
    raw = response.text
    for field in HIDDEN_FIELDS:
        assert field not in row
        assert f'"{field}"' not in raw
    assert '"end_time"' not in raw
    assert "warping" not in raw
    assert "CANCELED" not in raw
    assert "ab123" not in raw


def test_audit_queue_fails_closed_and_requires_key(tmp_db):
    seed_owned_job()
    force_select("job-1")
    assert make_client(secret=None).get("/api/audit-queue").status_code == 503
    assert make_client().get("/api/audit-queue").status_code == 401
    assert make_client().get("/api/audit-queue", headers={"x-station-key": "no"}).status_code == 401


def test_both_labels_are_stored_independently(tmp_db):
    token = seed_owned_job()
    force_select("job-1")
    client = make_client()

    student = client.post("/api/label-webhook", headers=KEY, json={
        "job_id": "job-1",
        "outcome": "failed",
        "source": "web",
        "netid": "ab123",
        "label_token": token,
        "cancel_reason": "adhesion",
    })
    assert student.status_code == 200

    audit = client.post("/api/audit-label-webhook", headers=KEY, json={
        "job_id": "job-1",
        "outcome": "succeeded",
        "labeler_id": "audit-1",
    })
    assert audit.status_code == 200

    job = db.get_job("job-1")
    stored = db.get_audit_label("job-1")
    assert job["user_label"] == 1
    assert job["cancel_reason"] == "adhesion"
    assert stored["audit_label"] == 0
    assert stored["audit_cancel_reason"] is None
    assert stored["audit_labeler_id"] == "audit-1"

    relabel = client.post("/api/label-webhook", headers=KEY, json={
        "job_id": "job-1",
        "outcome": "succeeded",
        "source": "web",
        "netid": "ab123",
        "label_token": token,
    })
    assert relabel.status_code == 200
    job = db.get_job("job-1")
    stored = db.get_audit_label("job-1")
    assert job["user_label"] == 0
    assert stored["audit_label"] == 0

    rewrite = client.post("/api/audit-label-webhook", headers=KEY, json={
        "job_id": "job-1",
        "outcome": "failed",
        "cancel_reason": "other",
        "cancel_reason_text": "  clip in the way  ",
        "labeler_id": "audit-1",
    })
    assert rewrite.status_code == 200
    job = db.get_job("job-1")
    stored = db.get_audit_label("job-1")
    assert job["user_label"] == 0
    assert job["cancel_reason"] is None
    assert stored["audit_label"] == 1
    assert stored["audit_cancel_reason"] == "other"
    assert stored["audit_cancel_reason_text"] == "clip in the way"


def test_second_label_validation_matches_the_eight_reasons(tmp_db):
    seed_owned_job()
    force_select("job-1")
    client = make_client()

    unknown = client.post("/api/audit-label-webhook", headers=KEY, json={
        "job_id": "job-1", "outcome": "failed",
        "cancel_reason": "nope", "labeler_id": "audit-1",
    })
    assert unknown.status_code in (400, 422)
    assert db.get_audit_label("job-1") is None

    missing = client.post("/api/audit-label-webhook", headers=KEY, json={
        "job_id": "job-1", "outcome": "failed", "labeler_id": "audit-1",
    })
    assert missing.status_code in (400, 422)
    assert db.get_audit_label("job-1") is None

    other = client.post("/api/audit-label-webhook", headers=KEY, json={
        "job_id": "job-1", "outcome": "failed",
        "cancel_reason": "other", "cancel_reason_text": "  ",
        "labeler_id": "audit-1",
    })
    assert other.status_code in (400, 422)
    assert db.get_audit_label("job-1") is None

    ok = client.post("/api/audit-label-webhook", headers=KEY, json={
        "job_id": "job-1", "outcome": "failed",
        "cancel_reason": "layer_shift", "labeler_id": "audit-1",
    })
    assert ok.status_code == 200
    stored = db.get_audit_label("job-1")
    assert stored["audit_label"] == 1
    assert stored["audit_cancel_reason"] == "layer_shift"


def test_audit_label_empty_secret_still_503(tmp_db):
    seed_owned_job()
    force_select("job-1")
    client = make_client(secret=None)
    response = client.post("/api/audit-label-webhook", json={
        "job_id": "job-1", "outcome": "failed",
        "cancel_reason": "warping", "labeler_id": "audit-1",
    })
    assert response.status_code == 503
    assert db.get_audit_label("job-1") is None


def test_unselected_job_cannot_receive_an_audit_label(tmp_db):
    seed_owned_job()
    db.set_audit_rate(0.0)
    db.set_audit_rng(random.Random(0))
    assert db.maybe_select_for_audit("job-1", now=NOW) is False
    client = make_client()
    response = client.post("/api/audit-label-webhook", headers=KEY, json={
        "job_id": "job-1", "outcome": "failed",
        "cancel_reason": "warping", "labeler_id": "audit-1",
    })
    assert response.status_code in (404, 409)
    assert db.get_audit_label("job-1") is None
    assert db.get_job("job-1")["user_label"] == 1


def _base_branch_schema(path) -> None:
    """Schema of main at 9277b29 after PR 17, plus one labeled job."""
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE print_jobs (job_id TEXT PRIMARY KEY, printer_serial TEXT NOT NULL,"
        " printer_ip TEXT NOT NULL, subtask_name TEXT, gcode_file TEXT, start_time TEXT,"
        " end_time TEXT, final_state TEXT, print_error INTEGER, nozzle_temper REAL,"
        " bed_temper REAL, filament_type TEXT, user_label INTEGER, label_time TEXT,"
        " label_source TEXT, era INTEGER, layer_height REAL, infill_density REAL, wall_loops INTEGER,"
        " progress_pct_at_end INTEGER, actual_printer_serial TEXT, actual_filament_type TEXT,"
        " sliced_filament_type TEXT, declared_printer_serial TEXT,"
        " cancel_reason TEXT, cancel_reason_text TEXT)"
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
        " end_time, final_state, filament_type, user_label, label_source, cancel_reason)"
        " VALUES ('job-old', 'SER1', '10.0.0.1', 'ab123_bracket',"
        " '2026-10-01T10:00:00+00:00', '2026-10-01T11:00:00+00:00', 'CANCELED', 'PLA', 1, 'web',"
        " 'warping')"
    )
    conn.commit()
    conn.close()


def test_audit_migration_on_base_schema_is_rerunnable(tmp_path, monkeypatch):
    path = tmp_path / "base-schema.db"
    _base_branch_schema(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    db.init_db()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(print_jobs)")}
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        job = conn.execute("SELECT * FROM print_jobs WHERE job_id = 'job-old'").fetchone()
        n_jobs = conn.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0]
        audit_cols = {row["name"] for row in conn.execute("PRAGMA table_info(audit_labels)")}
    finally:
        conn.close()
    assert {"audit_selected", "audit_selected_at"} <= cols
    assert "audit_labels" in tables
    assert {
        "job_id", "audit_label", "audit_cancel_reason", "audit_cancel_reason_text",
        "audit_labeled_at", "audit_labeler_id",
    } <= audit_cols
    assert job["user_label"] == 1
    assert job["cancel_reason"] == "warping"
    assert job["audit_selected"] == 0
    assert n_jobs == 1
    db.init_db()
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0] == 1
        assert conn.execute(
            "SELECT cancel_reason FROM print_jobs WHERE job_id = 'job-old'"
        ).fetchone()[0] == "warping"
        assert conn.execute(
            "SELECT audit_selected FROM print_jobs WHERE job_id = 'job-old'"
        ).fetchone()[0] == 0
    finally:
        conn.close()


def test_first_startup_does_not_select_preexisting_finished_jobs(tmp_path, monkeypatch):
    path = tmp_path / "base-schema.db"
    _base_branch_schema(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO print_jobs (job_id, printer_serial, printer_ip, subtask_name, start_time,"
        " end_time, final_state, filament_type)"
        " VALUES ('job-old-2', 'SER1', '10.0.0.1', 'ab123_benchy',"
        " '2026-10-01T12:00:00+00:00', '2026-10-01T13:00:00+00:00', 'FINISH', 'PLA')"
    )
    conn.execute(
        "INSERT INTO print_jobs (job_id, printer_serial, printer_ip, subtask_name, start_time,"
        " end_time, final_state, filament_type)"
        " VALUES ('job-running', 'SER1', '10.0.0.1', 'ab123_running',"
        " '2026-10-02T10:00:00+00:00', NULL, NULL, 'PLA')"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    db.set_audit_rate(1.0)
    db.set_audit_rng(random.Random(0))
    db.select_pending_audits(now=NOW)
    assert db.get_job("job-old")["audit_selected"] == 0
    assert db.get_job("job-old-2")["audit_selected"] == 0
    assert db.get_job("job-running")["audit_selected"] is None

    db.update_job_end(
        job_id="job-running",
        end_time=iso(NOW),
        final_state="FINISH",
    )
    assert db.maybe_select_for_audit("job-running", now=NOW) is True
    assert db.get_job("job-running")["audit_selected"] == 1

    make_job("job-after", "ab123_after", end=iso(NOW))
    assert db.get_job("job-after")["audit_selected"] is None
    db.select_pending_audits(now=NOW)
    assert db.get_job("job-after")["audit_selected"] == 1

    conn = sqlite3.connect(path)
    conn.execute("UPDATE print_jobs SET audit_selected = 1 WHERE job_id = 'job-old'")
    conn.commit()
    conn.close()
    db.init_db()
    assert db.get_job("job-old")["audit_selected"] == 1
    assert db.get_job("job-old-2")["audit_selected"] == 0


def test_calibration_jobs_are_not_rolled(tmp_db):
    make_job("job-cal", "auto_cali_for_user.gcode")
    db.set_audit_rate(1.0)
    db.set_audit_rng(random.Random(0))
    assert db.maybe_select_for_audit("job-cal", now=NOW) is False
    row = db.get_job("job-cal")
    assert row["audit_selected"] == 0
    assert row["audit_selected_at"] == iso(NOW)
    db.select_pending_audits(now=NOW)
    assert db.get_job("job-cal")["audit_selected"] == 0


def test_job_end_rolls_the_audit_pick(tmp_db):
    import queue

    from mqtt_listener import PrinterMonitor

    db.set_audit_rate(1.0)
    db.set_audit_rng(random.Random(0))
    monitor = PrinterMonitor(
        hostname="10.0.0.9",
        serial="SER1",
        access_code="12345678",
        name="The Allee",
        event_queue=queue.Queue(),
    )

    class Msg:
        def __init__(self, payload):
            import json
            self.payload = json.dumps(payload).encode()

    def feed(**print_fields):
        monitor._on_message(None, None, Msg({"print": print_fields}))

    feed(gcode_state="IDLE")
    feed(gcode_state="RUNNING", subtask_name="ab123_benchy")
    feed(gcode_state="FINISH")
    rows = []
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM print_jobs").fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    assert rows[0]["final_state"] == "FINISH"
    assert rows[0]["audit_selected"] == 1
    assert rows[0]["audit_selected_at"]


def test_startup_catch_up_rolls_a_job_that_finished_after_install(tmp_db):
    make_job("job-down", "ab123_benchy")
    assert db.get_job("job-down")["audit_selected"] is None
    db.set_audit_rate(1.0)
    db.set_audit_rng(random.Random(0))
    db.select_pending_audits(now=NOW)
    row = db.get_job("job-down")
    assert row["audit_selected"] == 1
    assert row["audit_selected_at"] == iso(NOW)


def test_queue_excludes_unselected_jobs(tmp_db):
    seed_owned_job("job-picked", subtask="ab123_benchy")
    db.create_upload(
        "u2", "incoming/u2", "ab123", "bracket.gcode.3mf",
        "ab123_bracket.gcode.3mf", "any", iso(T0),
    )
    db.mark_uploaded("u2", None, iso(T0), status="done")
    make_job(
        "job-skipped", "ab123_bracket",
        start=iso(T0 + timedelta(hours=1)),
        end=iso(T0 + timedelta(hours=2)),
        state="CANCELED",
    )
    force_select("job-picked")
    db.set_audit_rate(0.0)
    db.set_audit_rng(random.Random(0))
    assert db.maybe_select_for_audit("job-skipped", now=NOW) is False
    client = make_client()
    body = client.get("/api/audit-queue", headers=KEY).json()
    ids = [row["job_id"] for row in body["jobs"]]
    assert ids == ["job-picked"]


def test_db_write_refuses_an_unselected_job(tmp_db):
    seed_owned_job()
    db.set_audit_rate(0.0)
    db.set_audit_rng(random.Random(0))
    assert db.maybe_select_for_audit("job-1", now=NOW) is False
    assert db.write_audit_label(
        "job-1", 1, iso(NOW), "audit-1", cancel_reason="warping",
    ) is False
    assert db.get_audit_label("job-1") is None
    assert db.get_job("job-1")["user_label"] == 1


def test_audit_queue_sorts_by_start_time_then_job_id(tmp_db):
    db.create_upload(
        "u-early", "incoming/u-early", "ab123", "early.gcode.3mf",
        "ab123_early.gcode.3mf", "any", iso(T0),
    )
    db.mark_uploaded("u-early", None, iso(T0), status="done")
    db.create_upload(
        "u-late", "incoming/u-late", "ab123", "late.gcode.3mf",
        "ab123_late.gcode.3mf", "any", iso(T0),
    )
    db.mark_uploaded("u-late", None, iso(T0), status="done")
    make_job(
        "job-early-start", "ab123_early",
        start=iso(T0 + timedelta(hours=1)),
        end=iso(T0 + timedelta(hours=8)),
        state="FINISH",
    )
    make_job(
        "job-late-start", "ab123_late",
        start=iso(T0 + timedelta(hours=3)),
        end=iso(T0 + timedelta(hours=4)),
        state="FINISH",
    )
    force_select("job-early-start")
    force_select("job-late-start")
    ids = [row["job_id"] for row in db.list_audit_queue(now=NOW)]
    assert ids == ["job-late-start", "job-early-start"]


def test_queue_excludes_jobs_outside_the_14_day_window(tmp_db):
    seed_owned_job("job-recent", subtask="ab123_benchy")
    force_select("job-recent")
    db.create_upload(
        "u-old", "incoming/u-old", "ab123", "old.gcode.3mf",
        "ab123_old.gcode.3mf", "any", iso(NOW - timedelta(days=20)),
    )
    db.mark_uploaded("u-old", None, iso(NOW - timedelta(days=20)), status="done")
    make_job(
        "job-stale", "ab123_old",
        start=iso(NOW - timedelta(days=20) + timedelta(hours=1)),
        end=iso(NOW - timedelta(days=20) + timedelta(hours=2)),
        state="FINISH",
    )
    force_select("job-stale")
    client = make_client()
    body = client.get("/api/audit-queue", headers=KEY).json()
    ids = [row["job_id"] for row in body["jobs"]]
    assert "job-recent" in ids
    assert "job-stale" not in ids
    assert body["window_days"] == 14
