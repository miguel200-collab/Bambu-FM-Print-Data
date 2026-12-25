"""Station self-check: PASS/WARN/FAIL paths, redaction, and write-test rollback."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import database as db
from station import self_check
from station.gcode_archive import RESEARCH_DIRNAME
from tests.conftest import make_job

NOW = datetime(2026, 1, 3, 18, 0, 0, tzinfo=timezone.utc)
SERIAL = "SERIAL_AB12"
FAKE_FULL_SERIAL = "01P00A3B3005678"
FAKE_SECRET = "webhook-secret-FAKE-9f3a"
FAKE_BLOB = "vercel_blob_rw_FAKE_TOKEN_123"
FAKE_ACCESS = "ACCESS99"
FAKE_NETID = "ab123"
FAKE_EMAIL = "ab123@example.edu"
FAKE_IP = "10.0.0.9"
FAKE_LOG_IP = "192.168.55.10"
FAKE_NAME = "Alex Student"
FAKE_URL_TOKEN = "FAKEURLTOKEN99"


def iso(dt: datetime) -> str:
    return dt.isoformat()


def log_stamp(dt: datetime) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def seeded_secret_log(path: Path) -> None:
    path.write_text(
        (
            f"{log_stamp(NOW)} ERROR    main: {FAKE_SECRET} {FAKE_BLOB} "
            f"access_code={FAKE_ACCESS} \"serial\": \"{FAKE_FULL_SERIAL}\" "
            f"https://example.test/blob?t={FAKE_URL_TOKEN} {FAKE_EMAIL} {FAKE_LOG_IP}\n"
        ),
        encoding="utf-8",
    )


def assert_no_fake_secrets(text: str) -> None:
    for leaked in (
        FAKE_SECRET,
        FAKE_BLOB,
        FAKE_ACCESS,
        FAKE_FULL_SERIAL,
        FAKE_URL_TOKEN,
        FAKE_EMAIL,
        FAKE_LOG_IP,
        "example.edu",
    ):
        assert leaked not in text


def write_config(path: Path, inbox: Path, poll: int = 300) -> None:
    path.write_text(
        json.dumps(
            {
                "printers": [
                    {
                        "name": "The Allee",
                        "ip": FAKE_IP,
                        "serial": SERIAL,
                        "access_code": FAKE_ACCESS,
                    }
                ],
                "web": {
                    "blob_token": FAKE_BLOB,
                    "webhook_secret": FAKE_SECRET,
                    "poll_interval_s": poll,
                    "inbox_dir": str(inbox),
                    "api_port": 8080,
                },
            }
        ),
        encoding="utf-8",
    )


def archive_bytes() -> bytes:
    return b"synthetic-gcode-archive"


def seed_happy(tmp_db, tmp_path: Path) -> dict[str, Path]:
    inbox = tmp_path / "inbox"
    payload = archive_bytes()
    sha = hashlib.sha256(payload).hexdigest()
    archive_dir = inbox / RESEARCH_DIRNAME
    archive_dir.mkdir(parents=True)
    archive_path = archive_dir / f"{sha}.gcode.3mf"
    archive_path.write_bytes(payload)

    make_job(
        "job-latest",
        f"{FAKE_NETID}_benchy",
        serial=SERIAL,
        start=iso(NOW - timedelta(hours=2)),
        end=iso(NOW - timedelta(hours=1)),
        state="FINISH",
    )
    db.record_job_end_actuals(
        "job-latest",
        progress_pct_at_end=100,
        actual_printer_serial=SERIAL,
        actual_filament_type="PLA",
    )
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute(
            """UPDATE print_jobs
               SET sliced_filament_type = ?, declared_printer_serial = ?,
                   cancel_reason = ?, audit_selected = 0
               WHERE job_id = ?""",
            ("PLA", SERIAL, "warping", "job-latest"),
        )
        conn.commit()
    finally:
        conn.close()
    db.record_gcode_archive(
        "u-latest",
        sha,
        f"{RESEARCH_DIRNAME}/{sha}.gcode.3mf",
        len(payload),
        iso(NOW - timedelta(hours=2)),
        inbox_path=f"{FAKE_NETID}/{FAKE_NETID}_benchy.gcode.3mf",
    )
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute(
            "UPDATE gcode_archives SET job_id = ? WHERE upload_id = ?",
            ("job-latest", "u-latest"),
        )
        conn.commit()
    finally:
        conn.close()
    db.create_upload(
        "u-latest",
        f"incoming/{FAKE_NETID}__any__benchy.gcode.3mf",
        FAKE_NETID,
        "benchy.gcode.3mf",
        f"{FAKE_NETID}_benchy.gcode.3mf",
        "any",
        iso(NOW - timedelta(hours=3)),
    )
    db.record_station_start(NOW - timedelta(minutes=4))
    db.record_station_heartbeat(NOW - timedelta(minutes=1))
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(seconds=20)),
        last_connect_at=iso(NOW - timedelta(minutes=10)),
        connected=True,
        last_gcode_state="IDLE",
        last_mc_percent=0,
    )
    log_path = tmp_path / "makerlab.log"
    log_path.write_text(
        f"{log_stamp(NOW)} INFO     main: Heartbeat: 1/1 printer(s) connected.\n",
        encoding="utf-8",
    )
    config_path = tmp_path / "config.json"
    write_config(config_path, inbox)
    return {
        "inbox": inbox,
        "log": log_path,
        "config": config_path,
        "archive": archive_path,
        "sha": Path(sha),
    }


def run(tmp_db, paths, **kwargs):
    return self_check.run_checks(
        db_path=tmp_db,
        log_path=paths["log"],
        config_path=paths["config"],
        inbox_dir=paths["inbox"],
        now=NOW,
        **kwargs,
    )


def report_text(lines: list[str]) -> str:
    return "\n".join(lines)


def test_happy_path_all_pass(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert code == 0
    assert "PASS config" in text
    assert "INFO poll_interval_s: 300" in text
    assert "PASS latest archive" in text
    assert "PASS job-end actuals" in text
    assert "PASS cancel reason" in text
    assert "PASS service polling" in text
    assert "PASS recent log errors" in text
    assert "PASS audit and unresolved" in text
    assert lines[-1] == "secrets check: PASS"
    sha = hashlib.sha256(archive_bytes()).hexdigest()
    assert sha[:12] in text
    assert sha not in text
    assert SERIAL not in text
    assert SERIAL[-4:] in text


def test_missing_db_and_log_report_fail_without_crash(tmp_path):
    missing_db = tmp_path / "missing.db"
    missing_log = tmp_path / "missing.log"
    config = tmp_path / "config.json"
    write_config(config, tmp_path / "inbox")
    lines, code = self_check.run_checks(
        db_path=missing_db,
        log_path=missing_log,
        config_path=config,
        inbox_dir=tmp_path / "inbox",
        now=NOW,
    )
    text = report_text(lines)
    assert code == 1
    assert str(missing_db) in text
    assert str(missing_log) in text
    assert "FAIL" in text
    assert lines[-1] == "secrets check: PASS"


def test_archive_warn_when_no_jobs(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute("DELETE FROM print_jobs")
        conn.execute("DELETE FROM gcode_archives")
        conn.commit()
    finally:
        conn.close()
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert code == 1
    assert "WARN latest archive" in text


def test_archive_fail_when_file_missing(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    paths["archive"].unlink()
    lines, code = run(tmp_db, paths)
    assert code == 1
    assert any(line.startswith("FAIL latest archive") for line in lines)


def test_archive_fail_when_hash_mismatches(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    paths["archive"].write_bytes(b"tampered")
    lines, code = run(tmp_db, paths)
    assert code == 1
    assert any(line.startswith("FAIL latest archive") and "sha mismatch" in line for line in lines)


def test_actuals_fail_when_fields_missing(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    db.record_job_end_actuals(
        "job-latest",
        progress_pct_at_end=None,
        actual_printer_serial=None,
        actual_filament_type=None,
    )
    lines, code = run(tmp_db, paths)
    assert code == 1
    assert any(line.startswith("FAIL job-end actuals") for line in lines)


def test_actuals_warn_when_declared_or_sliced_differ(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute(
            "UPDATE print_jobs SET sliced_filament_type = ?, declared_printer_serial = ? WHERE job_id = ?",
            ("PETG", "OTHER9999", "job-latest"),
        )
        conn.commit()
    finally:
        conn.close()
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert code == 1
    assert "WARN job-end actuals" in text
    assert "differs from sliced" in text
    assert "OTHER9999" not in text


def test_cancel_reason_warn_when_none_stored(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute("UPDATE print_jobs SET cancel_reason = NULL")
        conn.commit()
    finally:
        conn.close()
    lines, code = run(tmp_db, paths)
    assert code == 1
    assert any(line.startswith("WARN cancel reason") for line in lines)


def test_write_test_rolls_back_and_leaves_no_trace(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    before = sqlite3.connect(tmp_db)
    try:
        count_before = before.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0]
        reasons_before = before.execute(
            "SELECT job_id, cancel_reason FROM print_jobs ORDER BY job_id"
        ).fetchall()
    finally:
        before.close()
    lines, code = run(tmp_db, paths, write_test=True)
    assert "PASS cancel reason" in report_text(lines)
    after = sqlite3.connect(tmp_db)
    try:
        count_after = after.execute("SELECT COUNT(*) FROM print_jobs").fetchone()[0]
        leftover = after.execute(
            "SELECT job_id FROM print_jobs WHERE job_id = ?",
            (self_check.WRITE_TEST_JOB_ID,),
        ).fetchone()
        reasons_after = after.execute(
            "SELECT job_id, cancel_reason FROM print_jobs ORDER BY job_id"
        ).fetchall()
    finally:
        after.close()
    assert leftover is None
    assert count_after == count_before
    assert reasons_after == reasons_before
    assert code == 0


def test_polling_fail_when_heartbeat_stale(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    db.record_station_heartbeat(NOW - timedelta(hours=2))
    lines, code = run(tmp_db, paths)
    assert code == 1
    assert any(line.startswith("FAIL service polling") for line in lines)


def test_polling_pass_when_poll_interval_is_0(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    write_config(paths["config"], paths["inbox"], poll=0)
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert code == 0
    assert "INFO poll_interval_s: 0" in text
    assert "PASS service polling" in text
    assert "expected 300" not in text


def test_polling_warn_or_fail_when_printer_stale(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(hours=3)),
        connected=False,
    )
    lines, code = run(tmp_db, paths)
    assert code == 1
    assert any(line.startswith("FAIL service polling") for line in lines)


def test_log_warn_when_errors_exist(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    paths["log"].write_text(
        "\n".join(
            [
                f"{log_stamp(NOW)} ERROR    mqtt: boom {FAKE_SECRET} {FAKE_NETID}",
                "Traceback (most recent call last):",
                f"{log_stamp(NOW - timedelta(hours=30))} ERROR    mqtt: old",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert code == 1
    assert "WARN recent log errors" in text
    assert FAKE_SECRET not in text
    assert FAKE_NETID not in text
    assert "old" not in text


def test_audit_warn_when_preexisting_selected(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    make_job(
        "job-old",
        "ab123_old",
        serial=SERIAL,
        start=iso(NOW - timedelta(days=3)),
        end=iso(NOW - timedelta(days=3) + timedelta(hours=1)),
        state="FINISH",
    )
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute(
            "UPDATE print_jobs SET audit_selected = 1, audit_selected_at = ? WHERE job_id = ?",
            (iso(NOW), "job-old"),
        )
        conn.commit()
    finally:
        conn.close()
    lines, code = run(tmp_db, paths)
    assert code == 1
    assert any(line.startswith("WARN audit and unresolved") for line in lines)
    assert "pre-existing audit_selected=1 count 1" in report_text(lines)


def test_audit_fail_when_unresolved_column_missing(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute("ALTER TABLE print_jobs RENAME TO print_jobs_old")
        conn.execute(
            """CREATE TABLE print_jobs AS SELECT job_id, printer_serial, printer_ip, subtask_name,
                      gcode_file, start_time, end_time, final_state, print_error, nozzle_temper,
                      bed_temper, filament_type, user_label, label_time, cancel_reason,
                      progress_pct_at_end, actual_printer_serial, actual_filament_type,
                      sliced_filament_type, declared_printer_serial, audit_selected
               FROM print_jobs_old"""
        )
        conn.commit()
    finally:
        conn.close()
    lines, code = run(tmp_db, paths)
    assert code == 1
    assert any(line.startswith("FAIL audit and unresolved") for line in lines)


def test_redaction_hides_secrets_netids_emails_and_ips(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute(
            "UPDATE uploads SET student_name = ? WHERE upload_id = ?",
            (FAKE_NAME, "u-latest"),
        )
        conn.commit()
    finally:
        conn.close()
    paths["log"].write_text(
        (
            f"{log_stamp(NOW)} ERROR    main: "
            f"{FAKE_SECRET} {FAKE_BLOB} access_code={FAKE_ACCESS} {FAKE_NETID} {FAKE_EMAIL} "
            f"{FAKE_IP} {FAKE_LOG_IP} {FAKE_NAME} {FAKE_NETID}_benchy.gcode.3mf {SERIAL} "
            f"\"serial\": \"{FAKE_FULL_SERIAL}\" ?t={FAKE_URL_TOKEN}\n"
        ),
        encoding="utf-8",
    )
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert lines[-1] == "secrets check: PASS"
    for leaked in (
        FAKE_SECRET,
        FAKE_BLOB,
        FAKE_ACCESS,
        FAKE_NETID,
        FAKE_EMAIL,
        FAKE_IP,
        FAKE_LOG_IP,
        FAKE_NAME,
        f"{FAKE_NETID}_benchy.gcode.3mf",
        SERIAL,
        FAKE_FULL_SERIAL,
        FAKE_URL_TOKEN,
        "example.edu",
    ):
        assert leaked not in text
    assert "***@***" in text
    assert code == 1


def test_cli_exit_code_and_module(tmp_db, tmp_path, capsys):
    paths = seed_happy(tmp_db, tmp_path)
    code = self_check.main(
        [
            "--db",
            str(tmp_db),
            "--log",
            str(paths["log"]),
            "--config",
            str(paths["config"]),
            "--inbox",
            str(paths["inbox"]),
        ]
    )
    out = capsys.readouterr().out
    assert "secrets check: PASS" in out
    assert code in (0, 1)


def test_missing_config_skips_logs_and_fails_secrets(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    paths["config"].unlink()
    seeded_secret_log(paths["log"])
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert code == 1
    assert any(line.startswith("FAIL config") for line in lines)
    assert "skipped because config is missing or invalid" in text
    assert FAKE_SECRET not in text
    assert_no_fake_secrets(text)
    assert lines[-1] == "secrets check: FAIL"


def test_invalid_config_skips_logs_and_fails_secrets(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    paths["config"].write_text("{not-json", encoding="utf-8")
    seeded_secret_log(paths["log"])
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert code == 1
    assert any(line.startswith("FAIL config") for line in lines)
    assert "skipped because config is missing or invalid" in text
    assert_no_fake_secrets(text)
    assert lines[-1] == "secrets check: FAIL"


def test_pattern_redaction_without_config_values():
    raw = (
        f"access_code={FAKE_ACCESS} webhook_secret={FAKE_SECRET} webhook={FAKE_SECRET} {FAKE_BLOB} "
        f"\"serial\": \"{FAKE_FULL_SERIAL}\" https://example.test/x?t={FAKE_URL_TOKEN} "
        f"{FAKE_EMAIL} {FAKE_LOG_IP} C:\\prints\\st300\\part.3mf "
        f'{{"webhook_secret": "{FAKE_SECRET}", "access_code": "{FAKE_ACCESS}", '
        f'"blob_token": "{FAKE_BLOB}", "webhook": "{FAKE_SECRET}"}}'
    )
    redacted = self_check.redact_line(raw, [], [])
    assert_no_fake_secrets(redacted)
    assert FAKE_SECRET not in redacted
    assert "webhook_secret" in redacted
    assert "access_code" in redacted
    assert "blob_token" in redacted
    assert "webhook_secret***" not in redacted
    assert "***@***" in redacted
    assert "st300" in redacted
    assert self_check.secrets_leaked(redacted, []) == []
    assert self_check.secrets_leaked(raw, []) != []


def test_secrets_scan_flags_json_secret_forms():
    raw = (
        f'{{"webhook_secret": "{FAKE_SECRET}", "access_code": "{FAKE_ACCESS}", '
        f'"blob_token": "{FAKE_BLOB}"}} webhook={FAKE_SECRET}'
    )
    assert self_check.secrets_leaked(raw, []) != []
    redacted = self_check.redact_line(raw, [], [])
    assert FAKE_SECRET not in redacted
    assert FAKE_ACCESS not in redacted
    assert FAKE_BLOB not in redacted
    assert "webhook_secret" in redacted
    assert self_check.secrets_leaked(redacted, []) == []


def test_forced_exception_redacts_secrets_and_names_db(tmp_db, tmp_path, capsys, monkeypatch):
    paths = seed_happy(tmp_db, tmp_path)

    def boom(**_kwargs):
        raise RuntimeError(
            f"{FAKE_SECRET} {FAKE_ACCESS} {FAKE_FULL_SERIAL} {FAKE_EMAIL} {FAKE_BLOB}"
        )

    monkeypatch.setattr(self_check, "run_checks", boom)
    code = self_check.main(
        [
            "--db",
            str(tmp_db),
            "--log",
            str(paths["log"]),
            "--config",
            str(paths["config"]),
            "--inbox",
            str(paths["inbox"]),
        ]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "RuntimeError" in out
    assert "looked for" not in out
    assert_no_fake_secrets(out)
    assert FAKE_SECRET not in out
    assert "secrets check: FAIL" in out


def test_forced_exception_without_config_prints_only_class(tmp_db, tmp_path, capsys, monkeypatch):
    paths = seed_happy(tmp_db, tmp_path)
    paths["config"].unlink()

    def boom(**_kwargs):
        raise RuntimeError(
            f'{{"webhook_secret": "{FAKE_SECRET}", "access_code": "{FAKE_ACCESS}"}}'
        )

    monkeypatch.setattr(self_check, "run_checks", boom)
    code = self_check.main(
        [
            "--db",
            str(tmp_db),
            "--log",
            str(paths["log"]),
            "--config",
            str(paths["config"]),
        ]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert out == "FAIL self-check: RuntimeError\nsecrets check: FAIL\n"
    assert FAKE_SECRET not in out
    assert FAKE_ACCESS not in out


def test_write_test_on_readonly_db_fails_without_raw_sqlite_error(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    os.chmod(tmp_db, 0o444)
    try:
        lines, code = run(tmp_db, paths, write_test=True)
    finally:
        os.chmod(tmp_db, 0o644)
    text = report_text(lines)
    assert code == 1
    assert any(line.startswith("FAIL cancel reason") for line in lines)
    assert "write-test failed: OperationalError" in text
    assert "attempt to write a readonly database" not in text
    assert FAKE_SECRET not in text
    assert lines[-1] == "secrets check: PASS"


def test_nonsqlite_error_does_not_claim_missing_log(tmp_db, tmp_path, capsys, monkeypatch):
    paths = seed_happy(tmp_db, tmp_path)

    def boom(**_kwargs):
        raise RuntimeError("synthetic crash")

    monkeypatch.setattr(self_check, "run_checks", boom)
    code = self_check.main(
        [
            "--db",
            str(tmp_db),
            "--log",
            str(paths["log"]),
            "--config",
            str(paths["config"]),
        ]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "RuntimeError" in out
    assert "looked for" not in out
    assert str(paths["log"]) not in out


def test_sqlite_error_handler_looks_for_db(tmp_db, tmp_path, capsys, monkeypatch):
    paths = seed_happy(tmp_db, tmp_path)

    def boom(**_kwargs):
        raise sqlite3.OperationalError(
            f"readonly {FAKE_SECRET} {FAKE_ACCESS} {FAKE_FULL_SERIAL} {FAKE_EMAIL}"
        )

    monkeypatch.setattr(self_check, "run_checks", boom)
    code = self_check.main(
        [
            "--db",
            str(tmp_db),
            "--log",
            str(paths["log"]),
            "--config",
            str(paths["config"]),
        ]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "OperationalError" in out
    assert f"looked for {tmp_db}" in out
    assert_no_fake_secrets(out)
    assert FAKE_SECRET not in out


def test_email_redaction_runs_before_netid():
    redacted = self_check.redact_line(f"mail {FAKE_EMAIL}", [FAKE_NETID], [])
    assert redacted == "mail ***@***"
    assert "example.edu" not in redacted


def test_netid_regex_leaves_path_piece_st300():
    raw = r"C:\prints\st300\part.3mf"
    redacted = self_check.redact_line(raw, [], [])
    assert "st300" in redacted
    assert self_check.secrets_leaked(redacted, []) == []


def test_ip_regex_redacts_address_missing_from_config():
    redacted = self_check.redact_line(f"peer {FAKE_LOG_IP} {FAKE_EMAIL}", [], [])
    assert FAKE_LOG_IP not in redacted
    assert "***@***" in redacted
    assert "example.edu" not in redacted


def test_default_mode_opens_readonly_database(tmp_db, tmp_path):
    paths = seed_happy(tmp_db, tmp_path)
    write_config(paths["config"], paths["inbox"], poll=0)
    conn = self_check.connect_readonly(tmp_db)
    try:
        with pytest.raises(sqlite3.Error):
            conn.execute(
                "INSERT INTO print_jobs (job_id, printer_serial, printer_ip, start_time) "
                "VALUES (?, ?, ?, ?)",
                ("w2-probe", "SELF", "0.0.0.0", iso(NOW)),
            )
    finally:
        conn.close()
    leftover = sqlite3.connect(tmp_db)
    try:
        found = leftover.execute(
            "SELECT job_id FROM print_jobs WHERE job_id = ?",
            ("w2-probe",),
        ).fetchone()
    finally:
        leftover.close()
    assert found is None
    json_secrets = f'{{"webhook_secret": "{FAKE_SECRET}", "access_code": "{FAKE_ACCESS}"}}'
    redacted = self_check.redact_line(json_secrets, [], [])
    assert FAKE_SECRET not in redacted
    assert FAKE_ACCESS not in redacted
    assert "webhook_secret" in redacted
    assert "access_code" in redacted
    lines, code = run(tmp_db, paths)
    text = report_text(lines)
    assert "PASS database" in text
    assert "PASS config" in text
    assert "INFO poll_interval_s: 0" in text
    assert "PASS service polling" in text
    assert code == 0
    assert lines[-1] == "secrets check: PASS"


def test_log_window_parses_local_timestamps(tmp_db, tmp_path, monkeypatch):
    paths = seed_happy(tmp_db, tmp_path)
    previous = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        # 14:00 EST on Jan 2 is 19:00 UTC, 23h before NOW. Parsed as UTC it is 28h old.
        paths["log"].write_text(
            "2026-01-02 14:00:00 ERROR    mqtt: local-window-hit\n",
            encoding="utf-8",
        )
        lines, code = run(tmp_db, paths)
        text = report_text(lines)
        assert code == 1
        assert "WARN recent log errors" in text
        assert "local-window-hit" in text
    finally:
        if previous is None:
            monkeypatch.delenv("TZ", raising=False)
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()
