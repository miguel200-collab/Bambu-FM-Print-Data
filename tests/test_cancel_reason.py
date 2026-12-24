"""Cancel/failure reason saved with a human label."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

import database as db
from station import api_server
from station.cancel_reasons import CANCEL_REASONS
from tests.conftest import make_job

SECRET = "s3cret-key"
KEY = {"x-station-key": SECRET}
T0 = datetime(2026, 10, 1, 9, 0, 0, tzinfo=timezone.utc)
NOW = T0 + timedelta(days=2)
NOTE_MAX = 200


def iso(dt: datetime) -> str:
    return dt.isoformat()


def make_client(secret=SECRET):
    app = api_server.create_app(
        lambda: [],
        webhook_secret=secret,
        now_fn=lambda: NOW,
    )
    return TestClient(app)


def seed_owned_job(tmp_db, job_id="job-1", student="ab123", subtask="ab123_benchy"):
    db.create_upload(
        "u1", "incoming/u1", student, "benchy.gcode.3mf",
        f"{subtask}.gcode.3mf", "any", iso(T0),
    )
    db.mark_uploaded("u1", None, iso(T0), status="done")
    make_job(job_id, subtask, start=iso(T0 + timedelta(hours=1)), end=iso(T0 + timedelta(hours=2)))
    return db.ensure_label_token("u1")


def label(client, token, **over):
    body = {
        "job_id": "job-1",
        "outcome": "failed",
        "source": "web",
        "netid": "ab123",
        "label_token": token,
        "cancel_reason": "spaghetti_detached",
    }
    body.update(over)
    return client.post("/api/label-webhook", json=body, headers=KEY)


def test_failed_label_saves_machine_code_and_lists_it(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    response = label(client, token, cancel_reason="warping")
    assert response.status_code == 200
    row = db.get_job("job-1")
    assert row["user_label"] == 1
    assert row["cancel_reason"] == "warping"
    assert row["cancel_reason_text"] is None

    listed = client.get("/api/my-prints?netid=ab123", headers=KEY).json()["prints"][0]
    assert listed["cancel_reason"] == "warping"
    assert listed["cancel_reason_text"] is None
    assert listed["user_label"] == 1


def test_other_reason_strips_text_and_reads_back(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    response = label(
        client, token,
        cancel_reason="other",
        cancel_reason_text="  nozzle hit the clip  ",
    )
    assert response.status_code == 200
    row = db.get_job("job-1")
    assert row["cancel_reason"] == "other"
    assert row["cancel_reason_text"] == "nozzle hit the clip"
    listed = client.get("/api/my-prints?netid=ab123", headers=KEY).json()["prints"][0]
    assert listed["cancel_reason"] == "other"
    assert listed["cancel_reason_text"] == "nozzle hit the clip"


def test_relabel_returns_saved_reason_then_clears_on_success(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    assert label(client, token, cancel_reason="layer_shift").status_code == 200
    listed = client.get("/api/my-prints?netid=ab123", headers=KEY).json()["prints"][0]
    assert listed["cancel_reason"] == "layer_shift"

    ok = label(client, token, outcome="succeeded", cancel_reason=None)
    assert ok.status_code == 200
    row = db.get_job("job-1")
    assert row["user_label"] == 0
    assert row["cancel_reason"] is None
    assert row["cancel_reason_text"] is None


def test_unknown_reason_is_rejected_and_writes_nothing(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    response = label(client, token, cancel_reason="Spaghetti/detached")
    assert response.status_code in (400, 422)
    row = db.get_job("job-1")
    assert row["user_label"] is None
    assert row["cancel_reason"] is None


def test_legacy_failed_label_without_reason_saves_null_reason(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    omitted = {
        "job_id": "job-1",
        "outcome": "failed",
        "source": "web",
        "netid": "ab123",
        "label_token": token,
    }
    response = client.post("/api/label-webhook", json=omitted, headers=KEY)
    assert response.status_code == 200
    row = db.get_job("job-1")
    assert row["user_label"] == 1
    assert row["cancel_reason"] is None
    assert row["cancel_reason_text"] is None

    response = label(client, token, cancel_reason=None)
    assert response.status_code == 200
    row = db.get_job("job-1")
    assert row["user_label"] == 1
    assert row["cancel_reason"] is None
    assert row["cancel_reason_text"] is None


def test_empty_string_reason_is_rejected(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    for reason in ("", "   "):
        response = label(client, token, cancel_reason=reason)
        assert response.status_code in (400, 422), reason
        assert db.get_job("job-1")["user_label"] is None


def test_note_of_exactly_200_characters_is_accepted(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    note = "n" * NOTE_MAX
    response = label(client, token, cancel_reason="other", cancel_reason_text=f"  {note}  ")
    assert response.status_code == 200
    row = db.get_job("job-1")
    assert row["cancel_reason"] == "other"
    assert row["cancel_reason_text"] == note


def test_note_with_null_reason_is_not_stored(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    response = label(
        client, token,
        cancel_reason=None,
        cancel_reason_text="should not be stored",
    )
    assert response.status_code == 200
    row = db.get_job("job-1")
    assert row["user_label"] == 1
    assert row["cancel_reason"] is None
    assert row["cancel_reason_text"] is None


def test_note_with_non_other_reason_is_stored_as_null(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    response = label(
        client, token,
        cancel_reason="warping",
        cancel_reason_text="should not be stored",
    )
    assert response.status_code == 200
    row = db.get_job("job-1")
    assert row["cancel_reason"] == "warping"
    assert row["cancel_reason_text"] is None


def test_station_reason_list_matches_shared_fixture():
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "cancel_reasons.json").read_text(encoding="utf-8")
    )
    assert [{"code": code, "label": label} for code, label in CANCEL_REASONS] == fixture


def test_other_without_text_is_rejected(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    for text in (None, "", "   "):
        response = label(client, token, cancel_reason="other", cancel_reason_text=text)
        assert response.status_code in (400, 422), text
        assert db.get_job("job-1")["user_label"] is None


def test_reason_text_over_cap_is_rejected(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    response = label(
        client, token,
        cancel_reason="other",
        cancel_reason_text="x" * (NOTE_MAX + 1),
    )
    assert response.status_code in (400, 422)
    assert db.get_job("job-1")["user_label"] is None


def test_succeeded_with_reason_is_rejected(tmp_db):
    token = seed_owned_job(tmp_db)
    client = make_client()
    response = label(client, token, outcome="succeeded", cancel_reason="adhesion")
    assert response.status_code in (400, 422)
    assert db.get_job("job-1")["user_label"] is None


def test_ambiguous_match_is_409_and_writes_no_reason(tmp_db):
    db.create_upload("u1", "incoming/u1", "ab123", "shared.gcode.3mf",
                     "shared.gcode.3mf", "any", iso(T0))
    db.mark_uploaded("u1", None, iso(T0), status="done")
    db.create_upload("u2", "incoming/u2", "cd456", "shared.gcode.3mf",
                     "shared.gcode.3mf", "any", iso(T0 + timedelta(hours=1)))
    db.mark_uploaded("u2", None, iso(T0 + timedelta(hours=1)), status="done")
    make_job("job-amb", "shared", start=iso(T0 + timedelta(hours=3)), end=iso(T0 + timedelta(hours=4)))
    token = db.ensure_label_token("u2")
    client = make_client()
    response = client.post("/api/label-webhook", headers=KEY, json={
        "job_id": "job-amb",
        "outcome": "failed",
        "source": "web",
        "netid": "cd456",
        "label_token": token,
        "cancel_reason": "nope",
    })
    assert response.status_code == 409
    row = db.get_job("job-amb")
    assert row["user_label"] is None
    assert row["cancel_reason"] is None
    assert row["cancel_reason_text"] is None


def test_empty_webhook_secret_still_503(tmp_db):
    seed_owned_job(tmp_db)
    client = make_client(secret=None)
    response = client.post("/api/label-webhook", json={
        "job_id": "job-1",
        "outcome": "failed",
        "netid": "ab123",
        "cancel_reason": "adhesion",
    })
    assert response.status_code == 503
    assert db.get_job("job-1")["user_label"] is None


def _base_branch_schema(path) -> None:
    """Schema of cursor/job-end-actuals-e9ed at b61b804, plus one labeled job."""
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE print_jobs (job_id TEXT PRIMARY KEY, printer_serial TEXT NOT NULL,"
        " printer_ip TEXT NOT NULL, subtask_name TEXT, gcode_file TEXT, start_time TEXT,"
        " end_time TEXT, final_state TEXT, print_error INTEGER, nozzle_temper REAL,"
        " bed_temper REAL, filament_type TEXT, user_label INTEGER, label_time TEXT,"
        " label_source TEXT, era INTEGER, layer_height REAL, infill_density REAL, wall_loops INTEGER,"
        " progress_pct_at_end INTEGER, actual_printer_serial TEXT, actual_filament_type TEXT,"
        " sliced_filament_type TEXT, declared_printer_serial TEXT)"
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
        " end_time, final_state, filament_type, user_label, label_source)"
        " VALUES ('job-old', 'SER1', '10.0.0.1', 'ab123_bracket',"
        " '2026-10-01T10:00:00+00:00', '2026-10-01T11:00:00+00:00', 'CANCELED', 'PLA', 1, 'web')"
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
        n_jobs = conn.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0]
    finally:
        conn.close()
    assert {"cancel_reason", "cancel_reason_text"} <= cols
    assert job["user_label"] == 1
    assert job["final_state"] == "CANCELED"
    assert job["filament_type"] == "PLA"
    assert job["cancel_reason"] is None
    assert job["cancel_reason_text"] is None
    assert n_jobs == 1
    db.init_db()
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0] == 1
        assert conn.execute(
            "SELECT user_label FROM print_jobs WHERE job_id = 'job-old'"
        ).fetchone()[0] == 1
    finally:
        conn.close()
