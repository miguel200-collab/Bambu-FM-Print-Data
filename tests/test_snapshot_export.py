"""Phase 3 tests for offline snapshot export and model_labels."""

from __future__ import annotations

import ast
import json
import socket
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import database as db
from analysis import snapshot_export
from station.gcode_features import EXTRACTOR_VERSION

REPO_ROOT = Path(__file__).resolve().parent.parent
JPEG_BYTES = b"\xff\xd8\xff\xe0fake\xff\xd9"
SHA_PART = "ab" * 32
SHA_SNAP_1 = "11" * 32
SHA_SNAP_2 = "22" * 32

JOB_P3 = "00000000-0000-4000-8000-000000000003"
JOB_MIX = "00000000-0000-4000-8000-000000000004"
JOB_OPEN = "00000000-0000-4000-8000-000000000005"
JOB_DEL = "00000000-0000-4000-8000-000000000006"
JOB_OLD = "00000000-0000-4000-8000-000000000007"
JOB_NEW = "00000000-0000-4000-8000-000000000008"
JOB_P4 = "00000000-0000-4000-8000-000000000009"
JOB_M4_NULL = "00000000-0000-4000-8000-000000000010"
JOB_M4_HUMAN = "00000000-0000-4000-8000-000000000011"
JOB_MIG = "00000000-0000-4000-8000-000000000012"
JOB_OFFLINE = "00000000-0000-4000-8000-000000000013"
JOB_MED7 = "00000000-0000-4000-8000-000000000014"
JOB_FLOAT_ERR = "00000000-0000-4000-8000-000000000015"
JOB_MED8 = "00000000-0000-4000-8000-000000000016"
JOB_MED8_SHA = "00000000-0000-4000-8000-000000000017"
JOB_LOW23 = "00000000-0000-4000-8000-000000000018"
JOB_LOW24 = "00000000-0000-4000-8000-000000000019"


def _seed_snapshot_file(snap_dir: Path, job_id: str, trigger: str) -> Path:
    path = snap_dir / job_id / f"{trigger}.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(JPEG_BYTES)
    return path


def _seed_ended_job(
    job_id: str,
    *,
    serial: str = "00M00A123456789",
    subtask_name: str = "ab1234_bracket.3mf",
    start_time: str = "2026-12-20T10:00:00+00:00",
    end_time: str = "2026-12-20T11:30:00+00:00",
    final_state: str = "FINISH",
    print_error: int | None = None,
    progress: int | None = 100,
    layer_end: int | None = 120,
    total_layers: int | None = 120,
    actual_filament: str | None = "PLA",
    sliced_filament: str | None = "PETG",
    user_label: int | None = None,
) -> None:
    db.create_job(
        job_id=job_id,
        printer_serial=serial,
        printer_ip="192.168.50.10",
        start_time=start_time,
        subtask_name=subtask_name,
        filament_type="PLA",
    )
    db.update_job_end(
        job_id=job_id,
        end_time=end_time,
        final_state=final_state,
        print_error=print_error,
    )
    db.record_job_end_actuals(
        job_id,
        progress_pct_at_end=progress,
        actual_printer_serial=serial,
        actual_filament_type=actual_filament,
        layer_num_at_end=layer_end,
        total_layer_num=total_layers,
    )
    with db._connect() as conn:
        conn.execute(
            "UPDATE print_jobs SET sliced_filament_type = ? WHERE job_id = ?",
            (sliced_filament, job_id),
        )
    if user_label is not None:
        db.write_label(job_id, user_label, "2026-12-20T12:00:00+00:00", "web")


def _seed_upload_and_features(job_id: str, student: str, filename: str, sha: str) -> None:
    db.create_upload(
        f"up-{job_id}",
        f"incoming/{student}__any__{filename}",
        student,
        filename,
        filename,
        "00M00A123456789",
        "2026-12-20T09:50:00+00:00",
    )
    db.mark_uploaded(f"up-{job_id}", "00M00A123456789", "2026-12-20T09:51:00+00:00", status="done")
    db.record_gcode_archive(
        f"up-{job_id}", sha, f"_gcode#sha256/{sha}.gcode.3mf", 1024, "2026-12-20T09:51:00+00:00"
    )
    with db._connect() as conn:
        conn.execute(
            "UPDATE gcode_archives SET job_id = ?, linked_at = ? WHERE upload_id = ?",
            (job_id, "2026-12-20T10:00:00+00:00", f"up-{job_id}"),
        )
        conn.execute(
            """INSERT OR REPLACE INTO file_features
               (file_sha256, extractor_version, extracted_at, is_sliced, printer_model,
                est_time_s, layer_height, filament_type, raw_json)
               VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)""",
            (
                sha,
                EXTRACTOR_VERSION,
                "2026-12-20T09:52:00+00:00",
                "Bambu Lab X1 Carbon",
                5400.0,
                0.2,
                "PETG",
                json.dumps({"leak_check": f"{student}_{filename}"}),
            ),
        )


# ---------------------------------------------------------------------------
# P3: Privacy stripping, schema, separate file_features, printer_model
# ---------------------------------------------------------------------------


def test_p3_export_strips_netids_student_names_filenames_and_full_serials(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    full_serial = "00M00A123456789"
    _seed_ended_job(
        JOB_P3,
        serial=full_serial,
        subtask_name="ab1234_bracket.3mf",
        print_error=50348044,
        progress=67,
        layer_end=45,
        total_layers=120,
    )
    _seed_upload_and_features(JOB_P3, "ab1234", "ab1234_bracket.3mf", SHA_PART)
    _seed_snapshot_file(snap_dir, JOB_P3, "first_layer")
    _seed_snapshot_file(snap_dir, JOB_P3, "end")
    db.record_job_snapshot(
        JOB_P3, "first_layer", "2026-12-20T10:05:00+00:00",
        layer_num=2, mc_percent=5, gcode_state="RUNNING",
        path=f"{JOB_P3}/first_layer.jpg", sha256=SHA_SNAP_1, byte_count=len(JPEG_BYTES), status="ok",
    )
    db.record_job_snapshot(
        JOB_P3, "end", "2026-12-20T11:30:00+00:00",
        layer_num=45, mc_percent=67, gcode_state="FINISH",
        path=f"{JOB_P3}/end.jpg", sha256=SHA_SNAP_2, byte_count=len(JPEG_BYTES), status="ok",
    )

    summary = snapshot_export.export_snapshots(tmp_db, out_path, snapshot_dir=snap_dir)
    assert summary["jobs_exported"] == 1
    assert summary["snapshots_exported"] == 2
    assert summary["missing_files"] == 0

    raw_text = out_path.read_text(encoding="utf-8")
    for forbidden in ("ab1234", "bracket", full_serial, "192.168.50.10", "incoming/", "raw_json"):
        assert forbidden not in raw_text

    (record,) = [json.loads(line) for line in raw_text.splitlines()]
    assert record["job_id"] == JOB_P3
    assert record["file_sha256"] == SHA_PART
    assert record["final_state"] == "FINISH"
    assert record["print_error"] == 50348044
    assert record["progress_pct_at_end"] == 67
    assert record["layer_num_at_end"] == 45
    assert record["total_layer_num"] == 120
    assert record["durations"] == {"actual_duration_s": 5400.0}
    assert record["filament"] == {
        "actual_filament_type": ["PLA"],
        "sliced_filament_type": ["PETG"],
        "filament_type": ["PLA"],
    }
    assert record["printer_model"] == "X1C"
    assert set(record["snapshots"]) == {"first_layer", "end"}
    assert record["snapshots"]["first_layer"]["path"] == f"{JOB_P3}/first_layer.jpg"
    assert record["snapshots"]["first_layer"]["sha256"] == SHA_SNAP_1
    assert record["snapshots"]["end"]["path"] == f"{JOB_P3}/end.jpg"
    assert record["snapshots"]["end"]["sha256"] == SHA_SNAP_2
    assert "est_time_s" not in record
    assert record["file_features"]["est_time_s"] == 5400.0
    assert record["file_features"]["layer_height"] == 0.2
    assert record["file_features"]["printer_model"] == "X1C"


@pytest.mark.parametrize(
    "serial,expected_model",
    [
        ("00M00A123456789", "X1C"),
        ("00m999999999999", "X1C"),
        ("09300B123456789", "H2S"),
        ("20P00C123456789", "X2D"),
        ("01P00A123456789", "unknown"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_printer_model_serial_prefix_mapping(serial, expected_model):
    assert snapshot_export.printer_model_from_serial(serial) == expected_model


def test_export_skips_non_ok_snapshots_and_counts_missing_files(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    _seed_ended_job(JOB_MIX, serial="09300B123456789", subtask_name="zz9999_part.3mf")
    _seed_snapshot_file(snap_dir, JOB_MIX, "end")
    db.record_job_snapshot(
        JOB_MIX, "first_layer", "2026-12-20T10:05:00+00:00", status="failed", error="timeout"
    )
    db.record_job_snapshot(
        JOB_MIX, "mid", "2026-12-20T10:30:00+00:00", path=f"{JOB_MIX}/mid.jpg", status="ok"
    )  # file missing on disk
    db.record_job_snapshot(
        JOB_MIX, "end", "2026-12-20T11:30:00+00:00", path=f"{JOB_MIX}/end.jpg", status="ok"
    )

    # Open job must never be exported.
    db.create_job(JOB_OPEN, "20P00C123456789", "10.0.0.1", "2026-12-20T11:00:00+00:00")
    _seed_snapshot_file(snap_dir, JOB_OPEN, "first_layer")
    db.record_job_snapshot(
        JOB_OPEN, "first_layer", "2026-12-20T11:05:00+00:00",
        path=f"{JOB_OPEN}/first_layer.jpg", status="ok",
    )

    # Deleted snapshot job must be skipped.
    _seed_ended_job(JOB_DEL, serial="20P00C123456789")
    db.record_job_snapshot(JOB_DEL, "end", "2026-12-20T11:30:00+00:00", path=None, status="deleted")

    summary = snapshot_export.export_snapshots(tmp_db, out_path, snapshot_dir=snap_dir)
    assert summary["jobs_exported"] == 1
    assert summary["snapshots_exported"] == 1
    assert summary["missing_files"] == 1
    assert summary["skipped_jobs_no_snapshots"] == 1

    (rec,) = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    assert rec["job_id"] == JOB_MIX
    assert rec["printer_model"] == "H2S"
    assert list(rec["snapshots"]) == ["end"]


def test_export_since_filter(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    _seed_ended_job(
        JOB_OLD,
        start_time=(now - timedelta(days=5, hours=1)).isoformat(),
        end_time=(now - timedelta(days=5)).isoformat(),
    )
    _seed_ended_job(
        JOB_NEW,
        start_time=(now - timedelta(hours=2)).isoformat(),
        end_time=(now - timedelta(hours=1)).isoformat(),
    )
    for jid in (JOB_OLD, JOB_NEW):
        _seed_snapshot_file(snap_dir, jid, "end")
        db.record_job_snapshot(jid, "end", now.isoformat(), path=f"{jid}/end.jpg", status="ok")

    summary = snapshot_export.export_snapshots(
        tmp_db,
        out_path,
        snapshot_dir=snap_dir,
        since=(now - timedelta(days=1)).isoformat(),
    )
    assert summary["jobs_exported"] == 1
    (rec,) = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    assert rec["job_id"] == JOB_NEW


# ---------------------------------------------------------------------------
# P4 & M4: model_labels constraints and user_label immutability
# ---------------------------------------------------------------------------


def test_p4_model_labels_constraints_and_user_label_unchanged(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    _seed_ended_job(JOB_P4, user_label=None)
    _seed_snapshot_file(snap_dir, JOB_P4, "end")
    db.record_job_snapshot(JOB_P4, "end", "2026-12-20T11:30:00+00:00", path=f"{JOB_P4}/end.jpg", status="ok")

    before = db.get_job(JOB_P4)
    assert before is not None and before["user_label"] is None

    snapshot_export.export_snapshots(tmp_db, out_path, snapshot_dir=snap_dir)
    for valid_label, conf in (
        ("success", 0.0),
        ("real_failure", 0.85),
        ("cancel_no_failure", 1.0),
        ("unclear", None),
    ):
        row_id = db.write_model_label(
            JOB_P4, "vision-v1", "p1", valid_label, confidence=conf, rationale="looks clear"
        )
        assert row_id > 0

    after = db.get_job(JOB_P4)
    assert after is not None
    assert after["user_label"] is None
    assert after["label_time"] is None
    assert after["label_source"] is None
    assert len(db.list_model_labels_for_job(JOB_P4)) == 4

    with pytest.raises(ValueError):
        db.write_model_label(JOB_P4, "m", "p1", "maybe")
    for bad_conf in (-0.1, 1.01, float("nan"), True):
        with pytest.raises(ValueError):
            db.write_model_label(JOB_P4, "m", "p1", "success", confidence=bad_conf)

    with pytest.raises(sqlite3.IntegrityError):
        with db._connect() as conn:
            conn.execute(
                """INSERT INTO model_labels
                       (job_id, model, prompt_version, label, confidence, created_at)
                   VALUES (?, 'm', 'p1', 'invalid_label', 0.5, 't')""",
                (JOB_P4,),
            )
    for bad_conf in (-0.01, 1.5):
        with pytest.raises(sqlite3.IntegrityError):
            with db._connect() as conn:
                conn.execute(
                    """INSERT INTO model_labels
                           (job_id, model, prompt_version, label, confidence, created_at)
                       VALUES (?, 'm', 'p1', 'success', ?, 't')""",
                    (JOB_P4, bad_conf),
                )


def test_m4_write_model_label_never_touches_print_jobs_user_label(tmp_db):
    """Mutant guard M4: fails if write_model_label modifies user_label/label_time/label_source."""
    _seed_ended_job(JOB_M4_NULL, user_label=None)
    _seed_ended_job(JOB_M4_HUMAN, user_label=0)
    human_before = db.get_job(JOB_M4_HUMAN)
    assert human_before is not None

    db.write_model_label(JOB_M4_NULL, "vision-v1", "p1", "real_failure", confidence=0.95)
    db.write_model_label(JOB_M4_HUMAN, "vision-v1", "p1", "real_failure", confidence=0.99)

    null_after = db.get_job(JOB_M4_NULL)
    human_after = db.get_job(JOB_M4_HUMAN)
    assert null_after is not None and null_after["user_label"] is None
    assert human_after is not None
    assert human_after["user_label"] == 0
    assert human_after["label_time"] == human_before["label_time"]
    assert human_after["label_source"] == human_before["label_source"]


# ---------------------------------------------------------------------------
# Idempotent migration & zero network guarantee
# ---------------------------------------------------------------------------


def test_model_labels_migration_is_idempotent(tmp_db):
    _seed_ended_job(JOB_MIG, user_label=1)
    db.write_model_label(JOB_MIG, "vision-v1", "p1", "real_failure", confidence=0.9)
    db.init_db()
    db.init_db()
    rows = db.list_model_labels_for_job(JOB_MIG)
    assert len(rows) == 1
    assert rows[0]["label"] == "real_failure"
    job = db.get_job(JOB_MIG)
    assert job is not None and job["user_label"] == 1


def test_export_makes_zero_network_calls_and_no_network_imports(tmp_db, tmp_path, monkeypatch, capsys):
    def block_connect(*_args, **_kwargs):
        raise AssertionError("network access is forbidden in snapshot_export")

    monkeypatch.setattr(socket.socket, "connect", block_connect)

    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    _seed_ended_job(JOB_OFFLINE)
    _seed_snapshot_file(snap_dir, JOB_OFFLINE, "end")
    db.record_job_snapshot(
        JOB_OFFLINE, "end", "2026-12-20T11:30:00+00:00", path=f"{JOB_OFFLINE}/end.jpg", status="ok"
    )

    rc = snapshot_export.main(
        ["--db", str(tmp_db), "--out", str(out_path), "--snapshot-dir", str(snap_dir)]
    )
    assert rc == 0
    assert "Exported 1 job(s)" in capsys.readouterr().out

    source = (REPO_ROOT / "analysis" / "snapshot_export.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    banned = {"requests", "httpx", "urllib", "openai", "socket"}
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert banned.isdisjoint(imported), f"Forbidden network import(s): {banned & imported}"


# ---------------------------------------------------------------------------
# MED-7: Untrusted DB text never passes through into JSONL, stdout, or stderr
# ---------------------------------------------------------------------------


def test_med7_planted_tokens_never_leak_from_untrusted_db_fields(tmp_db, tmp_path, capsys):
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    out_path = tmp_path / "manifest.jsonl"
    token_a = "ab1234"
    token_b = "Jane Doe"
    poison = f"{token_a} {token_b}"

    _seed_ended_job(JOB_MED7, serial="00M00A123456789", subtask_name=poison)
    _seed_upload_and_features(JOB_MED7, token_a, f"{token_b}.3mf", SHA_PART)
    with db._connect() as conn:
        conn.execute(
            """UPDATE print_jobs
               SET print_error = ?, actual_filament_type = ?,
                   sliced_filament_type = ?, filament_type = ?
               WHERE job_id = ?""",
            (poison, poison, f"{token_a}_pla", f"{token_b}_petg", JOB_MED7),
        )
        conn.execute(
            """UPDATE file_features
               SET slicer = ?, printer_model = ?, printer_model_id = ?,
                   filament_type = ?, infill_pattern = ?, bed_type = ?,
                   support_type = ?, brim_type = ?
               WHERE file_sha256 = ?""",
            (poison, poison, poison, poison, poison, poison, poison, poison, SHA_PART),
        )
    db.record_job_snapshot(
        JOB_MED7, "first_layer", "2026-12-20T10:05:00+00:00",
        path=f"{token_a}_{token_b}/first_layer.jpg", status="ok",
    )
    db.record_job_snapshot(
        JOB_MED7, "end", "2026-12-20T11:30:00+00:00",
        path="00000000-0000-4000-8000-999999999999/end.jpg", status="ok",
    )

    rc = snapshot_export.main(
        ["--db", str(tmp_db), "--out", str(out_path), "--snapshot-dir", str(snap_dir)]
    )
    assert rc == 0
    captured = capsys.readouterr()
    raw_jsonl = out_path.read_text(encoding="utf-8")

    for surface in (raw_jsonl, captured.out, captured.err):
        assert token_a not in surface
        assert token_b not in surface
    assert "nonstandard_path=2" in captured.out

    (rec,) = [json.loads(line) for line in raw_jsonl.splitlines()]
    assert rec["print_error"] is None
    assert rec["filament"] == {
        "actual_filament_type": ["other"],
        "sliced_filament_type": ["other"],
        "filament_type": ["other"],
    }
    assert rec["snapshots"]["first_layer"]["path"] is None
    assert rec["snapshots"]["end"]["path"] is None
    ff = rec["file_features"]
    assert ff["printer_model"] == "unknown"
    assert ff["filament_type"] == ["other"]
    for col in (
        "slicer",
        "printer_model_id",
        "infill_pattern",
        "bed_type",
        "support_type",
        "brim_type",
    ):
        assert ff[col] == "other", f"Expected {col} to map to 'other', got {ff[col]!r}"


def test_med7_print_error_coercion_and_known_bambu_values(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    _seed_ended_job(JOB_FLOAT_ERR, serial="09300B123456789")
    _seed_upload_and_features(JOB_FLOAT_ERR, "xy12", "part.3mf", SHA_PART)
    with db._connect() as conn:
        conn.execute("UPDATE print_jobs SET print_error = '12.5' WHERE job_id = ?", (JOB_FLOAT_ERR,))
        conn.execute(
            """UPDATE file_features
               SET slicer = 'Bambu Studio', printer_model = 'Bambu Lab H2S',
                   printer_model_id = 'BL-P001', filament_type = 'pla',
                   infill_pattern = 'Gyroid', bed_type = 'Textured PEI Plate',
                   support_type = 'tree(auto)', brim_type = 'outer_only'
               WHERE file_sha256 = ?""",
            (SHA_PART,),
        )
    _seed_snapshot_file(snap_dir, JOB_FLOAT_ERR, "end")
    db.record_job_snapshot(
        JOB_FLOAT_ERR, "end", "2026-12-20T11:30:00+00:00",
        path=f"{JOB_FLOAT_ERR}/end.jpg", status="ok",
    )

    snapshot_export.export_snapshots(tmp_db, out_path, snapshot_dir=snap_dir)
    (rec,) = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    assert rec["print_error"] is None
    ff = rec["file_features"]
    assert ff["slicer"] == "BambuStudio"
    assert ff["printer_model"] == "H2S"
    assert ff["printer_model_id"] == "BL-P001"
    assert ff["filament_type"] == ["PLA"]
    assert ff["infill_pattern"] == "gyroid"
    assert ff["bed_type"] == "Textured PEI Plate"
    assert ff["support_type"] == "tree(auto)"
    assert ff["brim_type"] == "outer_only"


# ---------------------------------------------------------------------------
# MED-8: Numeric file_features coercion, sha256 validation, UUID job_id
# ---------------------------------------------------------------------------


def test_med8_planted_tokens_blocked_in_numeric_features_shas_and_job_id(tmp_db, tmp_path, capsys):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    token_a = "ab1234"
    token_b = "Jane Doe"
    poison = f"{token_a} {token_b}"

    # Invalid non-UUID job_id containing planted tokens must be skipped and counted.
    bad_job_id = f"job-{token_a}-{token_b}"
    _seed_ended_job(bad_job_id)
    _seed_snapshot_file(snap_dir, bad_job_id, "end")
    db.record_job_snapshot(bad_job_id, "end", "2026-12-20T11:30:00+00:00", path=f"{bad_job_id}/end.jpg", status="ok")

    # Valid UUID job with poisoned numeric file_features and poisoned snapshot sha256.
    _seed_ended_job(JOB_MED8)
    _seed_upload_and_features(JOB_MED8, "okuser", "ok.3mf", SHA_PART)
    with db._connect() as conn:
        conn.execute(
            """UPDATE file_features
               SET est_time_s = ?, layer_height = 'NaN', nozzle_temp = '1e999',
                   bbox_x_mm = ?, wall_loops = ?
               WHERE file_sha256 = ?""",
            (poison, poison, poison, SHA_PART),
        )
    _seed_snapshot_file(snap_dir, JOB_MED8, "end")
    db.record_job_snapshot(
        JOB_MED8, "end", "2026-12-20T11:30:00+00:00",
        path=f"{JOB_MED8}/end.jpg", sha256=poison, status="ok",
    )

    # Valid UUID job with poisoned gcode_archives.file_sha256.
    _seed_ended_job(JOB_MED8_SHA)
    with db._connect() as conn:
        conn.execute(
            """INSERT INTO gcode_archives
                   (archive_id, upload_id, job_id, file_sha256, archive_path, archived_at)
               VALUES ('arch-poison', 'up-poison', ?, ?, '_gcode#sha256/bad', '2026-12-20T10:00:00+00:00')""",
            (JOB_MED8_SHA, poison),
        )
    _seed_snapshot_file(snap_dir, JOB_MED8_SHA, "end")
    db.record_job_snapshot(
        JOB_MED8_SHA, "end", "2026-12-20T11:30:00+00:00",
        path=f"{JOB_MED8_SHA}/end.jpg", sha256="not-a-sha", status="ok",
    )

    rc = snapshot_export.main(
        ["--db", str(tmp_db), "--out", str(out_path), "--snapshot-dir", str(snap_dir)]
    )
    assert rc == 0
    captured = capsys.readouterr()
    raw_jsonl = out_path.read_text(encoding="utf-8")

    for surface in (raw_jsonl, captured.out, captured.err):
        assert token_a not in surface
        assert token_b not in surface
    assert "invalid_job_id=1" in captured.out

    recs = {r["job_id"]: r for r in (json.loads(line) for line in raw_jsonl.splitlines())}
    assert set(recs) == {JOB_MED8, JOB_MED8_SHA}

    r1 = recs[JOB_MED8]
    assert r1["snapshots"]["end"]["sha256"] is None
    ff = r1["file_features"]
    assert ff["est_time_s"] is None
    assert ff["layer_height"] is None
    assert ff["nozzle_temp"] is None
    assert ff["bbox_x_mm"] is None
    assert ff["wall_loops"] is None

    r2 = recs[JOB_MED8_SHA]
    assert r2["file_sha256"] is None
    assert r2["snapshots"]["end"]["sha256"] is None


# ---------------------------------------------------------------------------
# LOW-23: Realistic Bambu Studio values normalize cleanly (no false "other")
# ---------------------------------------------------------------------------


def test_low23_realistic_bambu_studio_values_never_collapse_to_other(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    _seed_ended_job(
        JOB_LOW23,
        serial="20P00C123456789",
        actual_filament="Bambu PLA Basic, Generic PETG HF",
        sliced_filament="Bambu PLA+, Bambu PLA-CF, Support for PLA",
    )
    _seed_upload_and_features(JOB_LOW23, "ok12", "part.3mf", SHA_PART)
    with db._connect() as conn:
        conn.execute(
            """UPDATE file_features
               SET slicer = 'BambuStudio 02.03.00.70', printer_model = 'Bambu Lab X2D',
                   printer_model_id = 'O1E',
                   filament_type = 'Bambu PLA Matte, Generic TPU 95A, Bambu PA-CF',
                   infill_pattern = 'zig-zag', bed_type = 'Textured Cool Plate',
                   support_type = 'hybrid(auto)', brim_type = 'outer_only'
               WHERE file_sha256 = ?""",
            (SHA_PART,),
        )
    _seed_snapshot_file(snap_dir, JOB_LOW23, "end")
    db.record_job_snapshot(
        JOB_LOW23, "end", "2026-12-20T11:30:00+00:00", path=f"{JOB_LOW23}/end.jpg", status="ok"
    )

    snapshot_export.export_snapshots(tmp_db, out_path, snapshot_dir=snap_dir)
    (rec,) = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    assert rec["printer_model"] == "X2D"
    assert rec["filament"]["actual_filament_type"] == ["PLA", "PETG"]
    assert rec["filament"]["sliced_filament_type"] == ["PLA", "PLA-CF", "Support"]
    ff = rec["file_features"]
    assert ff["slicer"] == "BambuStudio"
    assert ff["slicer_version"] == "02.03.00.70"
    assert ff["printer_model"] == "X2D"
    assert ff["printer_model_id"] == "O1E"
    assert ff["filament_type"] == ["PLA", "TPU", "PA-CF"]
    assert ff["infill_pattern"] == "zig-zag"
    assert ff["bed_type"] == "Textured Cool Plate"
    assert ff["support_type"] == "hybrid(auto)"
    assert "other" not in json.dumps(rec)

    # Also verify OrcaSlicer/PrusaSlicer prefix matching, non-numeric version dropped, Default Plate.
    assert snapshot_export._parse_slicer("OrcaSlicer 2.1.1") == ("OrcaSlicer", "2.1.1")
    assert snapshot_export._parse_slicer("PrusaSlicer 2.8.0") == ("PrusaSlicer", "2.8.0")
    assert snapshot_export._parse_slicer("BambuStudio dev-ab1234") == ("BambuStudio", None)
    assert snapshot_export._map_allowlist("Default Plate", snapshot_export._BED_TYPE_ALLOWLIST) == "Default Plate"
    for model_id in ("BL-P001", "C12", "N2S", "O1S", "N6", "O1C2", "O1D", "O1E"):
        assert snapshot_export._map_allowlist(model_id, snapshot_export._PRINTER_MODEL_ID_ALLOWLIST) == model_id


# ---------------------------------------------------------------------------
# LOW-24: final_state allow-list mutant guard
# ---------------------------------------------------------------------------


def test_low24_final_state_allowlist_blocks_planted_token(tmp_db, tmp_path, capsys):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    token = "ab1234 Jane Doe"
    _seed_ended_job(JOB_LOW24, final_state=token)
    _seed_snapshot_file(snap_dir, JOB_LOW24, "end")
    db.record_job_snapshot(
        JOB_LOW24, "end", "2026-12-20T11:30:00+00:00", path=f"{JOB_LOW24}/end.jpg", status="ok"
    )

    rc = snapshot_export.main(
        ["--db", str(tmp_db), "--out", str(out_path), "--snapshot-dir", str(snap_dir)]
    )
    assert rc == 0
    captured = capsys.readouterr()
    raw_jsonl = out_path.read_text(encoding="utf-8")
    for surface in (raw_jsonl, captured.out, captured.err):
        assert "ab1234" not in surface
        assert "Jane Doe" not in surface
    (rec,) = [json.loads(line) for line in raw_jsonl.splitlines()]
    assert rec["final_state"] == "other"


# ---------------------------------------------------------------------------
# LOW-19 & LOW-25: Read-only DB connection, missing --db, corrupt non-SQLite --db
# ---------------------------------------------------------------------------


def test_low19_export_connection_is_read_only_and_missing_db_not_created(tmp_db, tmp_path):
    conn = snapshot_export.connect_readonly(tmp_db)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE should_fail (id INTEGER)")
    finally:
        conn.close()

    missing_db = tmp_path / "does_not_exist.db"
    out_path = tmp_path / "manifest.jsonl"
    rc = snapshot_export.main(["--db", str(missing_db), "--out", str(out_path)])
    assert rc != 0
    assert not missing_db.exists()


def test_low25_corrupt_non_sqlite_db_exits_1_cleanly(tmp_path, capsys):
    corrupt_db = tmp_path / "corrupt.db"
    corrupt_db.write_bytes(b"this is definitely not a sqlite database")
    out_path = tmp_path / "manifest.jsonl"
    rc = snapshot_export.main(["--db", str(corrupt_db), "--out", str(out_path)])
    captured = capsys.readouterr()
    assert rc == 1
    assert "Traceback" not in captured.err
    assert len([line for line in captured.err.splitlines() if line.strip()]) == 1


# ---------------------------------------------------------------------------
# LOW-21: confidence CHECK rejects NaN/Inf and rebuild migration preserves rows
# ---------------------------------------------------------------------------


def test_low21_model_labels_confidence_check_and_rebuild_migration(tmp_path, monkeypatch):
    legacy_db = tmp_path / "legacy_ml.db"
    conn = sqlite3.connect(legacy_db)
    conn.execute(
        """CREATE TABLE model_labels (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id         TEXT NOT NULL,
            model          TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            label          TEXT NOT NULL CHECK (label IN ('success', 'real_failure', 'cancel_no_failure', 'unclear')),
            confidence     REAL CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
            rationale      TEXT,
            created_at     TEXT NOT NULL
        )"""
    )
    conn.execute(
        """INSERT INTO model_labels (job_id, model, prompt_version, label, confidence, rationale, created_at)
           VALUES ('job-keep', 'v1', 'p1', 'success', 0.8, 'ok', '2026-12-20T00:00:00+00:00')"""
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(db, "DB_PATH", legacy_db)
    db.init_db()
    db.init_db()

    rows = db.list_model_labels_for_job("job-keep")
    assert len(rows) == 1
    assert rows[0]["confidence"] == 0.8

    with db._connect() as c:
        ddl = c.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='model_labels'"
        ).fetchone()[0]
        assert "confidence = confidence" in ddl

    for bad_sql in ("'NaN'", "9e999", "-9e999"):
        with pytest.raises(sqlite3.IntegrityError):
            with db._connect() as c:
                c.execute(
                    f"""INSERT INTO model_labels
                            (job_id, model, prompt_version, label, confidence, created_at)
                        VALUES ('job-keep', 'v1', 'p1', 'success', {bad_sql}, 't')"""
                )


# ---------------------------------------------------------------------------
# MED-9: Deny-by-default schema completeness, plant-everywhere, captured_at, bytes
# ---------------------------------------------------------------------------


def test_med9_schema_completeness_and_deny_by_default(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    jid = "00000000-0000-4000-8000-000000000090"
    _seed_ended_job(jid, serial="00M00A123456789")
    _seed_upload_and_features(jid, "ab1234", "part.3mf", SHA_PART)
    with db._connect() as conn:
        conn.execute(
            "UPDATE file_features SET slicer = 'BambuStudio 02.03.00.70' WHERE file_sha256 = ?",
            (SHA_PART,),
        )
    _seed_snapshot_file(snap_dir, jid, "end")
    db.record_job_snapshot(
        jid, "end", "2026-12-20T11:30:00+00:00",
        path=f"{jid}/end.jpg", sha256=SHA_SNAP_1, byte_count=len(JPEG_BYTES), status="ok",
    )

    snapshot_export.export_snapshots(tmp_db, out_path, snapshot_dir=snap_dir)
    (rec,) = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]

    schema = snapshot_export.OUTPUT_SCHEMA
    for section, mapping in schema.items():
        for key, fn in mapping.items():
            assert callable(fn), f"OUTPUT_SCHEMA[{section}][{key}] is not callable"

    assert set(rec.keys()) <= set(schema["top_level"])
    assert set(rec["durations"].keys()) <= set(schema["durations"])
    assert set(rec["filament"].keys()) <= set(schema["filament"])
    assert set(rec["snapshots"].keys()) <= snapshot_export.VALID_SNAPSHOT_TRIGGERS
    for entry in rec["snapshots"].values():
        assert set(entry.keys()) <= set(schema["snapshot_entry"])
    assert "file_features" in rec
    assert "slicer_version" in rec["file_features"]
    assert set(rec["file_features"].keys()) <= set(schema["file_features"])

    # Unregistered keys must be dropped by _apply_schema (deny by default).
    filtered = snapshot_export._apply_schema(
        snapshot_export.TOP_LEVEL_SCHEMA,
        {"job_id": jid, "unregistered_secret": "ab1234 Jane Doe"},
    )
    assert "unregistered_secret" not in filtered


def test_med9_plant_everywhere_all_selected_columns(tmp_db, tmp_path, capsys):
    """Introspect every table the exporter reads and plant poison in every text-capable column."""
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    out_path = tmp_path / "manifest.jsonl"
    token_a = "ab1234"
    token_b = "Jane Doe"
    poison = f"{token_a} {token_b}"
    valid_jid = "00000000-0000-4000-8000-000000000091"

    with db._connect() as conn:
        def cols_of(table: str) -> list[str]:
            return [str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})")]

        # print_jobs: keep valid job_id (UUID) and plant poison in every other column.
        pj_cols = cols_of("print_jobs")
        pj_vals = [valid_jid if c == "job_id" else poison for c in pj_cols]
        conn.execute(
            f"INSERT INTO print_jobs ({', '.join(pj_cols)}) VALUES ({', '.join('?' for _ in pj_cols)})",
            pj_vals,
        )

        # gcode_archives: keep valid job_id + valid SHA so file_features actually joins & exports.
        ga_cols = cols_of("gcode_archives")
        ga_vals = [
            valid_jid if c == "job_id" else SHA_PART if c == "file_sha256" else poison
            for c in ga_cols
        ]
        conn.execute(
            f"INSERT INTO gcode_archives ({', '.join(ga_cols)}) VALUES ({', '.join('?' for _ in ga_cols)})",
            ga_vals,
        )

        # file_features: keep valid file_sha256 and plant poison in every other column.
        ff_cols = cols_of("file_features")
        ff_vals = [SHA_PART if c == "file_sha256" else poison for c in ff_cols]
        conn.execute(
            f"INSERT INTO file_features ({', '.join(ff_cols)}) VALUES ({', '.join('?' for _ in ff_cols)})",
            ff_vals,
        )

        # job_snapshots: valid row (trigger='end', status='ok') with poison in every other column.
        # Drop CHECK constraints only by using a copy table? No: insert via normal valid trigger/status.
        conn.execute(
            """INSERT INTO job_snapshots
                   (job_id, trigger, captured_at, layer_num, mc_percent, gcode_state,
                    path, sha256, bytes, status, error)
               VALUES (?, 'end', ?, ?, ?, ?, ?, ?, ?, 'ok', ?)""",
            (valid_jid, poison, poison, poison, poison, poison, poison, poison, poison),
        )

    rc = snapshot_export.main(
        ["--db", str(tmp_db), "--out", str(out_path), "--snapshot-dir", str(snap_dir)]
    )
    assert rc == 0
    captured = capsys.readouterr()
    raw_jsonl = out_path.read_text(encoding="utf-8")

    for surface in (raw_jsonl, captured.out, captured.err):
        assert token_a not in surface
        assert token_b not in surface

    (rec,) = [json.loads(line) for line in raw_jsonl.splitlines()]
    assert rec["job_id"] == valid_jid
    assert "file_features" in rec
    assert rec["snapshots"]["end"]["captured_at"] is None
    assert rec["snapshots"]["end"]["bytes"] is None
    assert rec["snapshots"]["end"]["sha256"] is None
    assert rec["snapshots"]["end"]["path"] is None


def test_med9_captured_at_iso_roundtrip_and_bytes_coercion(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    jid_ok = "00000000-0000-4000-8000-000000000092"
    jid_bad = "00000000-0000-4000-8000-000000000093"

    _seed_ended_job(jid_ok)
    _seed_ended_job(jid_bad)
    _seed_snapshot_file(snap_dir, jid_ok, "first_layer")
    _seed_snapshot_file(snap_dir, jid_ok, "end")
    _seed_snapshot_file(snap_dir, jid_bad, "end")

    db.record_job_snapshot(
        jid_ok, "first_layer", "2026-12-20T11:30:00+00:00",
        path=f"{jid_ok}/first_layer.jpg", sha256=SHA_SNAP_1, byte_count=4321, status="ok",
    )
    db.record_job_snapshot(
        jid_ok, "end", "2026-12-20T06:30:00-05:00",
        path=f"{jid_ok}/end.jpg", sha256=SHA_SNAP_2, byte_count=9876, status="ok",
    )
    with db._connect() as conn:
        conn.execute(
            """INSERT INTO job_snapshots
                   (job_id, trigger, captured_at, path, sha256, bytes, status)
               VALUES (?, 'end', 'ab1234 Jane Doe', ?, ?, 'ab1234 not-bytes', 'ok')""",
            (jid_bad, f"{jid_bad}/end.jpg", SHA_SNAP_1),
        )

    snapshot_export.export_snapshots(tmp_db, out_path, snapshot_dir=snap_dir)
    recs = {r["job_id"]: r for r in (json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines())}
    assert recs[jid_ok]["snapshots"]["first_layer"]["captured_at"] == "2026-12-20T11:30:00+00:00"
    assert recs[jid_ok]["snapshots"]["first_layer"]["bytes"] == 4321
    assert recs[jid_ok]["snapshots"]["end"]["captured_at"] == "2026-12-20T11:30:00+00:00"
    assert recs[jid_ok]["snapshots"]["end"]["bytes"] == 9876
    assert recs[jid_bad]["snapshots"]["end"]["captured_at"] is None
    assert recs[jid_bad]["snapshots"]["end"]["bytes"] is None


# ---------------------------------------------------------------------------
# LOW-26, LOW-23 leftover (@ preset suffix), LOW-28 (measured features)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "model_id,expected",
    [
        ("BL-P001", "BL-P001"),
        ("BL-P002", "BL-P002"),
        ("C11", "C11"),
        ("C12", "C12"),
        ("C13", "C13"),
        ("N1", "N1"),
        ("N2S", "N2S"),
        ("N6", "N6"),
        ("N7", "N7"),
        ("N9", "N9"),
        ("N10", "N10"),
        ("N11", "N11"),
        ("O1S", "O1S"),
        ("O1C2", "O1C2"),
        ("O1D", "O1D"),
        ("O1E", "O1E"),
        ("O1C", "other"),
        ("ab1234", "other"),
    ],
)
def test_low26_printer_model_id_verified_profiles_only(model_id, expected):
    assert (
        snapshot_export._map_allowlist(model_id, snapshot_export._PRINTER_MODEL_ID_ALLOWLIST)
        == expected
    )


def test_low23_filament_preset_suffix_stripped():
    assert snapshot_export._normalize_filament_list("Bambu PLA Basic @BBL X1C") == ["PLA"]
    assert snapshot_export._normalize_filament_list(
        "Bambu PLA-CF @BBL H2S, Generic PETG HF @ab1234 Jane Doe"
    ) == ["PLA-CF", "PETG"]


def test_low28_measured_features_exported_with_types(tmp_db, tmp_path):
    snap_dir = tmp_path / "snapshots"
    out_path = tmp_path / "manifest.jsonl"
    jid = "00000000-0000-4000-8000-000000000094"
    _seed_ended_job(jid)
    _seed_upload_and_features(jid, "ok12", "part.3mf", SHA_PART)
    with db._connect() as conn:
        conn.execute(
            """UPDATE file_features
               SET plate_count = 2,
                   retraction_count = 142,
                   extrusion_mm = 1234.5,
                   travel_mm = 5678.25,
                   travel_extrusion_ratio = 4.6,
                   bridge_feature_count = 7,
                   overhang_feature_count = 19,
                   support_feature_count = 3
               WHERE file_sha256 = ?""",
            (SHA_PART,),
        )
    _seed_snapshot_file(snap_dir, jid, "end")
    db.record_job_snapshot(jid, "end", "2026-12-20T11:30:00+00:00", path=f"{jid}/end.jpg", status="ok")

    snapshot_export.export_snapshots(tmp_db, out_path, snapshot_dir=snap_dir)
    (rec,) = [json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()]
    ff = rec["file_features"]
    assert ff["plate_count"] == 2 and type(ff["plate_count"]) is int
    assert ff["retraction_count"] == 142 and type(ff["retraction_count"]) is int
    assert ff["extrusion_mm"] == 1234.5 and type(ff["extrusion_mm"]) is float
    assert ff["travel_mm"] == 5678.25 and type(ff["travel_mm"]) is float
    assert ff["travel_extrusion_ratio"] == 4.6 and type(ff["travel_extrusion_ratio"]) is float
    assert ff["bridge_feature_count"] == 7 and type(ff["bridge_feature_count"]) is int
    assert ff["overhang_feature_count"] == 19 and type(ff["overhang_feature_count"]) is int
    assert ff["support_feature_count"] == 3 and type(ff["support_feature_count"]) is int
