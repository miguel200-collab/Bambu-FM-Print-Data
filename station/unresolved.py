"""Classify open print jobs that never reached FINISH, FAILED, or CANCELED.

The sweep writes unresolved_reason only. It never writes final_state.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, Optional

import database as db
from station.matching import parse_ts

DEFAULT_UNRESOLVED_AFTER_S = 24 * 3600
DEFAULT_MQTT_GAP_S = 10 * 60
ACTIVE_STATES = frozenset({"PREPARE", "RUNNING", "PAUSE"})
IDLE_STATES = frozenset({"IDLE", "FINISH", "FAILED"})

REASON_PRINTER_RESET = "printer_reset_or_new_job"
REASON_STATION_OFFLINE = "station_offline"
REASON_PRINTER_UNREACHABLE = "printer_unreachable"
REASON_MQTT_GAP = "mqtt_gap"
REASON_UNKNOWN = "unknown"

REASONS = (
    REASON_PRINTER_RESET,
    REASON_STATION_OFFLINE,
    REASON_PRINTER_UNREACHABLE,
    REASON_MQTT_GAP,
    REASON_UNKNOWN,
)


def _aware(ts: Optional[datetime]) -> Optional[datetime]:
    if ts is None:
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts


def _text(value: object) -> Optional[str]:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _state(snapshot: Optional[Mapping[str, Any]]) -> Optional[str]:
    if snapshot is None:
        return None
    raw = snapshot.get("state") or snapshot.get("last_gcode_state")
    text = _text(raw)
    return text.upper() if text else None


def _subtask(snapshot: Optional[Mapping[str, Any]]) -> Optional[str]:
    if snapshot is None:
        return None
    return _text(snapshot.get("subtask_name") or snapshot.get("last_subtask_name"))


def _percent(snapshot: Optional[Mapping[str, Any]]) -> Optional[int]:
    if snapshot is None:
        return None
    raw = snapshot.get("mc_percent")
    if raw is None:
        raw = snapshot.get("last_mc_percent")
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    return None


def _connected(snapshot: Optional[Mapping[str, Any]]) -> Optional[bool]:
    if snapshot is None or "connected" not in snapshot:
        return None
    value = snapshot.get("connected")
    if value is None:
        return None
    return bool(value)


def observation_ready(
    live: Optional[Mapping[str, Any]],
    link: Optional[Mapping[str, Any]],
    later_job: bool,
) -> bool:
    """False while a live monitor exists but has not reported a state yet."""
    if later_job:
        return True
    if live is None:
        return True
    if _state(live):
        return True
    if link is not None and _state(link):
        return True
    return False


def job_is_actively_printing(
    job: Mapping[str, Any],
    live: Optional[Mapping[str, Any]],
    link: Optional[Mapping[str, Any]],
    now: datetime,
    mqtt_gap_s: float,
) -> bool:
    """True when the printer still looks busy with this same job."""
    job_name = _text(job.get("subtask_name"))
    for snapshot, require_fresh in ((live, False), (link, True)):
        if _connected(snapshot) is False:
            continue
        state = _state(snapshot)
        if state not in ACTIVE_STATES:
            continue
        seen_name = _subtask(snapshot)
        if job_name and seen_name and job_name != seen_name:
            continue
        if require_fresh:
            last = _aware(parse_ts(snapshot.get("last_message_at") if snapshot else None))
            if last is None or (now - last).total_seconds() > mqtt_gap_s:
                continue
        return True
    return False


def _gap_covers_job(
    start: Optional[datetime],
    now: datetime,
    gaps: Sequence[tuple[datetime, datetime]],
) -> Optional[tuple[datetime, datetime]]:
    window_start = start or datetime.min.replace(tzinfo=timezone.utc)
    for gap_start, gap_end in gaps:
        if gap_end <= window_start or gap_start >= now:
            continue
        return gap_start, gap_end
    return None


def classify_unresolved(
    job: Mapping[str, Any],
    *,
    now: datetime,
    later_job: Optional[Mapping[str, Any]],
    gaps: Sequence[tuple[datetime, datetime]],
    link: Optional[Mapping[str, Any]],
    live: Optional[Mapping[str, Any]],
    mqtt_gap_s: float = DEFAULT_MQTT_GAP_S,
) -> tuple[str, str]:
    """Pick one detectable reason. unknown records the checks that failed."""
    checked: list[str] = []
    job_name = _text(job.get("subtask_name"))
    start = _aware(parse_ts(job.get("start_time") if isinstance(job.get("start_time"), str) else None))

    if later_job is not None:
        return (
            REASON_PRINTER_RESET,
            f"later job {later_job.get('job_id')} started {later_job.get('start_time')}",
        )
    checked.append("no later job on this printer")

    for label, snapshot in (("live", live), ("link", link)):
        state = _state(snapshot)
        seen_name = _subtask(snapshot)
        percent = _percent(snapshot)
        if state in IDLE_STATES:
            return REASON_PRINTER_RESET, f"{label} state {state} without a final message"
        if job_name and seen_name and job_name != seen_name:
            return REASON_PRINTER_RESET, f"{label} subtask {seen_name} differs from {job_name}"
        if percent == 0 and state not in ACTIVE_STATES:
            return REASON_PRINTER_RESET, f"{label} progress 0 without a final message"
    checked.append("printer did not report idle, 0, or a different subtask")

    gap = _gap_covers_job(start, now, gaps)
    if gap is not None:
        return (
            REASON_STATION_OFFLINE,
            f"station gap {gap[0].isoformat()} to {gap[1].isoformat()}",
        )
    checked.append("no station heartbeat gap covering the job")

    connected = _connected(live)
    if connected is None and link is not None and link.get("connected") is not None:
        connected = bool(link.get("connected"))
    last_error = _text(link.get("last_error") if link is not None else None)
    if connected is False or last_error:
        detail = "printer MQTT disconnected"
        if last_error:
            detail = f"{detail}: {last_error}"
        return REASON_PRINTER_UNREACHABLE, detail
    checked.append("printer MQTT was not recorded as disconnected")

    last_message = None
    if link is not None:
        last_message = _aware(parse_ts(link.get("last_message_at")))
    if last_message is not None and (now - last_message).total_seconds() > mqtt_gap_s:
        return (
            REASON_MQTT_GAP,
            f"last MQTT message {last_message.isoformat()} older than {int(mqtt_gap_s)}s",
        )
    if last_message is None:
        checked.append("no MQTT last-seen stamp")
    else:
        checked.append("MQTT messages arrived inside the gap window")

    return REASON_UNKNOWN, "; ".join(checked)


def _gap_pairs() -> list[tuple[datetime, datetime]]:
    pairs: list[tuple[datetime, datetime]] = []
    for row in db.list_station_gaps():
        start = _aware(parse_ts(row["gap_start"]))
        end = _aware(parse_ts(row["gap_end"]))
        if start is not None and end is not None:
            pairs.append((start, end))
    return pairs


def sweep_unresolved_jobs(
    *,
    now: Optional[datetime] = None,
    threshold_s: float = DEFAULT_UNRESOLVED_AFTER_S,
    live_by_serial: Optional[Mapping[str, Mapping[str, Any]]] = None,
    mqtt_gap_s: float = DEFAULT_MQTT_GAP_S,
) -> int:
    """Mark stale open jobs. Safe to rerun. Does not mark active prints."""
    now = _aware(now) or datetime.now(timezone.utc)
    live_by_serial = live_by_serial or {}
    gaps = _gap_pairs()
    marked = 0
    stamp = now.isoformat()
    for job in db.list_open_jobs():
        if job["unresolved_reason"]:
            continue
        start = _aware(parse_ts(job["start_time"]))
        if start is not None and (now - start).total_seconds() < threshold_s:
            continue
        job_map = {key: job[key] for key in job.keys()}
        serial = str(job_map["printer_serial"])
        live = live_by_serial.get(serial)
        link_row = db.get_printer_link(serial)
        link = dict(link_row) if link_row is not None else None
        later = db.later_job_on_printer(serial, job_map["start_time"], job_map["job_id"])
        later_map = dict(later) if later is not None else None
        if not observation_ready(live, link, later_map is not None):
            continue
        if job_is_actively_printing(job_map, live, link, now, mqtt_gap_s):
            continue
        reason, detail = classify_unresolved(
            job_map,
            now=now,
            later_job=later_map,
            gaps=gaps,
            link=link,
            live=live,
            mqtt_gap_s=mqtt_gap_s,
        )
        if db.mark_job_unresolved(str(job_map["job_id"]), reason, detail, stamp):
            marked += 1
    return marked


def live_snapshots(monitors: Sequence[Any]) -> dict[str, dict[str, Any]]:
    """Map printer serial to the current monitor snapshot."""
    out: dict[str, dict[str, Any]] = {}
    for monitor in monitors:
        snap = monitor.snapshot()
        serial = snap.get("serial") or getattr(monitor, "serial", None)
        if isinstance(serial, str) and serial:
            out[serial] = snap
    return out
