"""Phase 1 tests for station-only print camera snapshots."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import httpx
import pytest
from fastapi.testclient import TestClient

import database as db
import main
from mqtt_listener import PrintEndEvent, PrinterMonitor
from station import api_server, self_check, snapshots, unresolved
from station.public_api import public_printer_snapshot

JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIFfake-jpeg-data\xff\xd9"
REPO_ROOT = Path(__file__).resolve().parent.parent


class Msg:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()


class FakeTimer:
    """Deterministic timer replacement for testing the first_layer fallback."""

    def __init__(self, delay_s: float, callback: Callable[[], None]) -> None:
        self.delay_s = delay_s
        self.callback = callback
        self.started = False
        self.cancelled = False

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True

    def fire(self) -> None:
        if self.started and not self.cancelled:
            self.callback()


def feed(mon: PrinterMonitor, **print_fields) -> None:
    mon._on_message(None, None, Msg({"print": print_fields}))


def make_worker(
    tmp_path: Path,
    fetch_fn: Callable[..., Optional[bytes]],
    *,
    mid_percent: int = 50,
    fallback_minutes: float = 5.0,
    max_queue_size: int = 256,
) -> snapshots.SnapshotWorker:
    cfg = snapshots.SnapshotConfig(
        enabled=True,
        dir=tmp_path / "snapshots",
        retention_days=365,
        fallback_first_layer_minutes=fallback_minutes,
        mid_percent=mid_percent,
    )
    worker = snapshots.SnapshotWorker(cfg, fetch_fn=fetch_fn, max_queue_size=max_queue_size)
    worker.start()
    return worker


def make_monitor(
    worker: Optional[snapshots.SnapshotWorker] = None,
    *,
    serial: str = "00M00A123456789",
    hostname: str = "192.168.50.10",
    access_code: str = "SECRETACCESS",
    name: str = "Printer 1 — Bambu X1C",
    timer_factory: Optional[Callable[[float, Callable[[], None]], FakeTimer]] = None,
) -> tuple[PrinterMonitor, queue.Queue]:
    q: queue.Queue = queue.Queue()
    mon = PrinterMonitor(
        hostname=hostname,
        serial=serial,
        access_code=access_code,
        name=name,
        event_queue=q,
        snapshot_worker=worker,
        timer_factory=timer_factory,
    )
    return mon, q


def drain_events(q: queue.Queue) -> list[PrintEndEvent]:
    out: list[PrintEndEvent] = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


# ---------------------------------------------------------------------------
# Config & .gitignore
# ---------------------------------------------------------------------------


def test_config_disabled_by_default_and_missing_block(tmp_path):
    assert snapshots.load_snapshot_config({}, db_path=tmp_path / "db.sqlite").enabled is False
    assert (
        snapshots.load_snapshot_config({"snapshots": {"enabled": False}}, db_path=tmp_path / "db.sqlite").enabled is False
    )
    assert (
        snapshots.load_snapshot_config({"snapshots": {"enabled": "true"}}, db_path=tmp_path / "db.sqlite").enabled is False
    )


def test_config_rejects_dir_inside_inbox(tmp_path, caplog):
    inbox = tmp_path / "BambuSubmissions"
    inside = inbox / "snapshots"
    with caplog.at_level(logging.WARNING):
        cfg = snapshots.load_snapshot_config(
            {"snapshots": {"enabled": True, "dir": str(inside)}},
            db_path=tmp_path / "db.sqlite",
            inbox_dir=inbox,
        )
    assert cfg.enabled is False
    assert str(inbox) not in caplog.text
    assert str(inside) not in caplog.text


def test_config_template_has_snapshots_block_and_defaults():
    tpl = json.loads((REPO_ROOT / "config.json.template").read_text(encoding="utf-8"))
    snaps = tpl["snapshots"]
    assert snaps["enabled"] is False
    assert snaps["dir"] == "snapshots"
    assert snaps["retention_days"] == 365
    assert snaps["fallback_first_layer_minutes"] == 5
    assert snaps["mid_percent"] == 50


def test_default_snapshot_path_is_gitignored():
    for sample in ("snapshots/abc-123/first_layer.jpg", "snapshots/abc-123/end.jpg.tmp"):
        proc = subprocess.run(
            ["git", "check-ignore", "-q", sample],
            cwd=REPO_ROOT,
            check=False,
        )
        assert proc.returncode == 0, f"Expected {sample} to be ignored by git"


def test_disabled_config_creates_no_dir_files_rows_or_thread(tmp_db, tmp_path):
    cfg = snapshots.SnapshotConfig(enabled=False, dir=tmp_path / "snapshots")
    worker = snapshots.SnapshotWorker(cfg, fetch_fn=lambda **_: JPEG_BYTES)
    worker.start()
    try:
        assert not worker.is_running()
        mon, _q = make_monitor(worker)
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="part_a", layer_num=1, mc_percent=10)
        feed(mon, gcode_state="RUNNING", layer_num=2, mc_percent=55)
        feed(mon, gcode_state="FINISH", layer_num=10, mc_percent=100)
        assert not (tmp_path / "snapshots").exists()
        with db._connect() as conn:
            assert conn.execute("SELECT COUNT(*) FROM job_snapshots").fetchone()[0] == 0
    finally:
        worker.stop()


# ---------------------------------------------------------------------------
# Triggers, replays, and mutant guards
# ---------------------------------------------------------------------------


def test_each_trigger_fires_once_and_zero_to_one_does_not_fire(tmp_db, tmp_path):
    calls: list[str] = []

    def fake_fetch(**_kwargs):
        calls.append("hit")
        return JPEG_BYTES

    worker = make_worker(tmp_path, fake_fetch)
    try:
        mon, q = make_monitor(worker)
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="bracket", layer_num=0, total_layer_num=40, mc_percent=0)
        # Mutant guard: 0 -> 1 must NOT fire first_layer.
        feed(mon, gcode_state="RUNNING", layer_num=1, mc_percent=5)
        assert worker.wait_idle(timeout=2.0)
        assert calls == []

        # 1 -> 2 fires first_layer (also test delta message without gcode_state).
        feed(mon, layer_num=2, mc_percent=8)
        assert worker.wait_idle(timeout=2.0)
        assert len(calls) == 1

        # Replay 1 -> 2 must NOT fire again.
        feed(mon, layer_num=1)
        feed(mon, layer_num=2)
        assert worker.wait_idle(timeout=2.0)
        assert len(calls) == 1

        # Delta message hitting mid_percent fires mid once.
        feed(mon, mc_percent=50)
        feed(mon, mc_percent=60)
        assert worker.wait_idle(timeout=2.0)
        assert len(calls) == 2

        # FINISH fires end once; duplicate FINISH is ignored.
        feed(mon, gcode_state="FINISH", layer_num=40, mc_percent=100)
        feed(mon, gcode_state="FINISH", layer_num=40, mc_percent=100)
        assert worker.wait_idle(timeout=2.0)
        assert len(calls) == 3

        (evt,) = drain_events(q)
        rows = db.list_snapshots_for_job(evt.job_id)
        assert [(r["trigger"], r["status"]) for r in rows] == [
            ("first_layer", "ok"),
            ("mid", "ok"),
            ("end", "ok"),
        ]
        by_trigger = {r["trigger"]: r for r in rows}
        assert by_trigger["first_layer"]["layer_num"] == 2
        assert by_trigger["mid"]["mc_percent"] == 50
        assert by_trigger["end"]["mc_percent"] == 100
        assert by_trigger["end"]["layer_num"] == 40
        assert by_trigger["end"]["gcode_state"] == "FINISH"
        expected_sha = hashlib.sha256(JPEG_BYTES).hexdigest()
        for row in rows:
            assert row["sha256"] == expected_sha
            assert row["bytes"] == len(JPEG_BYTES)
            assert row["path"] == f"{evt.job_id}/{row['trigger']}.jpg"
            assert (tmp_path / "snapshots" / row["path"]).read_bytes() == JPEG_BYTES

        job = db.get_job(evt.job_id)
        assert job is not None
        assert job["progress_pct_at_end"] == 100
        assert job["layer_num_at_end"] == 40
        assert job["total_layer_num"] == 40
    finally:
        worker.stop()


def test_canceled_job_fires_end_snapshot_with_last_active_progress_and_layer(tmp_db, tmp_path):
    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES)
    try:
        mon, q = make_monitor(worker)
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="canceled_part", layer_num=1, total_layer_num=80, mc_percent=2)
        feed(mon, gcode_state="RUNNING", layer_num=2, mc_percent=12)
        feed(mon, gcode_state="RUNNING", layer_num=31, mc_percent=38)
        # IDLE (aborted/canceled) omits mc_percent and layer_num.
        feed(mon, gcode_state="IDLE")
        assert worker.wait_idle(timeout=2.0)

        (evt,) = drain_events(q)
        assert evt.final_state == "CANCELED"
        by_trigger = {r["trigger"]: r for r in db.list_snapshots_for_job(evt.job_id)}
        assert set(by_trigger) == {"first_layer", "end"}
        assert by_trigger["end"]["gcode_state"] == "CANCELED"
        assert by_trigger["end"]["mc_percent"] == 38
        assert by_trigger["end"]["layer_num"] == 31

        job = db.get_job(evt.job_id)
        assert job is not None
        assert job["final_state"] == "CANCELED"
        assert job["progress_pct_at_end"] == 38
        assert job["layer_num_at_end"] == 31
        assert job["total_layer_num"] == 80
    finally:
        worker.stop()


def test_fallback_timer_fires_when_layer_num_never_reported(tmp_db, tmp_path):
    timers: list[FakeTimer] = []

    def factory(delay_s: float, cb: Callable[[], None]) -> FakeTimer:
        t = FakeTimer(delay_s, cb)
        timers.append(t)
        return t

    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES, fallback_minutes=5.0)
    try:
        mon, q = make_monitor(worker, timer_factory=factory)
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="no_layers", mc_percent=3)
        assert len(timers) == 1
        assert timers[0].delay_s == 300.0
        assert timers[0].started is True

        timers[0].fire()
        assert worker.wait_idle(timeout=2.0)
        feed(mon, gcode_state="FINISH", mc_percent=100)
        assert worker.wait_idle(timeout=2.0)

        (evt,) = drain_events(q)
        rows = db.list_snapshots_for_job(evt.job_id)
        assert [r["trigger"] for r in rows] == ["first_layer", "end"]
        assert rows[0]["layer_num"] is None
        assert rows[0]["status"] == "ok"
    finally:
        worker.stop()


def test_fallback_timer_cancelled_when_layer_num_triggers(tmp_db, tmp_path):
    timers: list[FakeTimer] = []

    def factory(delay_s: float, cb: Callable[[], None]) -> FakeTimer:
        t = FakeTimer(delay_s, cb)
        timers.append(t)
        return t

    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES, fallback_minutes=5.0)
    try:
        mon, q = make_monitor(worker, timer_factory=factory)
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="with_layers")
        assert len(timers) == 1
        feed(mon, gcode_state="RUNNING", layer_num=1)
        feed(mon, gcode_state="RUNNING", layer_num=2)
        assert timers[0].cancelled is True
        timers[0].fire()
        assert worker.wait_idle(timeout=2.0)
        feed(mon, gcode_state="FINISH")
        assert worker.wait_idle(timeout=2.0)

        (evt,) = drain_events(q)
        rows = db.list_snapshots_for_job(evt.job_id)
        assert [r["trigger"] for r in rows] == ["first_layer", "end"]
    finally:
        worker.stop()


def test_fallback_timer_cancelled_when_job_ends_no_snapshot_after_end(tmp_db, tmp_path):
    timers: list[FakeTimer] = []

    def factory(delay_s: float, cb: Callable[[], None]) -> FakeTimer:
        t = FakeTimer(delay_s, cb)
        timers.append(t)
        return t

    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES, fallback_minutes=5.0)
    try:
        mon, q = make_monitor(worker, timer_factory=factory)
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="quick_cancel")
        assert len(timers) == 1
        assert timers[0].started is True

        feed(mon, gcode_state="IDLE")
        assert timers[0].cancelled is True
        # Even if the timer callback is invoked late after end, nothing fires.
        timers[0].callback()
        assert worker.wait_idle(timeout=2.0)

        (evt,) = drain_events(q)
        assert evt.final_state == "CANCELED"
        rows = db.list_snapshots_for_job(evt.job_id)
        assert [r["trigger"] for r in rows] == ["end"]
    finally:
        worker.stop()


def test_restart_reattach_never_creates_two_timers_for_one_job(tmp_db, tmp_path):
    now = datetime.now(timezone.utc)
    # Case 1: open job with no layer_num and no saved first_layer -> at most 1 timer across repeated RUNNING.
    db.create_job(
        job_id="job-reattach-no-layer",
        printer_serial="SER_T1",
        printer_ip="192.168.50.21",
        start_time=(now - timedelta(minutes=30)).isoformat(),
        subtask_name="no_layer_part.gcode.3mf",
    )
    timers_1: list[FakeTimer] = []

    def factory_1(delay_s: float, cb: Callable[[], None]) -> FakeTimer:
        t = FakeTimer(delay_s, cb)
        timers_1.append(t)
        return t

    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES, fallback_minutes=5.0)
    try:
        mon1, _q1 = make_monitor(worker, serial="SER_T1", timer_factory=factory_1)
        feed(mon1, gcode_state="RUNNING", subtask_name="no_layer_part.gcode.3mf", mc_percent=5)
        feed(mon1, gcode_state="RUNNING", mc_percent=6)
        feed(mon1, gcode_state="PAUSE", mc_percent=6)
        feed(mon1, gcode_state="RUNNING", mc_percent=7)
        assert mon1._current_job_id == "job-reattach-no-layer"
        assert len(timers_1) == 1
        mon1.stop()

        # Case 2: open job that already has first_layer saved -> 0 timers created on restart.
        db.record_job_snapshot(
            "job-reattach-no-layer",
            "first_layer",
            now.isoformat(),
            layer_num=None,
            mc_percent=5,
            gcode_state="RUNNING",
            path="job-reattach-no-layer/first_layer.jpg",
            sha256="cc" * 32,
            byte_count=10,
            status="ok",
        )
        timers_2: list[FakeTimer] = []

        def factory_2(delay_s: float, cb: Callable[[], None]) -> FakeTimer:
            t = FakeTimer(delay_s, cb)
            timers_2.append(t)
            return t

        mon2, _q2 = make_monitor(worker, serial="SER_T1", timer_factory=factory_2)
        feed(mon2, gcode_state="RUNNING", subtask_name="no_layer_part.gcode.3mf", mc_percent=10)
        assert mon2._current_job_id == "job-reattach-no-layer"
        assert len(timers_2) == 0
    finally:
        worker.stop()


# ---------------------------------------------------------------------------
# Restart re-attachment (Refinement A)
# ---------------------------------------------------------------------------


def test_restart_mid_print_reattaches_and_does_not_duplicate_snapshots(tmp_db, tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    db.create_job(
        job_id="job-live",
        printer_serial="SER_R1",
        printer_ip="192.168.50.11",
        start_time=(now - timedelta(hours=1)).isoformat(),
        subtask_name="vase.gcode.3mf",
    )
    db.record_job_snapshot(
        "job-live",
        "first_layer",
        now.isoformat(),
        layer_num=2,
        mc_percent=5,
        gcode_state="RUNNING",
        path="job-live/first_layer.jpg",
        sha256="aa" * 32,
        byte_count=10,
        status="ok",
    )
    db.record_job_snapshot(
        "job-live",
        "mid",
        now.isoformat(),
        layer_num=50,
        mc_percent=50,
        gcode_state="RUNNING",
        path="job-live/mid.jpg",
        sha256="bb" * 32,
        byte_count=10,
        status="ok",
    )

    calls: list[str] = []
    worker = make_worker(tmp_path, lambda **_: calls.append("fetch") or JPEG_BYTES)
    try:
        fresh, q = make_monitor(worker, serial="SER_R1")
        feed(fresh, gcode_state="RUNNING", subtask_name="vase.gcode.3mf", layer_num=52, mc_percent=55)
        assert worker.wait_idle(timeout=2.0)
        assert calls == []

        # Refinement A(3): unresolved-jobs sweep must not mark a re-attached running job.
        monkeypatch.setattr(fresh._client, "is_connected", lambda: True)
        marked = unresolved.sweep_unresolved_jobs(
            threshold_s=60,
            live_by_serial=unresolved.live_snapshots([fresh]),
            now=now + timedelta(hours=2),
        )
        assert marked == 0
        job = db.get_job("job-live")
        assert job is not None and job["unresolved_reason"] is None

        feed(fresh, gcode_state="FINISH", layer_num=100, mc_percent=100)
        assert worker.wait_idle(timeout=2.0)
        (evt,) = drain_events(q)
        assert evt.job_id == "job-live"
        assert len(calls) == 1
        assert [r["trigger"] for r in db.list_snapshots_for_job("job-live")] == [
            "first_layer",
            "mid",
            "end",
        ]
    finally:
        worker.stop()


def test_restart_does_not_reattach_stale_open_job_over_48h(tmp_db, tmp_path):
    now = datetime.now(timezone.utc)
    db.create_job(
        job_id="job-stale",
        printer_serial="SER_R2",
        printer_ip="192.168.50.12",
        start_time=(now - timedelta(days=3)).isoformat(),
        subtask_name="benchy.gcode.3mf",
    )
    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES)
    try:
        fresh, _q = make_monitor(worker, serial="SER_R2")
        feed(fresh, gcode_state="RUNNING", subtask_name="benchy.gcode.3mf", layer_num=10, mc_percent=20)
        assert fresh._current_job_id != "job-stale"
    finally:
        worker.stop()


def test_restart_does_not_reattach_open_job_that_is_not_latest_for_printer(tmp_db, tmp_path):
    now = datetime.now(timezone.utc)
    db.create_job(
        job_id="job-older-open",
        printer_serial="SER_R3",
        printer_ip="192.168.50.13",
        start_time=(now - timedelta(hours=4)).isoformat(),
        subtask_name="gear.gcode.3mf",
    )
    db.create_job(
        job_id="job-newer-ended",
        printer_serial="SER_R3",
        printer_ip="192.168.50.13",
        start_time=(now - timedelta(hours=1)).isoformat(),
        subtask_name="other.gcode.3mf",
    )
    db.update_job_end("job-newer-ended", (now - timedelta(minutes=30)).isoformat(), "FINISH")

    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES)
    try:
        fresh, _q = make_monitor(worker, serial="SER_R3")
        feed(fresh, gcode_state="RUNNING", subtask_name="gear.gcode.3mf", layer_num=5, mc_percent=10)
        assert fresh._current_job_id not in ("job-older-open", "job-newer-ended")
    finally:
        worker.stop()


def test_restart_does_not_reattach_unresolved_open_job(tmp_db, tmp_path):
    now = datetime.now(timezone.utc)
    db.create_job(
        job_id="job-unresolved",
        printer_serial="SER_R4",
        printer_ip="192.168.50.14",
        start_time=(now - timedelta(hours=2)).isoformat(),
        subtask_name="box.gcode.3mf",
    )
    db.mark_job_unresolved("job-unresolved", "printer_unreachable", "test", now.isoformat())

    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES)
    try:
        fresh, _q = make_monitor(worker, serial="SER_R4")
        feed(fresh, gcode_state="RUNNING", subtask_name="box.gcode.3mf", layer_num=5, mc_percent=10)
        assert fresh._current_job_id != "job-unresolved"
    finally:
        worker.stop()


# ---------------------------------------------------------------------------
# Camera errors, slow fetch, and non-blocking guarantee
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fetch_impl,expected_error",
    [
        (lambda **_: None, "camera_returned_none"),
        (lambda **_: (_ for _ in ()).throw(RuntimeError("boom SECRETACCESS http://192.168.50.10/cam")), "RuntimeError"),
        (
            lambda **_: (_ for _ in ()).throw(httpx.TimeoutException("timed out")),
            "TimeoutException",
        ),
    ],
)
def test_camera_error_records_failed_row_and_job_end_still_saved(tmp_db, tmp_path, caplog, fetch_impl, expected_error):
    worker = make_worker(tmp_path, fetch_impl)
    try:
        mon, q = make_monitor(worker)
        with caplog.at_level(logging.INFO, logger="station.snapshots"):
            feed(mon, gcode_state="IDLE")
            feed(mon, gcode_state="RUNNING", subtask_name="ab1234_part")
            feed(mon, gcode_state="FAILED", print_error=1234)
            assert worker.wait_idle(timeout=2.0)

        (evt,) = drain_events(q)
        assert evt.final_state == "FAILED"
        job = db.get_job(evt.job_id)
        assert job is not None and job["final_state"] == "FAILED"
        (row,) = db.list_snapshots_for_job(evt.job_id)
        assert row["status"] == "failed"
        assert row["error"] == expected_error
        assert row["path"] is None
        assert "SECRETACCESS" not in caplog.text
        assert "192.168.50.10" not in caplog.text
        assert "ab1234" not in caplog.text
    finally:
        worker.stop()


def test_slow_fetch_does_not_delay_mqtt_callback_and_runs_off_thread(tmp_db, tmp_path):
    release = threading.Event()
    started = threading.Event()
    fetch_threads: list[int] = []

    def slow_fetch(**_kwargs):
        fetch_threads.append(threading.get_ident())
        started.set()
        release.wait(timeout=10.0)
        return JPEG_BYTES

    worker = make_worker(tmp_path, slow_fetch)
    try:
        mon, q = make_monitor(worker)
        callback_thread = threading.get_ident()
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="slow_part", layer_num=1)

        t0 = time.monotonic()
        feed(mon, gcode_state="RUNNING", layer_num=2)
        elapsed = time.monotonic() - t0

        assert elapsed < 0.5
        assert started.wait(timeout=2.0)
        assert fetch_threads and fetch_threads[0] != callback_thread
        release.set()
        assert worker.wait_idle(timeout=2.0)
        assert len(q.queue) == 0
    finally:
        release.set()
        worker.stop()


# ---------------------------------------------------------------------------
# Secrets redaction & queue full drop counter (Refinements B & F)
# ---------------------------------------------------------------------------


def test_snapshot_request_repr_hides_access_code_and_camera_url():
    req = snapshots.SnapshotRequest(
        job_id="job-1",
        trigger="first_layer",
        printer_ip="192.168.50.10",
        access_code="TOP_SECRET_CODE",
        camera_url="http://192.168.50.10/secret-cam-url",
        layer_num=2,
        mc_percent=5,
        gcode_state="RUNNING",
        requested_at="2026-12-25T00:00:00+00:00",
    )
    rendered = repr(req)
    assert "TOP_SECRET_CODE" not in rendered
    assert "secret-cam-url" not in rendered
    assert "job-1" in rendered


def test_snapshot_logs_contain_no_secrets_paths_ips_or_student_info(tmp_db, tmp_path, caplog):
    def fake_fetch(**_kwargs):
        return JPEG_BYTES

    worker = make_worker(tmp_path, fake_fetch)
    try:
        mon, _q = make_monitor(
            worker,
            serial="00M00ASECRET",
            hostname="192.168.99.42",
            access_code="ACCESS_SECRET_99",
        )
        mon._camera_url = "https://192.168.99.42/ipcam_secret_url"
        with caplog.at_level(logging.INFO, logger="station.snapshots"):
            feed(mon, gcode_state="IDLE")
            feed(mon, gcode_state="RUNNING", subtask_name="zz9999_secret_model")
            feed(mon, gcode_state="FINISH")
            assert worker.wait_idle(timeout=2.0)

        for secret in (
            "00M00ASECRET",
            "192.168.99.42",
            "ACCESS_SECRET_99",
            "ipcam_secret_url",
            "zz9999",
            "secret_model",
            str(tmp_path),
        ):
            assert secret not in caplog.text
    finally:
        worker.stop()


def test_queue_full_counts_drops_and_logs_only_job_and_trigger(tmp_path, caplog):
    cfg = snapshots.SnapshotConfig(enabled=True, dir=tmp_path / "snapshots")
    # Do not start the worker so the bounded queue fills deterministically.
    worker = snapshots.SnapshotWorker(cfg, max_queue_size=1)
    req1 = snapshots.SnapshotRequest(
        job_id="job-a",
        trigger="first_layer",
        printer_ip="10.0.0.1",
        access_code="SECRET1",
        camera_url="https://10.0.0.1/cam",
        layer_num=2,
        mc_percent=5,
        gcode_state="RUNNING",
        requested_at="t",
    )
    req2 = snapshots.SnapshotRequest(
        job_id="job-b",
        trigger="mid",
        printer_ip="10.0.0.2",
        access_code="SECRET2",
        camera_url="https://10.0.0.2/cam",
        layer_num=50,
        mc_percent=50,
        gcode_state="RUNNING",
        requested_at="t",
    )
    with caplog.at_level(logging.WARNING, logger="station.snapshots"):
        assert worker.enqueue(req1) is True
        assert worker.enqueue(req2) is False
    assert worker.dropped_count == 1
    assert "job-b" in caplog.text
    assert "mid" in caplog.text
    assert "dropped=1" in caplog.text
    assert "SECRET2" not in caplog.text
    assert "10.0.0.2" not in caplog.text
    assert "/cam" not in caplog.text


# ---------------------------------------------------------------------------
# Migration & UNIQUE constraint
# ---------------------------------------------------------------------------


def test_migration_on_old_schema_keeps_rows_and_is_idempotent(tmp_path, monkeypatch):
    old_db = tmp_path / "old.db"
    conn = sqlite3.connect(old_db)
    conn.execute(
        """CREATE TABLE print_jobs (
            job_id TEXT PRIMARY KEY,
            printer_serial TEXT NOT NULL,
            printer_ip TEXT NOT NULL,
            subtask_name TEXT,
            gcode_file TEXT,
            start_time TEXT,
            end_time TEXT,
            final_state TEXT,
            nozzle_temper REAL,
            bed_temper REAL,
            filament_type TEXT,
            user_label INTEGER,
            label_time TEXT,
            layer_height REAL,
            infill_density REAL,
            wall_loops INTEGER
        )"""
    )
    conn.execute(
        """INSERT INTO print_jobs
           (job_id, printer_serial, printer_ip, subtask_name, start_time, end_time, final_state, user_label)
           VALUES ('old-1', 'SER0', '10.0.0.5', 'legacy.gcode', 't1', 't2', 'FINISH', 0)"""
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(db, "DB_PATH", old_db)
    db.init_db()
    db.init_db()

    row = db.get_job("old-1")
    assert row is not None
    assert row["final_state"] == "FINISH"
    assert row["layer_num_at_end"] is None
    assert row["total_layer_num"] is None

    with db._connect() as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "job_snapshots" in tables


def test_job_snapshots_unique_constraint_enforced(tmp_db):
    assert db.record_job_snapshot("job-u", "mid", "2026-12-25T00:00:00+00:00", status="ok", path="job-u/mid.jpg") is True
    assert db.record_job_snapshot("job-u", "mid", "2026-12-25T00:01:00+00:00", status="failed", error="late") is False

    with pytest.raises(sqlite3.IntegrityError):
        with db._connect() as conn:
            conn.execute(
                """INSERT INTO job_snapshots (job_id, trigger, captured_at, status)
                   VALUES ('job-u', 'mid', '2026-12-25T00:02:00+00:00', 'ok')"""
            )


# ---------------------------------------------------------------------------
# Public API privacy check
# ---------------------------------------------------------------------------


def test_public_surfaces_do_not_expose_snapshots(tmp_db):
    mon, _q = make_monitor(None)
    pub = public_printer_snapshot(mon)
    assert "snapshot" not in str(pub).lower()

    app = api_server.create_app(lambda: [mon], webhook_secret="test-key")
    paths = [getattr(route, "path", "") for route in app.routes]
    assert not any("snapshot" in p.lower() for p in paths)

    client = TestClient(app)
    res = client.get("/api/printers")
    assert res.status_code == 200
    assert "snapshot" not in res.text.lower()


# ---------------------------------------------------------------------------
# Verifier fixes: MED-1, MED-2, LOW-3
# ---------------------------------------------------------------------------


def test_restart_while_paused_reattaches_and_finishes_same_job(tmp_db, tmp_path):
    """MED-1: restart while PAUSE -> RUNNING -> FINISH keeps 1 row, same job_id, no dup snaps."""
    now = datetime.now(timezone.utc)
    db.create_job(
        job_id="job-paused",
        printer_serial="SER_P1",
        printer_ip="192.168.50.31",
        start_time=(now - timedelta(hours=3)).isoformat(),
        subtask_name="paused_part.gcode.3mf",
    )
    for trig, layer, pct in (("first_layer", 2, 5), ("mid", 50, 50)):
        db.record_job_snapshot(
            "job-paused",
            trig,
            now.isoformat(),
            layer_num=layer,
            mc_percent=pct,
            gcode_state="RUNNING",
            path=f"job-paused/{trig}.jpg",
            sha256="dd" * 32,
            byte_count=10,
            status="ok",
        )

    calls: list[str] = []
    worker = make_worker(tmp_path, lambda **_: calls.append("fetch") or JPEG_BYTES)
    try:
        fresh, q = make_monitor(worker, serial="SER_P1")
        feed(fresh, gcode_state="PAUSE", subtask_name="paused_part.gcode.3mf", layer_num=55, mc_percent=55)
        assert fresh._current_job_id == "job-paused"
        feed(fresh, gcode_state="RUNNING", subtask_name="paused_part.gcode.3mf", layer_num=56, mc_percent=56)
        assert fresh._current_job_id == "job-paused"
        assert worker.wait_idle(timeout=2.0)
        assert calls == []

        feed(fresh, gcode_state="FINISH", layer_num=100, mc_percent=100)
        assert worker.wait_idle(timeout=2.0)

        (evt,) = drain_events(q)
        assert evt.job_id == "job-paused"
        assert evt.final_state == "FINISH"
        assert len(calls) == 1
        assert [r["trigger"] for r in db.list_snapshots_for_job("job-paused")] == [
            "first_layer",
            "mid",
            "end",
        ]
        with db._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM print_jobs WHERE printer_serial = 'SER_P1'").fetchone()[0]
        assert count == 1
        job = db.get_job("job-paused")
        assert job is not None and job["final_state"] == "FINISH"
    finally:
        worker.stop()


def test_startup_sweep_defers_30h_open_job_no_link_and_15m_link(tmp_db, tmp_path):
    """MED-2: 30 h open job (no saved link, or 15-min-old link) re-attaches on restart."""
    now = datetime.now(timezone.utc)
    # Case A: no saved printer_link
    db.create_job(
        job_id="job-30h-nolink",
        printer_serial="SER_S1",
        printer_ip="192.168.50.41",
        start_time=(now - timedelta(hours=30)).isoformat(),
        subtask_name="long_a.gcode.3mf",
    )
    # Case B: 15-min-old printer_link (> 10 min mqtt_gap_s)
    db.create_job(
        job_id="job-30h-oldlink",
        printer_serial="SER_S2",
        printer_ip="192.168.50.42",
        start_time=(now - timedelta(hours=30)).isoformat(),
        subtask_name="long_b.gcode.3mf",
    )
    db.record_printer_link(
        "SER_S2",
        connected=True,
        last_message_at=(now - timedelta(minutes=15)).isoformat(),
        last_gcode_state="RUNNING",
        last_subtask_name="long_b.gcode.3mf",
    )

    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES)
    try:
        m1, _q1 = make_monitor(worker, serial="SER_S1")
        m2, _q2 = make_monitor(worker, serial="SER_S2")
        marked = unresolved.sweep_unresolved_jobs(
            now=now,
            threshold_s=24 * 3600,
            live_by_serial=unresolved.live_snapshots([m1, m2]),
            startup_at=now,
        )
        assert marked == 0
        for jid in ("job-30h-nolink", "job-30h-oldlink"):
            row = db.get_job(jid)
            assert row is not None and row["unresolved_reason"] is None

        # First MQTT message arrives -> both re-attach cleanly.
        feed(m1, gcode_state="RUNNING", subtask_name="long_a.gcode.3mf", layer_num=80, mc_percent=70)
        feed(m2, gcode_state="RUNNING", subtask_name="long_b.gcode.3mf", layer_num=80, mc_percent=70)
        assert m1._current_job_id == "job-30h-nolink"
        assert m2._current_job_id == "job-30h-oldlink"
    finally:
        worker.stop()


def test_startup_sweep_still_sweeps_over_48h_and_non_latest_and_ignores_2h(tmp_db, tmp_path):
    """MED-2: >48 h job and non-latest open job still sweep; 2 h job unaffected; grace expiry sweeps."""
    now = datetime.now(timezone.utc)
    # >48 h old (not re-attachable)
    db.create_job(
        job_id="job-50h",
        printer_serial="SER_S3",
        printer_ip="192.168.50.43",
        start_time=(now - timedelta(hours=50)).isoformat(),
        subtask_name="very_old.gcode.3mf",
    )
    # Not latest row on SER_S4 (not re-attachable)
    db.create_job(
        job_id="job-older-open-s4",
        printer_serial="SER_S4",
        printer_ip="192.168.50.44",
        start_time=(now - timedelta(hours=30)).isoformat(),
        subtask_name="old_open.gcode.3mf",
    )
    db.create_job(
        job_id="job-newer-ended-s4",
        printer_serial="SER_S4",
        printer_ip="192.168.50.44",
        start_time=(now - timedelta(hours=2)).isoformat(),
        subtask_name="newer.gcode.3mf",
    )
    db.update_job_end("job-newer-ended-s4", (now - timedelta(hours=1)).isoformat(), "FINISH")
    # 2 h open job (under 24 h threshold)
    db.create_job(
        job_id="job-2h",
        printer_serial="SER_S5",
        printer_ip="192.168.50.45",
        start_time=(now - timedelta(hours=2)).isoformat(),
        subtask_name="recent.gcode.3mf",
    )
    # 30 h job whose printer never reports -> swept once grace expires
    db.create_job(
        job_id="job-30h-silent",
        printer_serial="SER_S6",
        printer_ip="192.168.50.46",
        start_time=(now - timedelta(hours=30)).isoformat(),
        subtask_name="silent.gcode.3mf",
    )

    m3, _ = make_monitor(None, serial="SER_S3")
    m4, _ = make_monitor(None, serial="SER_S4")
    m5, _ = make_monitor(None, serial="SER_S5")
    m6, _ = make_monitor(None, serial="SER_S6")
    live = unresolved.live_snapshots([m3, m4, m5, m6])

    marked = unresolved.sweep_unresolved_jobs(
        now=now,
        threshold_s=24 * 3600,
        live_by_serial=live,
        startup_at=now,
    )
    assert marked == 2
    assert db.get_job("job-50h")["unresolved_reason"] is not None
    assert db.get_job("job-older-open-s4")["unresolved_reason"] is not None
    assert db.get_job("job-2h")["unresolved_reason"] is None
    assert db.get_job("job-30h-silent")["unresolved_reason"] is None

    # After grace period expires without any report from SER_S6, job-30h-silent is swept.
    marked_after = unresolved.sweep_unresolved_jobs(
        now=now + timedelta(seconds=unresolved.DEFAULT_SWEEP_GRACE_S + 1),
        threshold_s=24 * 3600,
        live_by_serial=live,
        startup_at=now,
    )
    assert marked_after == 1
    assert db.get_job("job-30h-silent")["unresolved_reason"] is not None
    assert db.get_job("job-2h")["unresolved_reason"] is None


def test_snapshot_db_write_failure_deletes_orphan_jpg(tmp_db, tmp_path, monkeypatch):
    """LOW-3: if record_job_snapshot fails after jpg is saved, delete the orphan jpg."""
    def boom(**_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db, "record_job_snapshot", boom)
    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES)
    try:
        mon, _q = make_monitor(worker)
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="orphan_test", layer_num=1)
        feed(mon, gcode_state="RUNNING", layer_num=2)
        assert worker.wait_idle(timeout=2.0)

        snap_dir = tmp_path / "snapshots"
        leftovers = list(snap_dir.rglob("*.jpg")) if snap_dir.exists() else []
        assert leftovers == [], f"Expected no orphan jpg files, found {leftovers}"
    finally:
        worker.stop()


@pytest.mark.parametrize("paused_state", ["PAUSE", "PAUSED"])
@pytest.mark.parametrize("scenario", ["no_rows", "latest_ended_same_subtask", "open_diff_subtask"])
def test_paused_baseline_without_matching_open_job_creates_no_row_or_end_event(
    tmp_db, tmp_path, paused_state, scenario
):
    """MED-3: PAUSE/PAUSED baseline with no matching open job creates no row, no snapshot, no end event."""
    now = datetime.now(timezone.utc)
    serial = f"SER_M3_{paused_state}_{scenario}"
    initial_rows = 0
    if scenario == "latest_ended_same_subtask":
        db.create_job(
            job_id=f"ended-{paused_state}",
            printer_serial=serial,
            printer_ip="192.168.50.51",
            start_time=(now - timedelta(hours=2)).isoformat(),
            subtask_name="widget.gcode.3mf",
        )
        db.update_job_end(f"ended-{paused_state}", (now - timedelta(hours=1)).isoformat(), "FINISH")
        initial_rows = 1
    elif scenario == "open_diff_subtask":
        db.create_job(
            job_id=f"other-{paused_state}",
            printer_serial=serial,
            printer_ip="192.168.50.51",
            start_time=(now - timedelta(hours=2)).isoformat(),
            subtask_name="other.gcode.3mf",
        )
        initial_rows = 1

    calls: list[str] = []
    worker = make_worker(tmp_path, lambda **_: calls.append("fetch") or JPEG_BYTES)
    try:
        fresh, q = make_monitor(worker, serial=serial)
        feed(fresh, gcode_state=paused_state, subtask_name="widget.gcode.3mf", layer_num=10, mc_percent=50)
        assert fresh._current_job_id is None
        # Transitions to IDLE, FINISH, and FAILED must produce zero end/cancel events or snapshots.
        feed(fresh, gcode_state="IDLE")
        feed(fresh, gcode_state="FINISH")
        feed(fresh, gcode_state="FAILED")
        assert worker.wait_idle(timeout=2.0)

        assert drain_events(q) == []
        assert calls == []
        with db._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM print_jobs WHERE printer_serial = ?", (serial,)).fetchone()[0]
            snaps = conn.execute("SELECT COUNT(*) FROM job_snapshots").fetchone()[0]
        assert count == initial_rows
        assert snaps == 0
    finally:
        worker.stop()


def test_paused_state_then_running_resumes_same_job(tmp_db, tmp_path):
    """LOW-8: PAUSED -> RUNNING resumes the same job (fails if resuming checks == 'PAUSE' only)."""
    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES)
    try:
        mon, q = make_monitor(worker, serial="SER_PAUSED_RESUME")
        feed(mon, gcode_state="IDLE")
        feed(mon, gcode_state="RUNNING", subtask_name="resume_me.gcode.3mf", layer_num=1, mc_percent=5)
        jid = mon._current_job_id
        assert jid is not None
        feed(mon, gcode_state="PAUSED", layer_num=10, mc_percent=20)
        feed(mon, gcode_state="RUNNING", layer_num=11, mc_percent=22)
        assert mon._current_job_id == jid
        feed(mon, gcode_state="FINISH", layer_num=40, mc_percent=100)
        assert worker.wait_idle(timeout=2.0)

        (evt,) = drain_events(q)
        assert evt.job_id == jid
        assert evt.final_state == "FINISH"
        with db._connect() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM print_jobs WHERE printer_serial = 'SER_PAUSED_RESUME'"
            ).fetchone()[0]
        assert count == 1
    finally:
        worker.stop()


# ---------------------------------------------------------------------------
# Phase 2: Retention cleanup
# ---------------------------------------------------------------------------


def test_retention_deletes_old_jpg_keeps_new_and_non_jpg_and_marks_rows(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_dir = tmp_path / "snapshots"
    old_dir = snap_dir / "job-old"
    new_dir = snap_dir / "job-new"
    old_dir.mkdir(parents=True)
    new_dir.mkdir(parents=True)

    old_jpg = old_dir / "first_layer.jpg"
    old_txt = old_dir / "notes.txt"
    old_tmp = old_dir / "mid.jpg.tmp"
    new_jpg = new_dir / "end.jpg"

    for p, content in (
        (old_jpg, JPEG_BYTES),
        (old_txt, b"keep-me"),
        (old_tmp, b"temp-keep"),
        (new_jpg, JPEG_BYTES),
    ):
        p.write_bytes(content)

    old_ts = (now - timedelta(days=400)).timestamp()
    new_ts = (now - timedelta(days=10)).timestamp()
    os.utime(old_jpg, (old_ts, old_ts))
    os.utime(old_txt, (old_ts, old_ts))
    os.utime(old_tmp, (old_ts, old_ts))
    os.utime(new_jpg, (new_ts, new_ts))

    db.record_job_snapshot(
        "job-old",
        "first_layer",
        (now - timedelta(days=400)).isoformat(),
        path="job-old/first_layer.jpg",
        sha256="aa" * 32,
        byte_count=len(JPEG_BYTES),
        status="ok",
    )
    db.record_job_snapshot(
        "job-new",
        "end",
        (now - timedelta(days=10)).isoformat(),
        path="job-new/end.jpg",
        sha256="bb" * 32,
        byte_count=len(JPEG_BYTES),
        status="ok",
    )

    result = snapshots.cleanup_expired_snapshots(snap_dir, retention_days=365, now=now)
    assert result["deleted"] == 1
    assert result["skipped_non_jpg"] == 2
    assert result["errors"] == 0
    assert not old_jpg.exists()
    assert old_txt.exists()
    assert old_tmp.exists()
    assert new_jpg.exists()

    (old_row,) = db.list_snapshots_for_job("job-old")
    assert old_row["status"] == "deleted"
    assert old_row["path"] is None
    assert old_row["sha256"] == "aa" * 32
    assert old_row["bytes"] == len(JPEG_BYTES)

    (new_row,) = db.list_snapshots_for_job("job-new")
    assert new_row["status"] == "ok"
    assert new_row["path"] == "job-new/end.jpg"


def test_retention_never_follows_symlinks_outside_snapshot_dir(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=400)).timestamp()

    snap_dir = tmp_path / "snapshots"
    inside_dir = snap_dir / "job-sym"
    inside_dir.mkdir(parents=True)

    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_file = outside_dir / "victim.jpg"
    outside_file.write_bytes(JPEG_BYTES)
    os.utime(outside_file, (old_ts, old_ts))

    outside_subdir = outside_dir / "nested"
    outside_subdir.mkdir()
    outside_nested_file = outside_subdir / "end.jpg"
    outside_nested_file.write_bytes(JPEG_BYTES)
    os.utime(outside_nested_file, (old_ts, old_ts))

    file_link = inside_dir / "first_layer.jpg"
    dir_link = snap_dir / "job-dir-link"
    try:
        os.symlink(outside_file, file_link)
        os.symlink(outside_subdir, dir_link)
    except OSError as exc:
        pytest.skip(f"symlinks unsupported on this filesystem: {exc}")

    result = snapshots.cleanup_expired_snapshots(snap_dir, retention_days=365, now=now)
    assert result["deleted"] == 0
    assert result["skipped_symlinks"] >= 2
    assert outside_file.exists()
    assert outside_nested_file.exists()
    assert file_link.is_symlink()
    assert dir_link.is_symlink()


def test_retention_ignores_symlinked_snapshot_root(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=400)).timestamp()
    real_dir = tmp_path / "real_snaps"
    (real_dir / "job-1").mkdir(parents=True)
    target = real_dir / "job-1" / "end.jpg"
    target.write_bytes(JPEG_BYTES)
    os.utime(target, (old_ts, old_ts))

    root_link = tmp_path / "snap_link"
    try:
        os.symlink(real_dir, root_link)
    except OSError as exc:
        pytest.skip(f"symlinks unsupported on this filesystem: {exc}")

    result = snapshots.cleanup_expired_snapshots(root_link, retention_days=365, now=now)
    assert result["deleted"] == 0
    assert target.exists()


# ---------------------------------------------------------------------------
# Phase 2: self_check snapshots (refinement C)
# ---------------------------------------------------------------------------


def test_self_check_snapshots_disabled_is_info_no_exit_effect(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    conn = self_check.connect_readonly(tmp_db)
    try:
        status, reason = self_check.check_snapshots(
            conn, {}, db_path=tmp_db, inbox_dir=inbox, now=now
        )
    finally:
        conn.close()
    assert status == "INFO"
    assert reason == "disabled"


@pytest.mark.parametrize(
    "ok_count,failed_count,expected_status",
    [
        (0, 0, "PASS"),
        (0, 2, "PASS"),  # < 3 attempts -> never WARN
        (3, 1, "PASS"),  # 25% failed -> NOT > 25%
        (2, 2, "WARN"),  # 50% failed and >= 3 attempts -> WARN
        (0, 3, "WARN"),  # zero ok and >= 3 attempts -> WARN
    ],
)
def test_self_check_snapshots_pass_and_warn_thresholds(
    tmp_db, tmp_path, ok_count, failed_count, expected_status
):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    inbox = tmp_path / "inbox"
    inbox.mkdir()

    # Seed old rows (>24h ago) and a deleted row — none should count toward last_24h.
    db.record_job_snapshot(
        "old-fail", "end", (now - timedelta(hours=30)).isoformat(), status="failed", error="old"
    )
    db.record_job_snapshot(
        "old-del", "end", (now - timedelta(hours=1)).isoformat(), status="deleted"
    )
    for i in range(ok_count):
        db.record_job_snapshot(
            f"ok-{i}", "end", (now - timedelta(hours=1)).isoformat(), status="ok"
        )
    for i in range(failed_count):
        db.record_job_snapshot(
            f"fail-{i}", "end", (now - timedelta(hours=1)).isoformat(), status="failed", error="err"
        )

    cfg = {"snapshots": {"enabled": True, "dir": str(snap_dir)}}
    conn = self_check.connect_readonly(tmp_db)
    try:
        status, reason = self_check.check_snapshots(
            conn, cfg, db_path=tmp_db, inbox_dir=inbox, now=now
        )
    finally:
        conn.close()
    assert status == expected_status
    assert f"ok={ok_count}" in reason
    assert f"failed={failed_count}" in reason


def test_self_check_snapshots_fail_conditions(tmp_db, tmp_path, monkeypatch):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()

    conn = self_check.connect_readonly(tmp_db)
    try:
        status, _ = self_check.check_snapshots(
            conn,
            {"snapshots": {"enabled": True, "dir": str(inbox / "snapshots")}},
            db_path=tmp_db,
            inbox_dir=inbox,
            now=now,
        )
        assert status == "FAIL"

        monkeypatch.setattr(os, "access", lambda _path, _mode: False)
        status, reason = self_check.check_snapshots(
            conn,
            {"snapshots": {"enabled": True, "dir": str(snap_dir)}},
            db_path=tmp_db,
            inbox_dir=inbox,
            now=now,
        )
        assert status == "FAIL"
        assert "dir_writable=no" in reason
    finally:
        conn.close()

    monkeypatch.undo()
    link_dir = tmp_path / "snap_symlink"
    try:
        os.symlink(snap_dir, link_dir)
    except OSError as exc:
        pytest.skip(f"symlinks unsupported on this filesystem: {exc}")
    conn = self_check.connect_readonly(tmp_db)
    try:
        status, reason = self_check.check_snapshots(
            conn,
            {"snapshots": {"enabled": True, "dir": str(link_dir)}},
            db_path=tmp_db,
            inbox_dir=inbox,
            now=now,
        )
        assert status == "FAIL"
        assert "symlink" in reason
    finally:
        conn.close()

    # Missing job_snapshots table
    bare_db = tmp_path / "bare.db"
    bc = sqlite3.connect(bare_db)
    bc.execute("CREATE TABLE print_jobs (job_id TEXT PRIMARY KEY)")
    bc.commit()
    bc.close()
    conn = self_check.connect_readonly(bare_db)
    try:
        status, reason = self_check.check_snapshots(
            conn,
            {"snapshots": {"enabled": True, "dir": str(snap_dir)}},
            db_path=bare_db,
            inbox_dir=inbox,
            now=now,
        )
        assert status == "FAIL"
        assert "missing" in reason
    finally:
        conn.close()


def test_self_check_snapshots_read_only_and_redacts_secrets(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    log_path = tmp_path / "makerlab.log"
    log_path.write_text("", encoding="utf-8")
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        json.dumps(
            {
                "printers": [
                    {
                        "name": "Printer 1",
                        "ip": "192.168.50.10",
                        "serial": "00M00A123456789",
                        "access_code": "TOP_SECRET_ACCESS",
                    }
                ],
                "web": {
                    "blob_token": "vercel_blob_rw_FAKE_TOKEN_999",
                    "webhook_secret": "webhook-secret-999",
                    "inbox_dir": str(inbox),
                },
                "snapshots": {"enabled": True, "dir": str(snap_dir)},
            }
        ),
        encoding="utf-8",
    )
    before_db = tmp_db.read_bytes()
    lines, _code = self_check.run_checks(
        db_path=tmp_db, log_path=log_path, config_path=cfg_path, inbox_dir=inbox, now=now
    )
    assert tmp_db.read_bytes() == before_db
    assert list(snap_dir.iterdir()) == []
    text = "\n".join(lines)
    assert "PASS snapshots: enabled=true; dir_writable=yes; last_24h ok=0 failed=0" in text
    assert lines[-1] == "secrets check: PASS"
    for leaked in ("TOP_SECRET_ACCESS", "192.168.50.10", "00M00A123456789", str(snap_dir)):
        assert leaked not in text


# ---------------------------------------------------------------------------
# LOW-9: unmatched PAUSE/PAUSED startup -> RUNNING -> FINISH
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("paused_state", ["PAUSE", "PAUSED"])
def test_unmatched_paused_baseline_then_running_then_finish(tmp_db, tmp_path, paused_state):
    """LOW-9: unmatched PAUSE/PAUSED startup, then RUNNING -> FINISH creates 1 job + mid/end snapshots."""
    serial = f"SER_LOW9_{paused_state}"
    worker = make_worker(tmp_path, lambda **_: JPEG_BYTES)
    try:
        fresh, q = make_monitor(worker, serial=serial)
        feed(fresh, gcode_state=paused_state, subtask_name="unmatched.gcode.3mf", layer_num=10, mc_percent=20)
        assert fresh._current_job_id is None

        feed(fresh, gcode_state="RUNNING", subtask_name="unmatched.gcode.3mf", layer_num=12, mc_percent=55)
        jid = fresh._current_job_id
        assert jid is not None
        assert worker.wait_idle(timeout=2.0)

        feed(fresh, gcode_state="FINISH", layer_num=40, mc_percent=100)
        assert worker.wait_idle(timeout=2.0)

        (evt,) = drain_events(q)
        assert evt.job_id == jid
        assert evt.final_state == "FINISH"

        with db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM print_jobs WHERE printer_serial = ?", (serial,)
            ).fetchall()
        assert len(rows) == 1
        assert rows[0]["job_id"] == jid
        assert rows[0]["final_state"] == "FINISH"

        snaps = db.list_snapshots_for_job(jid)
        assert [(s["trigger"], s["status"]) for s in snaps] == [("mid", "ok"), ("end", "ok")]
    finally:
        worker.stop()


# ---------------------------------------------------------------------------
# MED-4: Dedicated subfolder validation (loader, self_check, retention)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "case,expected_ok",
    [
        ("dot", False),
        ("dotdot", False),
        ("escape", False),
        ("repo_root", False),
        ("inbox_same", False),
        ("inbox_inside", False),
        ("inbox_parent", False),
        ("valid", True),
    ],
)
def test_med4_snapshot_dir_validation_loader_and_self_check(tmp_db, tmp_path, case, expected_ok):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    db_file = tmp_path / "test_dataset.db"
    db_file.write_bytes(tmp_db.read_bytes())

    dir_map = {
        "dot": ".",
        "dotdot": "..",
        "escape": "../escape",
        "repo_root": str(repo_root),
        "inbox_same": str(inbox),
        "inbox_inside": str(inbox / "snapshots"),
        "inbox_parent": str(tmp_path / "parent_of_inbox"),
        "valid": "snapshots",
    }
    if case == "inbox_parent":
        inbox = tmp_path / "parent_of_inbox" / "inbox"
        inbox.mkdir(parents=True)
        (tmp_path / "parent_of_inbox").mkdir(exist_ok=True)
    if case == "valid":
        (tmp_path / "snapshots").mkdir(exist_ok=True)

    full_cfg = {"snapshots": {"enabled": True, "dir": dir_map[case]}}
    loaded = snapshots.load_snapshot_config(
        full_cfg, db_path=db_file, inbox_dir=inbox, repo_root=repo_root
    )
    assert loaded.enabled is expected_ok

    # Verify self_check matches loader for the same rules.
    if case == "repo_root":
        # self_check uses default _REPO_ROOT; check against repo_root directly via validate_snapshot_dir.
        assert (
            snapshots.validate_snapshot_dir(
                repo_root, db_path=db_file, inbox_dir=inbox, repo_root=repo_root
            )
            is not None
        )
    else:
        conn = self_check.connect_readonly(tmp_db)
        try:
            status, _reason = self_check.check_snapshots(
                conn, full_cfg, db_path=db_file, inbox_dir=inbox, now=now
            )
        finally:
            conn.close()
        assert (status == "PASS") is expected_ok
        if not expected_ok:
            assert status == "FAIL"


def test_med4_retention_with_invalid_dir_deletes_nothing(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=400)).timestamp()

    escape_dir = tmp_path.parent / f"escape_{tmp_path.name}"
    escape_dir.mkdir(exist_ok=True)
    try:
        escape_jpg = escape_dir / "keep.jpg"
        escape_jpg.write_bytes(JPEG_BYTES)
        os.utime(escape_jpg, (old_ts, old_ts))

        db_root_jpg = tmp_path / "keep_root.jpg"
        db_root_jpg.write_bytes(JPEG_BYTES)
        os.utime(db_root_jpg, (old_ts, old_ts))

        inbox = tmp_path / "inbox"
        inbox.mkdir()
        inbox_jpg = inbox / "keep_inbox.jpg"
        inbox_jpg.write_bytes(JPEG_BYTES)
        os.utime(inbox_jpg, (old_ts, old_ts))

        for bad_dir in (tmp_path, escape_dir, inbox):
            res = snapshots.cleanup_expired_snapshots(
                bad_dir, 365, now=now, db_path=tmp_db, inbox_dir=inbox
            )
            assert res["deleted"] == 0

        assert db_root_jpg.exists()
        assert escape_jpg.exists()
        assert inbox_jpg.exists()
    finally:
        for p in (escape_dir / "keep.jpg", escape_dir):
            if p.is_file():
                p.unlink(missing_ok=True)
            elif p.is_dir():
                try:
                    p.rmdir()
                except OSError:
                    pass


# ---------------------------------------------------------------------------
# MED-5: Reconcile status='ok' rows whose files are missing
# ---------------------------------------------------------------------------


def test_med5_retention_reconciles_ok_rows_with_missing_files(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_dir = tmp_path / "snapshots"
    (snap_dir / "job-present").mkdir(parents=True)
    present_jpg = snap_dir / "job-present" / "end.jpg"
    present_jpg.write_bytes(JPEG_BYTES)
    fresh_ts = (now - timedelta(days=2)).timestamp()
    os.utime(present_jpg, (fresh_ts, fresh_ts))

    db.record_job_snapshot(
        "job-missing",
        "first_layer",
        (now - timedelta(days=10)).isoformat(),
        path="job-missing/first_layer.jpg",
        sha256="11" * 32,
        byte_count=12,
        status="ok",
    )
    db.record_job_snapshot(
        "job-present",
        "end",
        (now - timedelta(days=2)).isoformat(),
        path="job-present/end.jpg",
        sha256="22" * 32,
        byte_count=len(JPEG_BYTES),
        status="ok",
    )

    res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    assert res["reconciled"] == 1
    assert res["errors"] == 0

    (missing_row,) = db.list_snapshots_for_job("job-missing")
    assert missing_row["status"] == "deleted"
    assert missing_row["path"] is None
    assert missing_row["sha256"] == "11" * 32

    (present_row,) = db.list_snapshots_for_job("job-present")
    assert present_row["status"] == "ok"
    assert present_row["path"] == "job-present/end.jpg"


def test_med5_retention_repairs_row_after_db_mark_failure(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_dir = tmp_path / "snapshots"
    job_dir = snap_dir / "job-retry"
    job_dir.mkdir(parents=True)
    old_jpg = job_dir / "mid.jpg"
    old_jpg.write_bytes(JPEG_BYTES)
    old_ts = (now - timedelta(days=400)).timestamp()
    os.utime(old_jpg, (old_ts, old_ts))

    db.record_job_snapshot(
        "job-retry",
        "mid",
        (now - timedelta(days=400)).isoformat(),
        path="job-retry/mid.jpg",
        sha256="33" * 32,
        byte_count=len(JPEG_BYTES),
        status="ok",
    )

    def failing_mark(_job_id: str, _trigger: str) -> None:
        raise RuntimeError("transient db lock")

    first = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now, db_mark=failing_mark)
    assert first["deleted"] == 1
    assert first["errors"] >= 1
    assert not old_jpg.exists()
    (still_ok,) = db.list_snapshots_for_job("job-retry")
    assert still_ok["status"] == "ok"

    # Second cleanup with working DB mark must reconcile the missing-file ok row.
    second = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    assert second["reconciled"] == 1
    assert second["errors"] == 0
    (fixed,) = db.list_snapshots_for_job("job-retry")
    assert fixed["status"] == "deleted"
    assert fixed["path"] is None


# ---------------------------------------------------------------------------
# LOW-10: Dedicated test per symlink guard
# ---------------------------------------------------------------------------


def test_low10_guard_followlinks_false_skips_symlinked_dir(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=400)).timestamp()
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    outside_jpg = outside / "end.jpg"
    outside_jpg.write_bytes(JPEG_BYTES)
    os.utime(outside_jpg, (old_ts, old_ts))

    dir_link = snap_dir / "job-dir-link"
    try:
        os.symlink(outside, dir_link)
    except OSError as exc:
        pytest.skip(f"symlinks unsupported on this filesystem: {exc}")

    res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    assert res["deleted"] == 0
    assert res["skipped_symlinks"] >= 1
    assert outside_jpg.exists()


def test_low10_guard_inside_dir_check_blocks_escape(tmp_db, tmp_path, monkeypatch):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=400)).timestamp()
    snap_dir = tmp_path / "snapshots"
    job_dir = snap_dir / "job-esc"
    job_dir.mkdir(parents=True)
    candidate = job_dir / "end.jpg"
    candidate.write_bytes(JPEG_BYTES)
    os.utime(candidate, (old_ts, old_ts))

    outside_target = tmp_path / "outside_target.jpg"
    outside_target.write_bytes(JPEG_BYTES)
    real_resolve = Path.resolve

    def fake_resolve(self: Path, strict: bool = False) -> Path:
        if self == candidate:
            return outside_target
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", fake_resolve)
    res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    assert res["deleted"] == 0
    assert res["skipped_symlinks"] >= 1
    assert candidate.exists()
    assert outside_target.exists()


def test_low10_guard_symlinked_file_skip_inside_root(tmp_db, tmp_path):
    """Symlink pointing to a file INSIDE snapshot_dir kills a missing islink(fpath) mutant."""
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=400)).timestamp()
    snap_dir = tmp_path / "snapshots"
    target_dir = snap_dir / "job-real"
    link_dir = snap_dir / "job-link"
    target_dir.mkdir(parents=True)
    link_dir.mkdir(parents=True)

    target_jpg = target_dir / "end.jpg"
    target_jpg.write_bytes(JPEG_BYTES)
    fresh_ts = (now - timedelta(days=2)).timestamp()
    os.utime(target_jpg, (fresh_ts, fresh_ts))

    file_link = link_dir / "first_layer.jpg"
    try:
        os.symlink(target_jpg, file_link)
        os.utime(file_link, (old_ts, old_ts), follow_symlinks=False)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlink mtime unsupported on this filesystem: {exc}")

    # Removing islink(fpath) would unlink file_link even with is_relative_to(root) intact.
    res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    assert res["skipped_symlinks"] >= 1
    assert file_link.is_symlink()
    assert target_jpg.exists()


# ---------------------------------------------------------------------------
# LOW-11: Once-per-24h cleanup gate
# ---------------------------------------------------------------------------


def test_low11_heartbeat_cleanup_runs_at_most_once_per_24h(tmp_db, tmp_path, monkeypatch):
    t = [1000.0]
    cleanups: list[snapshots.SnapshotConfig] = []
    monkeypatch.setattr(main, "_run_unresolved_sweep", lambda *_args, **_kwargs: None)

    cfg = snapshots.SnapshotConfig(enabled=True, dir=tmp_path / "snapshots", retention_days=365)
    beat = main._make_heartbeat(
        [],
        snapshot_cfg=cfg,
        clock=lambda: t[0],
        cleanup_fn=cleanups.append,
    )

    t[0] = 1000.0 + 3600.0  # +1h
    beat()
    assert len(cleanups) == 0

    t[0] = 1000.0 + 86399.0  # +23h59m59s
    beat()
    assert len(cleanups) == 0

    t[0] = 1000.0 + 86400.0  # +24h
    beat()
    assert len(cleanups) == 1

    t[0] = 1000.0 + 90000.0  # +25h
    beat()
    assert len(cleanups) == 1

    t[0] = 1000.0 + 172800.0  # +48h
    beat()
    assert len(cleanups) == 2


# ---------------------------------------------------------------------------
# LOW-13: Expired 'failed' rows never flip to 'deleted'
# ---------------------------------------------------------------------------


def test_low13_expired_failed_row_not_flipped_to_deleted(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()

    db.record_job_snapshot(
        "job-fail-old",
        "end",
        (now - timedelta(days=500)).isoformat(),
        path=None,
        sha256=None,
        byte_count=None,
        status="failed",
        error="camera_returned_none",
    )

    res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    assert res["reconciled"] == 0
    assert res["deleted"] == 0

    (row,) = db.list_snapshots_for_job("job-fail-old")
    assert row["status"] == "failed"
    assert row["error"] == "camera_returned_none"

    assert db.mark_snapshot_deleted("job-fail-old", "end") is False
    (row_after,) = db.list_snapshots_for_job("job-fail-old")
    assert row_after["status"] == "failed"


# ---------------------------------------------------------------------------
# MED-6: Unreadable/non-directory paths must never mark ok rows deleted
# ---------------------------------------------------------------------------


def _skip_if_chmod_ineffective() -> None:
    if sys.platform == "win32":
        pytest.skip("POSIX chmod modes do not apply on Windows")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root bypasses POSIX permission bits")


def test_med6_reconcile_root_mode_000_leaves_ok_rows_intact(tmp_db, tmp_path):
    _skip_if_chmod_ineffective()
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_dir = tmp_path / "snapshots"
    job_dir = snap_dir / "job-perm000"
    job_dir.mkdir(parents=True)
    jpg = job_dir / "end.jpg"
    jpg.write_bytes(JPEG_BYTES)
    db.record_job_snapshot(
        "job-perm000", "end", now.isoformat(), path="job-perm000/end.jpg",
        sha256="aa" * 32, byte_count=len(JPEG_BYTES), status="ok",
    )

    os.chmod(snap_dir, 0o000)
    try:
        res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    finally:
        os.chmod(snap_dir, 0o755)

    assert res["deleted"] == 0
    assert res["reconciled"] == 0
    assert res["errors"] >= 1
    assert jpg.exists()
    (row,) = db.list_snapshots_for_job("job-perm000")
    assert row["status"] == "ok"
    assert row["path"] == "job-perm000/end.jpg"


def test_med6_reconcile_root_mode_444_leaves_ok_rows_intact(tmp_db, tmp_path):
    _skip_if_chmod_ineffective()
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_dir = tmp_path / "snapshots"
    job_dir = snap_dir / "job-perm444"
    job_dir.mkdir(parents=True)
    jpg = job_dir / "end.jpg"
    jpg.write_bytes(JPEG_BYTES)
    db.record_job_snapshot(
        "job-perm444", "end", now.isoformat(), path="job-perm444/end.jpg",
        sha256="bb" * 32, byte_count=len(JPEG_BYTES), status="ok",
    )

    os.chmod(snap_dir, 0o444)
    try:
        res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    finally:
        os.chmod(snap_dir, 0o755)

    assert res["deleted"] == 0
    assert res["reconciled"] == 0
    assert res["errors"] >= 1
    assert jpg.exists()
    (row,) = db.list_snapshots_for_job("job-perm444")
    assert row["status"] == "ok"
    assert row["path"] == "job-perm444/end.jpg"


def test_med6_reconcile_job_subdir_mode_000_leaves_ok_rows_intact(tmp_db, tmp_path):
    _skip_if_chmod_ineffective()
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_dir = tmp_path / "snapshots"
    job_dir = snap_dir / "job-sub000"
    job_dir.mkdir(parents=True)
    jpg = job_dir / "mid.jpg"
    jpg.write_bytes(JPEG_BYTES)
    db.record_job_snapshot(
        "job-sub000", "mid", now.isoformat(), path="job-sub000/mid.jpg",
        sha256="cc" * 32, byte_count=len(JPEG_BYTES), status="ok",
    )

    os.chmod(job_dir, 0o000)
    try:
        res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    finally:
        os.chmod(job_dir, 0o755)

    assert res["deleted"] == 0
    assert res["reconciled"] == 0
    assert res["errors"] >= 1
    assert jpg.exists()
    (row,) = db.list_snapshots_for_job("job-sub000")
    assert row["status"] == "ok"
    assert row["path"] == "job-sub000/mid.jpg"


def test_med6_reconcile_root_is_regular_file_leaves_ok_rows_intact(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_file = tmp_path / "snapshots"
    snap_file.write_bytes(b"not a directory")
    db.record_job_snapshot(
        "job-regfile", "end", now.isoformat(), path="job-regfile/end.jpg",
        sha256="dd" * 32, byte_count=len(JPEG_BYTES), status="ok",
    )

    res = snapshots.cleanup_expired_snapshots(snap_file, 365, now=now)
    assert res["deleted"] == 0
    assert res["reconciled"] == 0
    assert res["errors"] == 0
    assert snap_file.is_file()
    (row,) = db.list_snapshots_for_job("job-regfile")
    assert row["status"] == "ok"
    assert row["path"] == "job-regfile/end.jpg"


# ---------------------------------------------------------------------------
# LOW-15: Cleanup never descends into a symlinked subdir
# ---------------------------------------------------------------------------


def test_low15_cleanup_never_descends_into_symlinked_subdir(tmp_db, tmp_path, monkeypatch):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(days=400)).timestamp()
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    outside = tmp_path / "outside_linked"
    outside.mkdir()
    victim = outside / "end.jpg"
    victim.write_bytes(JPEG_BYTES)
    os.utime(victim, (old_ts, old_ts))

    link_dir = snap_dir / "linked_job"
    try:
        os.symlink(outside, link_dir)
    except OSError as exc:
        pytest.skip(f"symlinks unsupported on this filesystem: {exc}")

    visited: list[Path] = []
    real_walk = os.walk

    def spying_walk(top, *args, **kwargs):
        for dirpath, dirnames, filenames in real_walk(top, *args, **kwargs):
            visited.append(Path(dirpath))
            yield dirpath, dirnames, filenames

    monkeypatch.setattr(os, "walk", spying_walk)
    res = snapshots.cleanup_expired_snapshots(snap_dir, 365, now=now)
    assert res["deleted"] == 0
    assert res["skipped_symlinks"] >= 1
    assert link_dir not in visited
    assert outside not in visited
    assert victim.exists()


# ---------------------------------------------------------------------------
# LOW-18: Direct _reconcile_missing_ok_rows guard on regular file root
# ---------------------------------------------------------------------------


def test_low18_reconcile_direct_root_is_regular_file_leaves_ok_rows_intact(tmp_db, tmp_path):
    now = datetime(2026, 12, 25, 18, 0, 0, tzinfo=timezone.utc)
    snap_file = tmp_path / "snapshots"
    snap_file.write_bytes(b"not a directory")
    db.record_job_snapshot(
        "job-low18",
        "end",
        now.isoformat(),
        path="job-low18/end.jpg",
        sha256="ee" * 32,
        byte_count=len(JPEG_BYTES),
        status="ok",
    )

    reconciled, errors = snapshots._reconcile_missing_ok_rows(snap_file, db.mark_snapshot_deleted)
    assert (reconciled, errors) == (0, 0)
    (row,) = db.list_snapshots_for_job("job-low18")
    assert row["status"] == "ok"
    assert row["path"] == "job-low18/end.jpg"
