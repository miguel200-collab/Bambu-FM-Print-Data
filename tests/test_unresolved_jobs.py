"""Stale open jobs get a detectable unresolved reason. Sweep never writes final_state."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import database as db
from analysis import unresolved_jobs
from station import unresolved
from tests.conftest import make_job

NOW = datetime(2026, 10, 3, 12, 0, 0, tzinfo=timezone.utc)
START = NOW - timedelta(hours=30)
SERIAL = "SERIAL_A"


def iso(dt: datetime) -> str:
    return dt.isoformat()


def open_job(job_id: str = "job-open", start: datetime = START, serial: str = SERIAL) -> None:
    make_job(
        job_id,
        "ab123_benchy",
        serial=serial,
        start=iso(start),
        end=None,
        state=None,
    )


def sweep(**kwargs):
    return unresolved.sweep_unresolved_jobs(now=NOW, threshold_s=3600, **kwargs)


def test_unknown_when_no_detectable_evidence(tmp_db):
    open_job()
    assert sweep() == 1
    row = db.get_job("job-open")
    assert row["final_state"] is None
    assert row["unresolved_reason"] == "unknown"
    assert "no later job" in row["unresolved_detail"]
    assert row["unresolved_at"] == iso(NOW)


def test_printer_reset_or_new_job_when_later_job_exists(tmp_db):
    open_job("job-old")
    make_job(
        "job-new",
        "ab123_next",
        serial=SERIAL,
        start=iso(START + timedelta(hours=2)),
        end=iso(START + timedelta(hours=3)),
        state="FINISH",
    )
    sweep()
    row = db.get_job("job-old")
    assert row["final_state"] is None
    assert row["unresolved_reason"] == "printer_reset_or_new_job"
    assert "job-new" in row["unresolved_detail"]


def test_printer_reset_when_printer_reports_idle(tmp_db):
    open_job()
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(minutes=1)),
        connected=True,
        last_gcode_state="IDLE",
        last_mc_percent=0,
    )
    sweep()
    assert db.get_job("job-open")["unresolved_reason"] == "printer_reset_or_new_job"


def test_station_offline_when_heartbeat_gap_covers_the_job(tmp_db):
    open_job()
    db.record_station_start(START + timedelta(hours=1))
    db.record_station_heartbeat(START + timedelta(hours=1, minutes=5))
    db.record_station_start(START + timedelta(hours=4))
    sweep()
    row = db.get_job("job-open")
    assert row["unresolved_reason"] == "station_offline"
    assert "station gap" in row["unresolved_detail"]
    assert row["final_state"] is None


def test_mqtt_gap_when_messages_stop_but_link_stays_up(tmp_db):
    open_job()
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(hours=2)),
        connected=True,
        last_gcode_state="RUNNING",
        last_subtask_name="ab123_benchy",
        last_mc_percent=40,
    )
    sweep()
    row = db.get_job("job-open")
    assert row["unresolved_reason"] == "mqtt_gap"
    assert row["final_state"] is None


def test_printer_unreachable_when_mqtt_is_disconnected(tmp_db):
    open_job()
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(minutes=12)),
        last_disconnect_at=iso(NOW - timedelta(minutes=11)),
        connected=False,
        last_gcode_state="RUNNING",
        last_error="disconnect",
    )
    sweep()
    assert db.get_job("job-open")["unresolved_reason"] == "printer_unreachable"


def test_printer_unreachable_waits_until_disconnect_exceeds_mqtt_gap(tmp_db):
    open_job()
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(minutes=2)),
        last_disconnect_at=iso(NOW - timedelta(minutes=1)),
        connected=False,
        last_gcode_state="RUNNING",
        last_error="disconnect",
    )
    sweep()
    row = db.get_job("job-open")
    assert row["unresolved_reason"] != "printer_unreachable"
    assert row["final_state"] is None


def test_idle_at_nonzero_percent_is_printer_reset(tmp_db):
    open_job()
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(minutes=1)),
        connected=True,
        last_gcode_state="IDLE",
        last_mc_percent=42,
    )
    sweep()
    assert db.get_job("job-open")["unresolved_reason"] == "printer_reset_or_new_job"


def test_backfill_prefix_for_jobs_before_first_start(tmp_db):
    db.record_station_start(NOW - timedelta(hours=1))
    open_job()
    sweep()
    detail = db.get_job("job-open")["unresolved_detail"]
    assert detail.startswith("backfill:")
    assert db.get_job("job-open")["final_state"] is None


def test_alternating_ticks_keep_first_unresolved_at(tmp_db):
    open_job()
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(minutes=2)),
        last_disconnect_at=iso(NOW - timedelta(minutes=1)),
        connected=False,
        last_gcode_state="RUNNING",
        last_subtask_name="ab123_benchy",
        last_mc_percent=40,
        last_error="disconnect",
    )
    sweep()
    first = db.get_job("job-open")
    assert first["unresolved_reason"] is not None
    first_at = first["unresolved_at"]
    live_running = {
        SERIAL: {
            "serial": SERIAL,
            "connected": True,
            "state": "RUNNING",
            "subtask_name": "ab123_benchy",
            "mc_percent": 40,
        }
    }
    for tick in range(10):
        if tick % 2 == 0:
            db.record_printer_link(
                SERIAL,
                last_message_at=iso(NOW - timedelta(seconds=30)),
                last_connect_at=iso(NOW - timedelta(seconds=20)),
                connected=True,
                last_gcode_state="RUNNING",
                last_subtask_name="ab123_benchy",
                last_mc_percent=40,
                last_error="",
            )
            sweep(live_by_serial=live_running)
        else:
            db.record_printer_link(
                SERIAL,
                last_message_at=iso(NOW - timedelta(seconds=10)),
                last_disconnect_at=iso(NOW - timedelta(seconds=5)),
                connected=False,
                last_gcode_state="RUNNING",
                last_subtask_name="ab123_benchy",
                last_mc_percent=40,
                last_error="disconnect",
            )
            sweep()
        row = db.get_job("job-open")
        assert row["unresolved_at"] == first_at
        assert row["unresolved_reason"] is not None
        assert row["final_state"] is None


def test_active_print_past_threshold_is_not_marked(tmp_db):
    open_job()
    live = {
        SERIAL: {
            "serial": SERIAL,
            "connected": True,
            "state": "RUNNING",
            "subtask_name": "ab123_benchy",
            "mc_percent": 55,
        }
    }
    db.record_printer_link(
        SERIAL,
        last_message_at=iso(NOW - timedelta(seconds=20)),
        connected=True,
        last_gcode_state="RUNNING",
        last_subtask_name="ab123_benchy",
        last_mc_percent=55,
    )
    assert sweep(live_by_serial=live) == 0
    row = db.get_job("job-open")
    assert row["unresolved_reason"] is None
    assert row["final_state"] is None


def test_marked_job_clears_when_printer_is_still_printing_it(tmp_db):
    open_job()
    sweep()
    assert db.get_job("job-open")["unresolved_reason"] == "unknown"
    live = {
        SERIAL: {
            "serial": SERIAL,
            "connected": True,
            "state": "RUNNING",
            "subtask_name": "ab123_benchy",
            "mc_percent": 70,
        }
    }
    sweep(live_by_serial=live)
    row = db.get_job("job-open")
    assert row["unresolved_reason"] is None
    assert row["final_state"] is None


def test_startup_sweep_marks_historical_open_job_before_mqtt_state(tmp_db):
    open_job()
    live = {SERIAL: {"serial": SERIAL, "connected": False, "state": None}}
    assert sweep(live_by_serial=live) == 1
    assert db.get_job("job-open")["unresolved_reason"] == "unknown"
    assert db.get_job("job-open")["final_state"] is None


def test_young_job_is_not_marked(tmp_db):
    open_job(start=NOW - timedelta(minutes=10))
    assert sweep() == 0
    assert db.get_job("job-open")["unresolved_reason"] is None


def test_late_final_state_clears_unresolved_and_keeps_verdict(tmp_db):
    open_job()
    sweep()
    assert db.get_job("job-open")["unresolved_reason"] == "unknown"
    db.update_job_end("job-open", iso(NOW + timedelta(minutes=5)), "FINISH")
    row = db.get_job("job-open")
    assert row["final_state"] == "FINISH"
    assert row["unresolved_reason"] is None
    assert row["unresolved_detail"] is None
    assert row["unresolved_at"] is None


def test_sweep_rerun_is_idempotent(tmp_db):
    open_job()
    assert sweep() == 1
    first = db.get_job("job-open")
    assert sweep() == 0
    second = db.get_job("job-open")
    assert second["unresolved_reason"] == first["unresolved_reason"]
    assert second["unresolved_at"] == first["unresolved_at"]
    assert second["unresolved_detail"] == first["unresolved_detail"]
    assert second["final_state"] is None


def test_migration_adds_unresolved_columns_and_reruns(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE print_jobs (job_id TEXT PRIMARY KEY, printer_serial TEXT NOT NULL,"
        " printer_ip TEXT NOT NULL, subtask_name TEXT, gcode_file TEXT, start_time TEXT,"
        " end_time TEXT, final_state TEXT, print_error INTEGER, nozzle_temper REAL,"
        " bed_temper REAL, filament_type TEXT, user_label INTEGER, label_time TEXT)"
    )
    conn.execute(
        "INSERT INTO print_jobs (job_id, printer_serial, printer_ip, start_time)"
        " VALUES ('job-open', 'SERIAL_A', '10.0.0.1', ?)",
        (iso(START),),
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    db.init_db()
    row = db.get_job("job-open")
    assert row["unresolved_reason"] is None
    assert row["final_state"] is None
    unresolved.sweep_unresolved_jobs(now=NOW, threshold_s=3600)
    marked = db.get_job("job-open")
    db.init_db()
    again = db.get_job("job-open")
    assert again["unresolved_reason"] == marked["unresolved_reason"]
    assert again["unresolved_at"] == marked["unresolved_at"]


def test_report_lists_job_id_printer_and_time_only(tmp_db, capsys, tmp_path):
    open_job()
    sweep()
    config = tmp_path / "config.json"
    config.write_text(
        '{"printers":[{"name":"The Allee","serial":"SERIAL_A"}]}',
        encoding="utf-8",
    )
    assert unresolved_jobs.main([str(tmp_db), "--config", str(config)]) == 0
    out = capsys.readouterr().out
    assert "unknown" in out
    assert "job-open" in out
    assert "The Allee" in out
    assert iso(START) in out
    assert "ab123" not in out
    assert "unresolved_detail" not in out


def test_audit_report_includes_unresolved_reason(tmp_db):
    from analysis import audit

    open_job()
    sweep()
    result = audit.run_audit(tmp_db)
    assert result["volume"]["unresolved"] == 1
    assert result["volume"]["unresolved_by_reason"]["unknown"] == 1
    assert result["volume"]["unresolved_jobs"][0]["job_id"] == "job-open"
    text = audit.format_report(result)
    assert "unresolved by reason" in text
