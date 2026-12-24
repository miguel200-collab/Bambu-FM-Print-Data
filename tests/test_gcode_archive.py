"""Research G-code archive: SHA-256 copies, job links, disk warning, migration."""

from __future__ import annotations

import hashlib
import json
import queue
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import database as db
from mqtt_listener import PrinterMonitor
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
    assert unmatched["archive_path"] == ga.research_relpath(upload["file_sha256"])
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


# --------------------------------------------------------------------------- fix-round coverage


def test_job_link_before_research_row_never_stores_inbox_path(tmp_db):
    """A match that happens before gcode_archives exists must not record the inbox path."""
    sha = "ab" * 32
    inbox_path = "ab123/ab123_bracket.gcode.3mf"
    db.create_upload(
        "u-early", "k-early", "ab123", "bracket.gcode.3mf", "ab123_bracket.gcode.3mf",
        "any", _iso(T0),
    )
    db.mark_uploaded("u-early", None, _iso(T0), status="done")
    db.set_upload_archive("u-early", inbox_path, sha, 12)
    db.create_job(
        job_id="job-early",
        printer_serial="SER1",
        printer_ip="10.0.0.1",
        start_time=_iso(T0 + timedelta(minutes=5)),
        subtask_name="ab123_bracket",
    )
    linked = db.link_job_gcode_archive("job-early")
    assert linked is not None
    assert linked["job_id"] == "job-early"
    assert linked["file_sha256"] == sha
    assert linked["archive_path"] == ga.research_relpath(sha)
    assert linked["archive_path"] != inbox_path
    assert not str(linked["archive_path"]).startswith("ab123/")


def test_job_link_without_sha_stays_unlinked(tmp_db):
    db.create_upload(
        "u-nosha", "k-nosha", "ab123", "bracket.gcode.3mf", "ab123_bracket.gcode.3mf",
        "any", _iso(T0),
    )
    db.mark_uploaded("u-nosha", None, _iso(T0), status="done")
    db.set_upload_archive("u-nosha", "ab123/ab123_bracket.gcode.3mf", "", 12)
    db.create_job(
        job_id="job-nosha",
        printer_serial="SER1",
        printer_ip="10.0.0.1",
        start_time=_iso(T0 + timedelta(minutes=5)),
        subtask_name="ab123_bracket",
    )
    assert db.link_job_gcode_archive("job-nosha") is None
    assert db.gcode_archive_for_job("job-nosha") is None


def test_free_space_warning_triggers_without_deleting(tmp_path, monkeypatch, caplog):
    ga.reset_disk_status()
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    kept = inbox / "tiny.gcode.3mf"
    kept.write_bytes(b"abc")

    class Usage:
        free = 100
        total = 10_000
        used = 9_900

    monkeypatch.setattr(ga.shutil, "disk_usage", lambda _path: Usage())
    with caplog.at_level("WARNING", logger="station.gcode_archive"):
        status = ga.check_disk(inbox, warn_bytes=10_000_000, min_free_bytes=1_000)
    assert status["over_used"] is False
    assert status["over_free"] is True
    assert status["over_threshold"] is True
    assert "Archives were not deleted" in caplog.text
    assert kept.read_bytes() == b"abc"


def test_identical_bytes_are_stored_once(harness):
    payload = good_3mf_bytes(harness.tmp_path, names=["Same"])
    harness.payload["bytes"] = payload
    harness.watcher._process_blob(blob(filename="one.gcode.3mf", url=blob_url("one")))
    first = _upload_row()
    harness.watcher._process_blob(blob(filename="two.gcode.3mf", url=blob_url("two")))
    second = _upload_row()
    assert first["upload_id"] != second["upload_id"]
    assert first["file_sha256"] == second["file_sha256"]
    research = list((harness.inbox / ga.RESEARCH_DIRNAME).glob("*.gcode.3mf"))
    assert len(research) == 1
    assert research[0].read_bytes() == payload
    row1 = db.gcode_archive_for_upload(first["upload_id"])
    row2 = db.gcode_archive_for_upload(second["upload_id"])
    assert row1 is not None and row2 is not None
    assert row1["archive_path"] == row2["archive_path"] == ga.research_relpath(first["file_sha256"])


def test_hash_mismatch_rewrites_research_copy_from_matching_inbox(tmp_path, caplog):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    source = inbox / "ab123" / "ab123_bracket.gcode.3mf"
    source.parent.mkdir()
    source.write_bytes(b"good-bytes")
    sha = hashlib.sha256(b"good-bytes").hexdigest()
    dest = ga.research_abspath(inbox, sha)
    dest.parent.mkdir()
    dest.write_bytes(b"corrupt")
    with caplog.at_level("WARNING", logger="station.gcode_archive"):
        rel = ga.store_research_copy(inbox, source, sha)
    assert rel == ga.research_relpath(sha)
    assert dest.read_bytes() == b"good-bytes"
    assert source.read_bytes() == b"good-bytes"
    assert "rewriting it from the inbox file" in caplog.text


def test_hash_mismatch_leaves_research_copy_when_inbox_hash_differs(tmp_path, caplog):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    source = inbox / "ab123" / "ab123_bracket.gcode.3mf"
    source.parent.mkdir()
    source.write_bytes(b"other-bytes")
    sha = hashlib.sha256(b"good-bytes").hexdigest()
    dest = ga.research_abspath(inbox, sha)
    dest.parent.mkdir()
    dest.write_bytes(b"corrupt")
    with caplog.at_level("WARNING", logger="station.gcode_archive"):
        ga.store_research_copy(inbox, source, sha)
    assert dest.read_bytes() == b"corrupt"
    assert source.read_bytes() == b"other-bytes"
    assert "leaving the research file unchanged" in caplog.text
    assert "leaving both files" not in caplog.text


def test_netid_gcode_cannot_collide_with_research_folder(harness):
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    harness.watcher._process_blob(blob(name="_gcode"))
    upload = _upload_row()
    student_dir = harness.inbox / "_gcode"
    research_dir = harness.inbox / ga.RESEARCH_DIRNAME
    assert student_dir.is_dir()
    assert research_dir.is_dir()
    assert student_dir.resolve() != research_dir.resolve()
    student_files = list(student_dir.glob("*.gcode.3mf"))
    research_files = list(research_dir.glob("*.gcode.3mf"))
    assert len(student_files) == 1
    assert len(research_files) == 1
    assert student_files[0].read_bytes() == research_files[0].read_bytes() == harness.payload["bytes"]
    row = db.gcode_archive_for_upload(upload["upload_id"])
    assert row is not None
    assert row["archive_path"].startswith(f"{ga.RESEARCH_DIRNAME}/")
    assert "#" in ga.RESEARCH_DIRNAME


def test_watcher_start_catch_up_writes_missing_research_copy(harness, monkeypatch):
    payload = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    sha = hashlib.sha256(payload).hexdigest()
    inbox_rel = "ab123/ab123_bracket.gcode.3mf"
    dest = harness.inbox / inbox_rel
    dest.parent.mkdir(parents=True)
    dest.write_bytes(payload)
    db.create_upload(
        "u-catch", "k-catch", "ab123", "bracket.gcode.3mf", "ab123_bracket.gcode.3mf",
        "any", _iso(T0),
    )
    db.mark_uploaded("u-catch", None, _iso(T0), status="done")
    db.set_upload_archive("u-catch", inbox_rel, sha, len(payload))
    assert db.gcode_archive_for_upload("u-catch") is None
    monkeypatch.setattr(
        harness.watcher, "_list_pending_blobs", lambda: fw.BlobListResult([], True),
    )
    harness.watcher.start()
    try:
        row = db.gcode_archive_for_upload("u-catch")
        assert row is not None
        assert row["archive_path"] == ga.research_relpath(sha)
        research = harness.inbox / row["archive_path"]
        assert research.is_file()
        assert research.read_bytes() == payload
        assert dest.is_file()
    finally:
        harness.watcher.stop()


class _MqttMsg:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()


def _feed(monitor, **print_fields):
    monitor._on_message(None, None, _MqttMsg({"print": print_fields}))


def _monitor():
    return PrinterMonitor(
        hostname="10.0.0.9",
        serial="SER1",
        access_code="12345678",
        name="The Allee",
        event_queue=queue.Queue(),
    )


def test_mqtt_job_start_fills_job_id(harness):
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    harness.watcher._process_blob(blob())
    upload = _upload_row()
    monitor = _monitor()
    _feed(monitor, gcode_state="IDLE")
    _feed(monitor, gcode_state="RUNNING", subtask_name="ab123_bracket")
    job_id = monitor._current_job_id
    assert job_id
    linked = db.gcode_archive_for_job(job_id, link=False)
    assert linked is not None
    assert linked["job_id"] == job_id
    assert linked["upload_id"] == upload["upload_id"]
    assert linked["archive_path"] == ga.research_relpath(upload["file_sha256"])


def test_mqtt_job_end_fills_job_id(harness):
    monitor = _monitor()
    _feed(monitor, gcode_state="IDLE")
    _feed(monitor, gcode_state="RUNNING", subtask_name="ab123_bracket")
    job_id = monitor._current_job_id
    assert job_id
    assert db.gcode_archive_for_job(job_id, link=False) is None
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    harness.watcher._process_blob(blob())
    upload = _upload_row()
    assert db.gcode_archive_for_job(job_id, link=False) is None
    _feed(monitor, gcode_state="FINISH")
    linked = db.gcode_archive_for_job(job_id, link=False)
    assert linked is not None
    assert linked["job_id"] == job_id
    assert linked["upload_id"] == upload["upload_id"]
    assert linked["archive_path"] == ga.research_relpath(upload["file_sha256"])


def test_mqtt_ambiguous_match_stays_unlinked(tmp_db):
    now = datetime.now(timezone.utc)
    for upload_id, student in (("u-amb-a", "ab123"), ("u-amb-b", "cd456")):
        db.create_upload(
            upload_id, f"k-{upload_id}", student, "shared.gcode.3mf", "shared.gcode.3mf",
            "any", _iso(now),
        )
        db.mark_uploaded(upload_id, None, _iso(now), status="done")
        db.set_upload_archive(upload_id, f"{student}/shared.gcode.3mf", "cd" * 32, 12)
    monitor = _monitor()
    _feed(monitor, gcode_state="IDLE")
    _feed(monitor, gcode_state="RUNNING", subtask_name="shared")
    job_id = monitor._current_job_id
    assert job_id
    assert db.find_upload_for_job("shared", db.get_job(job_id)["start_time"]).confidence == "ambiguous"
    assert db.gcode_archive_for_job(job_id, link=False) is None
    _feed(monitor, gcode_state="FINISH")
    assert db.gcode_archive_for_job(job_id, link=False) is None


def test_link_fills_the_unmatched_archive_row(harness):
    harness.payload["bytes"] = good_3mf_bytes(harness.tmp_path, names=["Bracket"])
    harness.watcher._process_blob(blob())
    upload = _upload_row()
    unmatched = db.gcode_archive_for_upload(upload["upload_id"])
    assert unmatched is not None
    assert unmatched["job_id"] is None
    archive_id = unmatched["archive_id"]
    start = datetime.now(timezone.utc) + timedelta(minutes=5)
    _start_job("job-fill", "ab123_bracket", start)
    linked = db.gcode_archive_for_job("job-fill", link=False)
    assert linked is not None
    assert linked["archive_id"] == archive_id
    assert linked["job_id"] == "job-fill"
    conn = sqlite3.connect(db.DB_PATH)
    try:
        n_rows = conn.execute(
            "SELECT COUNT(*) FROM gcode_archives WHERE upload_id = ?",
            (upload["upload_id"],),
        ).fetchone()[0]
        n_unmatched = conn.execute(
            "SELECT COUNT(*) FROM gcode_archives WHERE upload_id = ? AND job_id IS NULL",
            (upload["upload_id"],),
        ).fetchone()[0]
    finally:
        conn.close()
    assert n_rows == 1
    assert n_unmatched == 0


def test_research_copy_publishes_with_tmp_and_os_replace(tmp_path, monkeypatch):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    source = inbox / "src.gcode.3mf"
    payload = b"payload-bytes"
    source.write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()
    dest = ga.research_abspath(inbox, sha)
    copies: list[Path] = []
    replaces: list[tuple[Path, Path]] = []
    real_copy2 = ga.shutil.copy2
    real_replace = ga.os.replace

    def copy2(src, dst, *args, **kwargs):
        copies.append(Path(dst))
        assert Path(dst) != dest
        assert Path(dst).name.endswith(".tmp")
        assert not dest.exists()
        return real_copy2(src, dst, *args, **kwargs)

    def replace(src, dst):
        replaces.append((Path(src), Path(dst)))
        assert Path(src).name.endswith(".tmp")
        assert Path(dst) == dest
        assert Path(src).is_file()
        assert Path(src).read_bytes() == payload
        assert not dest.exists()
        return real_replace(src, dst)

    monkeypatch.setattr(ga.shutil, "copy2", copy2)
    monkeypatch.setattr(ga.os, "replace", replace)
    rel = ga.store_research_copy(inbox, source, sha)
    assert rel == ga.research_relpath(sha)
    assert copies == [dest.with_name(dest.name + ".tmp")]
    assert replaces == [(dest.with_name(dest.name + ".tmp"), dest)]
    assert dest.read_bytes() == payload
    assert not dest.with_name(dest.name + ".tmp").exists()
