from station import gcode_features
from station.archive_verify import verify_archived_upload


def _row(**kwargs):
    base = {
        "archive_path": "stu/file.gcode.3mf",
        "file_sha256": "abc",
        "archive_file_size": 10,
    }
    base.update(kwargs)
    return base


def test_verify_ok_when_path_hash_and_sizes_match(tmp_path):
    inbox = tmp_path / "inbox"
    archive = inbox / "stu" / "file.gcode.3mf"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"x" * 10)
    sha = gcode_features.sha256_file(archive)
    ok, reason = verify_archived_upload(
        inbox,
        _row(file_sha256=sha, archive_file_size=10),
        blob_byte_size=10,
    )
    assert ok and reason == ""


def test_verify_ok_zero_byte_blob_size(tmp_path):
    inbox = tmp_path / "inbox"
    archive = inbox / "stu" / "empty.gcode.3mf"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"")
    sha = gcode_features.sha256_file(archive)
    ok, reason = verify_archived_upload(
        inbox,
        _row(file_sha256=sha, archive_file_size=0, archive_path="stu/empty.gcode.3mf"),
        blob_byte_size=0,
    )
    assert ok and reason == ""


def test_verify_rejects_missing_archive(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    ok, reason = verify_archived_upload(inbox, _row())
    assert not ok and "missing" in reason


def test_verify_rejects_sha_mismatch(tmp_path):
    inbox = tmp_path / "inbox"
    archive = inbox / "stu" / "file.gcode.3mf"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"data")
    ok, reason = verify_archived_upload(
        inbox, _row(file_sha256="deadbeef", archive_file_size=4)
    )
    assert not ok and reason == "sha256 mismatch"


def test_verify_rejects_blob_size_mismatch(tmp_path):
    inbox = tmp_path / "inbox"
    archive = inbox / "stu" / "file.gcode.3mf"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"12345")
    sha = gcode_features.sha256_file(archive)
    ok, reason = verify_archived_upload(
        inbox, _row(file_sha256=sha, archive_file_size=5), blob_byte_size=99
    )
    assert not ok and reason == "blob size mismatch"


def test_verify_rejects_stored_size_mismatch(tmp_path):
    inbox = tmp_path / "inbox"
    archive = inbox / "stu" / "file.gcode.3mf"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"12345")
    sha = gcode_features.sha256_file(archive)
    ok, reason = verify_archived_upload(
        inbox, _row(file_sha256=sha, archive_file_size=1)
    )
    assert not ok and reason == "archive_file_size mismatch"


def test_verify_rejects_path_escape(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    outside = tmp_path / "outside.gcode.3mf"
    outside.write_bytes(b"x")
    sha = gcode_features.sha256_file(outside)
    ok, reason = verify_archived_upload(
        inbox,
        _row(
            archive_path="../outside.gcode.3mf",
            file_sha256=sha,
            archive_file_size=1,
        ),
    )
    assert not ok and reason == "archive_path escapes inbox_dir"