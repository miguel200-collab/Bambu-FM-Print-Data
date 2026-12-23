"""Tests for analysis.blob_cleanup buckets and delete safeguards."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

import analysis.blob_cleanup as cleanup
import database as db
from station import gcode_features
from station.blob_client import BlobClient, BlobListResult
from station.file_watcher import FileWatcher, blob_identity
from station.path_mask import mask_pathname
from tests.test_file_watcher import good_3mf_bytes

NETID = "ab1234"


def _blob(pathname: str, *, size: int = 100, uploaded_at: str | None = None) -> dict:
    return {
        "pathname": pathname,
        "url": f"https://abc.public.blob.vercel-storage.com/{pathname}",
        "size": size,
        "uploadedAt": uploaded_at or "2025-01-01T00:00:00.000Z",
    }


def _listed(*blobs: dict) -> BlobListResult:
    return BlobListResult(list(blobs), True)


@pytest.fixture
def inbox(tmp_path):
    root = tmp_path / "inbox"
    root.mkdir()
    return root


@pytest.fixture
def config(tmp_path, inbox):
    cfg = {
        "printers": [{"name": "p", "ip": "1.1.1.1", "serial": "S", "access_code": "x"}],
        "web": {
            "blob_token": "test-token",
            "inbox_dir": str(inbox),
        },
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    return path


def _archive_file(inbox: Path, rel: str, data: bytes) -> str:
    dest = inbox / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return gcode_features.sha256_file(dest)


def _done_row(
    blob: dict,
    inbox: Path,
    rel: str,
    data: bytes,
    *,
    upload_id: str = "u1",
):
    sha = _archive_file(inbox, rel, data)
    size = len(data)
    key = blob_identity(blob)
    db.create_upload(
        upload_id=upload_id,
        blob_key=key,
        student_name=NETID,
        original_filename="f.gcode.3mf",
        renamed_filename="f.gcode.3mf",
        target_printer="any",
        received_at="2025-01-01T00:00:00+00:00",
        upload_status="pending",
        blob_url=blob["url"],
    )
    db.mark_uploaded(upload_id, None, "2025-01-01T00:00:00+00:00", status="done")
    db.set_upload_archive(upload_id, rel, sha, size)


def test_mask_pathname_hides_netid():
    assert mask_pathname(f"incoming/{NETID}__any__part.gcode.3mf") == (
        "incoming/***__any__part.gcode.3mf"
    )


def test_classify_ready_to_delete(tmp_db, inbox):
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf", size=4)
    _done_row(blob, inbox, f"{NETID}/part.gcode.3mf", b"1234")
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    bucket, _, _ = cleanup.classify_blob(blob, inbox, min_age_days=7, now=now)
    assert bucket == cleanup.READY_TO_DELETE


def test_classify_ready_zero_byte_blob(tmp_db, inbox):
    blob = _blob(f"incoming/{NETID}__any__empty.gcode.3mf", size=0)
    rel = f"{NETID}/empty.gcode.3mf"
    _done_row(blob, inbox, rel, b"")
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    bucket, _, _ = cleanup.classify_blob(blob, inbox, min_age_days=7, now=now)
    assert bucket == cleanup.READY_TO_DELETE


def test_classify_needs_archive_without_done_row(tmp_db, inbox):
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf")
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    bucket, _, reason = cleanup.classify_blob(blob, inbox, min_age_days=7, now=now)
    assert bucket == cleanup.NEEDS_ARCHIVE
    assert "no done" in reason


def test_classify_needs_archive_when_verify_fails(tmp_db, inbox):
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf", size=3)
    rel = f"{NETID}/part.gcode.3mf"
    _done_row(blob, inbox, rel, b"abc")
    db.set_upload_archive("u1", rel, "0" * 64, 3)
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    bucket, _, reason = cleanup.classify_blob(blob, inbox, min_age_days=7, now=now)
    assert bucket == cleanup.NEEDS_ARCHIVE
    assert reason == "sha256 mismatch"


def test_classify_stuck_orphan_failed_and_old(tmp_db, inbox):
    blob = _blob(
        f"incoming/{NETID}__any__part.gcode.3mf",
        uploaded_at="2024-01-01T00:00:00.000Z",
    )
    key = blob_identity(blob)
    db.create_upload(
        "u-fail",
        key,
        NETID,
        "f",
        "f",
        "any",
        "2024-01-01T00:00:00+00:00",
        upload_status="pending",
        blob_url=blob["url"],
    )
    db.mark_uploaded(
        "u-fail",
        None,
        "2024-01-01T00:00:00+00:00",
        status="failed",
        error_message="boom",
    )
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    bucket, _, _ = cleanup.classify_blob(blob, inbox, min_age_days=7, now=now)
    assert bucket == cleanup.STUCK_ORPHAN


def test_classify_stuck_orphan_unverifiable_and_old(tmp_db, inbox):
    blob = _blob(
        f"incoming/{NETID}__any__part.gcode.3mf",
        uploaded_at="2024-01-01T00:00:00.000Z",
    )
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    bucket, _, _ = cleanup.classify_blob(blob, inbox, min_age_days=7, now=now)
    assert bucket == cleanup.STUCK_ORPHAN


def test_apply_ready_deletes_only_verified(tmp_db, inbox):
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf", size=4)
    _done_row(blob, inbox, f"{NETID}/part.gcode.3mf", b"1234")
    client = MagicMock(spec=BlobClient)
    client.delete_blob.return_value = True
    entries = [
        cleanup.BlobEntry(blob=blob, bucket=cleanup.READY_TO_DELETE, age_days=1, size_bytes=4)
    ]
    errors = cleanup.apply_ready_deletes(client, inbox, entries, limit=None)
    assert errors == []
    client.delete_blob.assert_called_once_with(blob)


def test_apply_skips_delete_when_reverify_fails(tmp_db, inbox):
    """Removing verify_archived_upload would delete here — this test must fail without the guard."""
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf", size=4)
    rel = f"{NETID}/part.gcode.3mf"
    _done_row(blob, inbox, rel, b"1234")
    (inbox / rel).write_bytes(b"xxxx")
    client = MagicMock(spec=BlobClient)
    entries = [
        cleanup.BlobEntry(blob=blob, bucket=cleanup.READY_TO_DELETE, age_days=1, size_bytes=4)
    ]
    errors = cleanup.apply_ready_deletes(client, inbox, entries, limit=None)
    assert client.delete_blob.call_count == 0
    assert any("re-verify failed" in e for e in errors)


def test_apply_refuses_stuck_orphan_bucket(tmp_db, inbox):
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf")
    client = MagicMock(spec=BlobClient)
    entries = [
        cleanup.BlobEntry(blob=blob, bucket=cleanup.STUCK_ORPHAN, age_days=30, size_bytes=1)
    ]
    errors = cleanup.apply_ready_deletes(client, inbox, entries, limit=None)
    client.delete_blob.assert_not_called()
    assert any("refusing delete" in e for e in errors)


def test_apply_never_deletes_needs_archive_under_plain_apply(tmp_db, config, inbox):
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    blob = _blob(
        f"incoming/{NETID}__any__part.gcode.3mf",
        size=2,
        uploaded_at="2025-01-01T12:00:00.000Z",
    )
    client = MagicMock(spec=BlobClient)
    client.list_incoming.return_value = _listed(blob)
    rc = cleanup.run_cleanup(
        config_path=config,
        db_path=db.DB_PATH,
        apply=True,
        archive_missing=False,
        min_age_days=7,
        limit=None,
        client=client,
        now=now,
    )
    assert rc == 0
    client.delete_blob.assert_not_called()


def test_main_defaults_apply_false(monkeypatch, tmp_db, config):
    captured: list[dict] = []

    def _capture(**kwargs):
        captured.append(kwargs)
        return 0

    monkeypatch.setattr(cleanup, "run_cleanup", _capture)
    monkeypatch.setattr(cleanup, "_configure_logging", lambda: None)
    assert cleanup.main([]) == 0
    assert captured[0]["apply"] is False
    assert captured[0]["archive_missing"] is False


def test_main_parse_apply_true(monkeypatch, config, tmp_db):
    captured: list[dict] = []

    monkeypatch.setattr(cleanup, "run_cleanup", lambda **kw: captured.append(kw) or 0)
    monkeypatch.setattr(cleanup, "_configure_logging", lambda: None)
    cleanup.main(["--apply", "--config", str(config)])
    assert captured[-1]["apply"] is True


def test_run_cleanup_dry_run_prints_buckets(tmp_db, config, inbox, capsys):
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    blob = _blob(
        f"incoming/{NETID}__any__a.gcode.3mf",
        size=10,
        uploaded_at="2025-01-01T00:00:00.000Z",
    )
    _done_row(blob, inbox, f"{NETID}/a.gcode.3mf", b"a" * 10)
    blob2 = _blob(
        f"incoming/{NETID}__any__b.gcode.3mf",
        size=20,
        uploaded_at="2025-01-01T12:00:00.000Z",
    )
    client = MagicMock(spec=BlobClient)
    client.list_incoming.return_value = _listed(blob, blob2)
    rc = cleanup.run_cleanup(
        config_path=config,
        db_path=db.DB_PATH,
        apply=False,
        archive_missing=False,
        min_age_days=7,
        limit=None,
        client=client,
        now=now,
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "READY_TO_DELETE: 1" in out
    assert "NEEDS_ARCHIVE: 1" in out
    assert NETID not in out
    assert "***" in out


def test_run_cleanup_apply_delete_failure_exits_nonzero(tmp_db, config, inbox):
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf", size=3)
    _done_row(blob, inbox, f"{NETID}/part.gcode.3mf", b"123")
    client = MagicMock(spec=BlobClient)
    client.list_incoming.return_value = _listed(blob)
    client.delete_blob.return_value = False
    rc = cleanup.run_cleanup(
        config_path=config,
        db_path=db.DB_PATH,
        apply=True,
        archive_missing=False,
        min_age_days=7,
        limit=None,
        client=client,
    )
    assert rc == 1


def test_archive_missing_reports_blocked_done_row(tmp_db, config, inbox, capsys):
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    blob = _blob(
        f"incoming/{NETID}__any__part.gcode.3mf",
        size=3,
        uploaded_at="2025-01-01T12:00:00.000Z",
    )
    rel = f"{NETID}/part.gcode.3mf"
    _done_row(blob, inbox, rel, b"abc")
    (inbox / rel).unlink()
    client = MagicMock(spec=BlobClient)
    client.list_incoming.return_value = _listed(blob)
    rc = cleanup.run_cleanup(
        config_path=config,
        db_path=db.DB_PATH,
        apply=False,
        archive_missing=True,
        min_age_days=7,
        limit=None,
        client=client,
        now=now,
    )
    err = capsys.readouterr().err
    assert rc == 1
    assert "needs review" in err
    client.delete_blob.assert_not_called()


def test_optional_blob_size_zero_is_not_treated_as_missing():
    """Z1: size=0 must be a real size for verify, not skipped as missing."""
    assert cleanup._optional_blob_size({"size": 0}) == 0
    assert cleanup._optional_blob_size({}) is None


def test_verified_blob_delete_hook_skips_without_done_row(tmp_db, inbox):
    """M4: without a done row the hook must not call HTTP delete."""
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf", size=4)
    client = MagicMock(spec=BlobClient)
    hook = cleanup.make_verified_blob_delete(client, inbox)
    hook("upload-id", blob)
    client.delete_blob.assert_not_called()


def test_incomplete_list_dry_run_exits_nonzero(tmp_db, config, capsys):
    blob = _blob(f"incoming/{NETID}__any__x.gcode.3mf")
    client = MagicMock(spec=BlobClient)
    client.list_incoming.return_value = BlobListResult([blob], False)
    rc = cleanup.run_cleanup(
        config_path=config,
        db_path=db.DB_PATH,
        apply=False,
        archive_missing=False,
        min_age_days=7,
        limit=None,
        client=client,
    )
    err = capsys.readouterr().err
    assert rc == 1
    assert "INCOMPLETE LIST" in err


def test_incomplete_list_blocks_apply_delete(tmp_db, config, inbox):
    blob = _blob(f"incoming/{NETID}__any__part.gcode.3mf", size=4)
    _done_row(blob, inbox, f"{NETID}/part.gcode.3mf", b"1234")
    client = MagicMock(spec=BlobClient)
    client.list_incoming.return_value = BlobListResult([blob], False)
    rc = cleanup.run_cleanup(
        config_path=config,
        db_path=db.DB_PATH,
        apply=True,
        archive_missing=False,
        min_age_days=7,
        limit=None,
        client=client,
    )
    assert rc == 1
    client.delete_blob.assert_not_called()


def test_archive_missing_full_download_deletes_once(
    monkeypatch, tmp_db, config, inbox, tmp_path,
):
    """G1/G2/G3: full payload -> exactly one verified delete (real FileWatcher)."""
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    payload = good_3mf_bytes(tmp_path)
    blob = _blob(
        f"incoming/{NETID}__any__part.gcode.3mf",
        size=len(payload),
        uploaded_at="2025-01-01T12:00:00.000Z",
    )
    delete_calls: list[dict] = []

    def fake_download(self, blob_arg, dest):
        dest.write_bytes(payload)

    monkeypatch.setattr(FileWatcher, "_download_blob", fake_download)

    client = MagicMock(spec=BlobClient)
    client.list_incoming.return_value = BlobListResult([blob], True)
    client.delete_blob.side_effect = lambda b: delete_calls.append(b) or True

    rc = cleanup.run_cleanup(
        config_path=config,
        db_path=db.DB_PATH,
        apply=False,
        archive_missing=True,
        min_age_days=7,
        limit=None,
        client=client,
        now=now,
    )
    assert rc == 0
    assert len(delete_calls) == 1


def test_archive_missing_truncated_download_zero_deletes(
    monkeypatch, tmp_db, config, inbox, tmp_path, capsys,
):
    """Truncated file vs list size -> needs-review, zero deletes (G1/G3)."""
    now = datetime(2025, 1, 2, tzinfo=timezone.utc)
    payload = good_3mf_bytes(tmp_path)
    blob = _blob(
        f"incoming/{NETID}__any__part.gcode.3mf",
        size=len(payload),
        uploaded_at="2025-01-01T12:00:00.000Z",
    )
    delete_calls: list[dict] = []

    def fake_truncated_download(self, blob_arg, dest):
        dest.write_bytes(payload[: max(1, len(payload) // 2)])

    monkeypatch.setattr(FileWatcher, "_download_blob", fake_truncated_download)

    client = MagicMock(spec=BlobClient)
    client.list_incoming.return_value = BlobListResult([blob], True)
    client.delete_blob.side_effect = lambda b: delete_calls.append(b) or True

    rc = cleanup.run_cleanup(
        config_path=config,
        db_path=db.DB_PATH,
        apply=False,
        archive_missing=True,
        min_age_days=7,
        limit=None,
        client=client,
        now=now,
    )
    err = capsys.readouterr().err
    assert rc == 1
    assert len(delete_calls) == 0
    assert "needs review" in err


def test_apply_ready_delete_passes_zero_byte_blob_size(tmp_db, inbox, monkeypatch):
    """Z1: READY apply must pass blob_byte_size=0 into verify, not None."""
    blob = _blob(f"incoming/{NETID}__any__empty.gcode.3mf", size=0)
    rel = f"{NETID}/empty.gcode.3mf"
    _done_row(blob, inbox, rel, b"")
    client = MagicMock(spec=BlobClient)
    client.delete_blob.return_value = True
    captured: list[int | None] = []
    real_verify = cleanup.verify_archived_upload

    def spy_verify(inbox_root, row, *, blob_byte_size=None):
        captured.append(blob_byte_size)
        return real_verify(inbox_root, row, blob_byte_size=blob_byte_size)

    monkeypatch.setattr(cleanup, "verify_archived_upload", spy_verify)
    cleanup.apply_ready_deletes(
        client,
        inbox,
        [cleanup.BlobEntry(blob=blob, bucket=cleanup.READY_TO_DELETE, age_days=1, size_bytes=0)],
        limit=None,
    )
    assert captured == [0]
    client.delete_blob.assert_called_once()


def test_blob_client_delete_log_masks_netid(caplog):
    from station.blob_client import BlobClient
    from station.path_mask import mask_blob_url

    netid = "zz99"
    pathname = f"incoming/{netid}__any__f.gcode.3mf"
    url = f"https://abc.public.blob.vercel-storage.com/{pathname}"

    class _Http:
        def post(self, *args, **kwargs):
            return httpx.Response(500, text="fail")

    client = BlobClient("tok", client=_Http())
    with caplog.at_level(logging.WARNING, logger="station.blob_client"):
        assert client.delete_blob({"url": url, "pathname": pathname}) is False
    assert netid not in caplog.text
    assert mask_blob_url(url) in caplog.text or "***" in caplog.text