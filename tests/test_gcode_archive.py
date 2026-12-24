"""Research G-code archive: SHA-256 copies, job links, disk warning, migration."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import database as db
from station import file_watcher as fw
from station import gcode_archive as ga
from station import gcode_features as gf
from tests.helpers import build_3mf

T0 = datetime(2026, 10, 1, 9, 0, 0, tzinfo=timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def good_3mf_bytes(tmp_path: Path, **kw) -> bytes:
    return build_3mf(tmp_path / "payload.gcode.3mf", **kw).read_bytes()


def blob_url(suffix: str) -> str:
    return f"https://store123.public.blob.vercel-storage.com/{suffix}"


def blob(filename: str = "bracket.gcode.3mf", url: str | None = None, name: str = "ab123"):
    pathname = f"incoming/{name}__any__{filename}"
    return {"pathname": pathname, "url": url or blob_url(pathname)}


@pytest.fixture
def harness(tmp_db, tmp_path, monkeypatch):
    ga.reset_disk_status()
    watcher = fw.FileWatcher(
        blob_token="tok",
        get_monitors=lambda: [],
        base_dir=tmp_path,
        inbox_dir=tmp_path / "inbox",
        archive_disk_warn_bytes=ga.DEFAULT_ARCHIVE_DISK_WARN_BYTES,
        archive_min_free_bytes=1,
    )
    payload = {"bytes": b""}

    def fake_download(blob, dest):
        dest.write_bytes(payload["bytes"])

    monkeypatch.setattr(watcher, "_download_blob", fake_download)
    monkeypatch.setattr(watcher, "_delete_blob", lambda blob: True)
    return type("H", (), {"tmp_path": tmp_path, "watcher": watcher, "payload": payload, "inbox": tmp_path / "inbox"})


def _upload_row(upload_id: str | None = None):
    rows = db.list_recent_uploads(20)
    if upload_id is None:
        return rows[0]
    return next(r for r in rows if r["upload_id"] == upload_id)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _start_job(job_id: str, subtask: str, start: datetime) -> None:
    db.create_job(
        job_id=job_id,
        printer_serial="SER1",
        printer_ip="10.0.0.1",
        start_time=_iso(start),
        subtask_name=subtask,
    )
    db.link_job_gcode_archive(job_id)


# --------------------------------------------------------------------------- (a)


def test_processed_upload_is_archived_and_tied_to_job_id_and_sha256(harness):
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    harness.watcher._process_blob(blob())
    upload = _upload_row()
    unmatched = db.gcode_archive_for_upload(upload["upload_id"])
    assert unmatched is not None
    assert unmatched["file_sha256"] == upload["file_sha256"]
    research = harness.inbox / unmatched["archive_path"]
    assert research.is_file()

    start = datetime.now(timezone.utc) + timedelta(minutes=5)
    _start_job("job-a", "ab123_bracket", start)
    linked = db.gcode_archive_for_job("job-a")
    assert linked is not None
    assert linked["job_id"] == "job-a"
    assert linked["file_sha256"] == upload["file_sha256"]
    assert linked["upload_id"] == upload["upload_id"]
    path = harness.inbox / linked["archive_path"]
    assert path.is_file()
    assert path.read_bytes() == harness.payload["bytes"]


# --------------------------------------------------------------------------- (b)


def test_same_filename_different_content_keeps_both_files_and_rows(harness):
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["A"])
    first_bytes = harness.payload["bytes"]
    harness.watcher._process_blob(blob(url=blob_url("first")))
    first = _upload_row()
    start1 = datetime.now(timezone.utc) + timedelta(minutes=5)
    _start_job("job-b1", "ab123_bracket", start1)

    harness.payload["bytes"] = good_3mf_bytes(
        harness.tmp_path, names=["A"], config_overrides={"wall_loops": "6"}
    )
    second_bytes = harness.payload["bytes"]
    harness.watcher._process_blob(blob(url=blob_url("second")))
    second = _upload_row()
    start2 = datetime.now(timezone.utc) + timedelta(minutes=6)
    _start_job("job-b2", second["renamed_filename"].replace(".gcode.3mf", ""), start2)

    row1 = db.gcode_archive_for_job("job-b1")
    row2 = db.gcode_archive_for_job("job-b2")
    assert row1 is not None and row2 is not None
    assert row1["file_sha256"] != row2["file_sha256"]
    path1 = harness.inbox / row1["archive_path"]
    path2 = harness.inbox / row2["archive_path"]
    assert path1 != path2
    assert path1.read_bytes() == first_bytes
    assert path2.read_bytes() == second_bytes
    assert first["upload_id"] != second["upload_id"]
    inbox_files = list((harness.inbox / "ab123").glob("*.gcode.3mf"))
    assert len(inbox_files) == 2


# --------------------------------------------------------------------------- (c)


def test_archived_file_sha256_matches_recorded_hash(harness):
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    harness.watcher._process_blob(blob())
    upload = _upload_row()
    start = datetime.now(timezone.utc) + timedelta(minutes=5)
    _start_job("job-c", "ab123_bracket", start)
    row = db.gcode_archive_for_job("job-c")
    assert row is not None
    archived = harness.inbox / row["archive_path"]
    assert _sha256(archived) == row["file_sha256"]
    assert gf.sha256_file(archived) == upload["file_sha256"]
    inbox_copy = harness.inbox / row["inbox_path"]
    assert _sha256(inbox_copy) == row["file_sha256"]


# --------------------------------------------------------------------------- (d)


def test_disk_warning_triggers_at_threshold_without_deleting(harness, caplog):
    harness.watcher._archive_disk_warn_bytes = 1
    harness.watcher._archive_min_free_bytes = 1
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    with caplog.at_level("WARNING", logger="station.gcode_archive"):
        harness.watcher._process_blob(blob())
    status = ga.last_disk_status()
    assert status is not None
    assert status["over_threshold"] is True
    assert status["used_bytes"] >= 1
    assert "Archives were not deleted" in caplog.text
    upload = _upload_row()
    research = harness.inbox / db.gcode_archive_for_upload(upload["upload_id"])["archive_path"]
    inbox_file = harness.inbox / "ab123" / "ab123_bracket.gcode.3mf"
    assert research.is_file()
    assert inbox_file.is_file()
    assert research.read_bytes() == harness.payload["bytes"]


def test_disk_check_below_threshold_does_not_warn(tmp_path, caplog):
    ga.reset_disk_status()
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "tiny.gcode.3mf").write_bytes(b"abc")
    with caplog.at_level("WARNING", logger="station.gcode_archive"):
        status = ga.check_disk(inbox, warn_bytes=10_000_000, min_free_bytes=1)
    assert status["over_used"] is False
    assert "Archive disk threshold reached" not in caplog.text
    assert (inbox / "tiny.gcode.3mf").exists()


# --------------------------------------------------------------------------- (e)


def _current_schema_copy(path: Path) -> None:
    """A database with the schema that shipped on main at 458fce5, plus one row."""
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
        "INSERT INTO print_jobs (job_id, printer_serial, printer_ip, subtask_name, start_time)"
        " VALUES ('job-old', 'SER1', '10.0.0.1', 'ab123_bracket', '2026-10-01T10:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO uploads (upload_id, blob_key, student_name, renamed_filename, upload_status,"
        " received_at, file_sha256, archive_path, archive_file_size)"
        " VALUES ('u-old', 'k', 'ab123', 'ab123_bracket.gcode.3mf', 'done',"
        " '2026-10-01T09:00:00+00:00', ?, 'ab123/ab123_bracket.gcode.3mf', 12)",
        ("a" * 64,),
    )
    conn.commit()
    conn.close()


def test_migration_on_current_schema_copy_is_rerunnable(tmp_path, monkeypatch):
    path = tmp_path / "current-schema.db"
    _current_schema_copy(path)
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    db.init_db()
    conn = sqlite3.connect(path)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        upload = conn.execute(
            "SELECT upload_id, archive_path, file_sha256 FROM uploads WHERE upload_id = 'u-old'"
        ).fetchone()
        job = conn.execute("SELECT job_id, subtask_name FROM print_jobs WHERE job_id = 'job-old'").fetchone()
        archive_cols = {row[1] for row in conn.execute("PRAGMA table_info(gcode_archives)")}
        n_archives = conn.execute("SELECT COUNT(*) FROM gcode_archives").fetchone()[0]
    finally:
        conn.close()
    assert "gcode_archives" in tables
    assert upload == ("u-old", "ab123/ab123_bracket.gcode.3mf", "a" * 64)
    assert job == ("job-old", "ab123_bracket")
    assert {"job_id", "file_sha256", "archive_path", "upload_id"} <= archive_cols
    assert n_archives == 0
    db.init_db()
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM uploads").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0] == 1
    finally:
        conn.close()


def test_reprint_of_the_same_upload_gets_its_own_job_row(harness):
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    harness.watcher._process_blob(blob())
    start1 = datetime.now(timezone.utc) + timedelta(minutes=5)
    start2 = datetime.now(timezone.utc) + timedelta(minutes=10)
    _start_job("job-r1", "ab123_bracket", start1)
    _start_job("job-r2", "ab123_bracket", start2)
    a = db.gcode_archive_for_job("job-r1")
    b = db.gcode_archive_for_job("job-r2")
    assert a is not None and b is not None
    assert a["job_id"] != b["job_id"]
    assert a["file_sha256"] == b["file_sha256"]
    assert a["archive_path"] == b["archive_path"]
    assert (harness.inbox / a["archive_path"]).is_file()
