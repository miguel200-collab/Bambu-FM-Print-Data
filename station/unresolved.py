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
DEFAULT_SWEEP_GRACE_S = 120.0
REATTACH_MAX_AGE_S = 48 * 3600
ACTIVE_STATES = frozenset({"PREPARE", "RUNNING", "PAUSE", "PAUSED"})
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

    last_error = _text(link.get("last_error") if link is not None else None)
    last_disconnect = None
    last_connect = None
    last_message_for_disconnect = None
    link_connected = None
    if link is not None:
        last_disconnect = _aware(parse_ts(link.get("last_disconnect_at")))
        last_connect = _aware(parse_ts(link.get("last_connect_at")))
        last_message_for_disconnect = _aware(parse_ts(link.get("last_message_at")))
        if link.get("connected") is not None:
            link_connected = bool(link.get("connected"))
    disconnected_after_connect = (
        link_connected is False
        and (last_connect is None or last_disconnect is None or last_disconnect >= last_connect)
    )
    disconnect_started = last_disconnect or last_message_for_disconnect
    disconnect_long_enough = (
        disconnected_after_connect
        and disconnect_started is not None
        and (now - disconnect_started).total_seconds() > mqtt_gap_s
    )
    if disconnect_long_enough:
        detail = "printer MQTT disconnected"
        if last_error:
            detail = f"{detail}: {last_error}"
        return REASON_PRINTER_UNREACHABLE, detail
    if disconnected_after_connect or last_error:
        checked.append("printer MQTT disconnect has not lasted longer than the gap window")
    else:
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


def _first_started_at() -> Optional[datetime]:
    row = db.get_station_runtime()
    if row is None:
        return None
    raw = None
    if "first_started_at" in row.keys() and row["first_started_at"]:
        raw = row["first_started_at"]
    elif row["started_at"]:
        raw = row["started_at"]
    return _aware(parse_ts(raw if isinstance(raw, str) else None))


def _recent_disconnect(
    link: Optional[Mapping[str, Any]],
    now: datetime,
    mqtt_gap_s: float,
) -> bool:
    if link is None:
        return False
    last_disconnect = _aware(parse_ts(link.get("last_disconnect_at")))
    if last_disconnect is None:
        return False
    return (now - last_disconnect).total_seconds() <= mqtt_gap_s


def _started_at() -> Optional[datetime]:
    row = db.get_station_runtime()
    if row is None or not row["started_at"]:
        return None
    raw = row["started_at"]
    return _aware(parse_ts(raw if isinstance(raw, str) else None))


def sweep_unresolved_jobs(
    *,
    now: Optional[datetime] = None,
    threshold_s: float = DEFAULT_UNRESOLVED_AFTER_S,
    live_by_serial: Optional[Mapping[str, Mapping[str, Any]]] = None,
    mqtt_gap_s: float = DEFAULT_MQTT_GAP_S,
    startup_at: Optional[datetime] = None,
    grace_s: float = DEFAULT_SWEEP_GRACE_S,
) -> int:
    """Mark stale open jobs. Safe to rerun. Does not mark active prints.

    Defers sweeping re-attachable open jobs (latest row on the printer and
    <= 48 h old) while a live monitor has not yet processed its first MQTT
    status message and the startup grace window has not expired.
    """
    now = _aware(now) or datetime.now(timezone.utc)
    live_by_serial = live_by_serial or {}
    gaps = _gap_pairs()
    first_started = _first_started_at()
    ref_start = _aware(startup_at) or _started_at()
    grace_active = grace_s > 0 and (
        ref_start is None or (now - ref_start).total_seconds() < grace_s
    )
    marked = 0
    stamp = now.isoformat()
    for job in db.list_open_jobs():
        job_map = {key: job[key] for key in job.keys()}
        serial = str(job_map["printer_serial"])
        live = live_by_serial.get(serial)
        link_row = db.get_printer_link(serial)
        link = dict(link_row) if link_row is not None else None
        if job_is_actively_printing(job_map, live, link, now, mqtt_gap_s):
            if job_map.get("unresolved_reason") and not _recent_disconnect(link, now, mqtt_gap_s):
                db.clear_job_unresolved(str(job_map["job_id"]))
            continue
        if job_map.get("unresolved_reason"):
            continue
        start = _aware(parse_ts(job_map["start_time"]))
        if start is not None and (now - start).total_seconds() < threshold_s:
            continue
        later = db.later_job_on_printer(serial, job_map["start_time"], job_map["job_id"])
        # Give re-attach first claim on a printer's latest <=48 h open job until
        # that printer reports its first status message (or startup grace expires).
        if (
            grace_active
            and live is not None
            and live.get("baselined") is False
            and later is None
            and start is not None
            and (now - start).total_seconds() <= REATTACH_MAX_AGE_S
        ):
            continue
        later_map = dict(later) if later is not None else None
        reason, detail = classify_unresolved(
            job_map,
            now=now,
            later_job=later_map,
            gaps=gaps,
            link=link,
            live=live,
            mqtt_gap_s=mqtt_gap_s,
        )
        if first_started is not None and start is not None and start < first_started:
            if not detail.startswith("backfill:"):
                detail = f"backfill:{detail}"
        if db.mark_job_unresolved(str(job_map["job_id"]), reason, detail, stamp):
            marked += 1
    return marked


def live_snapshots(monitors: Sequence[Any]) -> dict[str, dict[str, Any]]:
    """Map printer serial to the current monitor snapshot."""
    out: dict[str, dict[str, Any]] = {}
    for monitor in monitors:
        snap = dict(monitor.snapshot())
        if "baselined" not in snap and hasattr(monitor, "baselined"):
            snap["baselined"] = bool(monitor.baselined)
        serial = snap.get("serial") or getattr(monitor, "serial", None)
        if isinstance(serial, str) and serial:
            out[serial] = snap
    return out
