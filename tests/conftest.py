"""Shared pytest fixtures.

Every test that touches SQLite gets its own throw-away database: ``database.DB_PATH``
is redirected to a temp file, so tests can never touch the real print_dataset.db.
"""

from __future__ import annotations

import gc
import random
import sqlite3

import pytest

import database as db


def _sqlite_connection_is_open(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return False
    return True


@pytest.fixture(autouse=True)
def isolate_dataset(tmp_path, monkeypatch):
    """Point every test at a throw-away file, never the repo print_dataset.db."""
    path = tmp_path / "isolated.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(db, "_current_era", 1)
    monkeypatch.setattr(db, "_audit_rate", db.DEFAULT_AUDIT_RATE)
    monkeypatch.setattr(db, "_audit_rng", random.Random())
    return path


@pytest.fixture(autouse=True)
def no_leaked_sqlite_connections(monkeypatch):
    """Fail the test that leaves a sqlite3 connection open."""
    opened: list[sqlite3.Connection] = []
    real_connect = sqlite3.connect

    def tracking_connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", tracking_connect)
    yield
    gc.collect()
    leaked = [conn for conn in opened if _sqlite_connection_is_open(conn)]
    for conn in leaked:
        conn.close()
    assert leaked == [], f"{len(leaked)} sqlite connection(s) still open after the test"


@pytest.fixture
def tmp_db(tmp_path, monkeypatch, isolate_dataset):
    """A freshly initialised, isolated database. Yields its path."""
    path = tmp_path / "test_dataset.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    # Registering the attribute with monkeypatch means any db.set_current_era()
    # made inside a test is rolled back afterwards.
    monkeypatch.setattr(db, "_current_era", 1)
    monkeypatch.setattr(db, "_audit_rate", db.DEFAULT_AUDIT_RATE)
    monkeypatch.setattr(db, "_audit_rng", random.Random())
    db.init_db()
    return path


def make_job(
    job_id: str,
    subtask: str = "part",
    *,
    serial: str = "SERIAL_A",
    start: str = "2026-10-01T10:00:00+00:00",
    end: str | None = "2026-10-01T11:00:00+00:00",
    state: str | None = "FINISH",
    label: int | None = None,
    label_time: str | None = None,
    label_source: str = "popup",
    print_error: int | None = None,
    filament: str | None = "PLA",
) -> None:
    """Insert a (possibly ended, possibly labeled) job through the public db API."""
    db.create_job(
        job_id=job_id,
        printer_serial=serial,
        printer_ip="10.0.0.1",
        start_time=start,
        subtask_name=subtask,
        filament_type=filament,
    )
    if end and state:
        db.update_job_end(
            job_id=job_id, end_time=end, final_state=state, print_error=print_error,
        )
    if label is not None:
        db.write_label(job_id, label, label_time or "2026-10-01T12:00:00+00:00", label_source)
