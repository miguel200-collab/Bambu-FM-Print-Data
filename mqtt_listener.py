"""
mqtt_listener.py — Per-printer MQTT monitor for the MakerLAB data engine.

Each PrinterMonitor instance:
  - Opens one TLS MQTT connection to a Bambu printer (port 8883, self-signed cert)
  - Runs the network loop in a background thread via loop_start()
  - Tracks gcode_state transitions and writes to the database
  - Pushes a PrintEndEvent onto the shared queue when a job ends
  - Reconnects automatically with exponential backoff if the printer goes offline

All database writes happen inside the MQTT callback thread; SQLite handles
concurrent access safely because each call opens its own connection.
"""

import json
import logging
import queue
import ssl
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Protocol, cast

import paho.mqtt.client as mqtt

import database as db
from station.snapshots import SnapshotConfig, SnapshotRequest, SnapshotWorker

log = logging.getLogger(__name__)

# States that mean "a print is actively in progress"
_ACTIVE_STATES = {"RUNNING", "PREPARE"}

# Paused-equivalent states (re-attachable on restart, resumable to RUNNING)
_PAUSED_STATES = {"PAUSE", "PAUSED"}

# States where Bambu mc_percent / mc_remaining_time apply to the current job
_PROGRESS_STATES = _ACTIVE_STATES | _PAUSED_STATES

# States that mean "the print job has ended"
_TERMINAL_STATES = {"FINISH", "FAILED"}

# Bambu tray_now: 254 = external / vt_tray, 255 = none loaded.
_EXTERNAL_TRAY_NOW = 254
_NO_TRAY_NOW = 255
_LINK_WRITE_INTERVAL_S = 30.0


class _CancellableTimer(Protocol):
    def start(self) -> None: ...
    def cancel(self) -> None: ...


@dataclass
class PrintEndEvent:
    """Dropped onto the shared queue when a print job completes or is aborted."""
    job_id: str
    printer_name: str
    subtask_name: Optional[str]
    final_state: str  # "FINISH", "FAILED", or "CANCELED"


class PrinterMonitor:
    """
    Manages a single MQTT connection to one Bambu printer.

    Parameters
    ----------
    hostname     : IP address of the printer (e.g. "192.168.1.101")
    serial       : Printer serial number (e.g. "01S00C123456789")
    access_code  : LAN access code shown on the printer screen
    name         : Human-readable label (e.g. "Printer 1 — Bambu X1C")
    event_queue  : Shared queue; PrintEndEvent objects are put here on job end
    """

    _PORT = 8883
    _KEEPALIVE = 60

    def __init__(
        self,
        hostname: str,
        serial: str,
        access_code: str,
        name: str,
        event_queue: queue.Queue,
        *,
        snapshot_worker: Optional[SnapshotWorker] = None,
        snapshot_config: Optional[SnapshotConfig] = None,
        timer_factory: Optional[Callable[[float, Callable[[], None]], _CancellableTimer]] = None,
    ) -> None:
        self._hostname = hostname
        self._serial = serial
        self._access_code = access_code
        self._name = name
        self._event_queue = event_queue
        self._snapshot_worker = snapshot_worker
        self._snapshot_config = (
            snapshot_config
            if snapshot_config is not None
            else (snapshot_worker.config if snapshot_worker is not None else SnapshotConfig())
        )
        self._timer_factory: Callable[[float, Callable[[], None]], _CancellableTimer] = (
            timer_factory if timer_factory is not None else _default_timer
        )

        # State-machine tracking (mutated only inside MQTT callbacks)
        self._last_state: Optional[str] = None
        self._current_job_id: Optional[str] = None
        # Whether we've recorded the printer's initial state. The first state we
        # see is just a baseline — we must NOT treat a pre-existing FINISH (left
        # over from a previous print) as a fresh completion and emit an end event.
        self._baselined: bool = False

        # Latest telemetry snapshot (updated on every incoming message)
        self._subtask_name: Optional[str] = None
        self._gcode_file: Optional[str] = None
        self._nozzle_temper: Optional[float] = None
        self._bed_temper: Optional[float] = None
        self._filament_type: Optional[str] = None
        self._print_error: Optional[int] = None
        self._mc_percent: Optional[int] = None
        self._mc_remaining_minutes: Optional[int] = None
        self._gcode_state: Optional[str] = None
        # Last progress / loaded filament seen while this job was active. Kept
        # after FINISH/FAILED/IDLE clears the live snapshot fields.
        self._job_mc_percent: Optional[int] = None
        self._end_report_mc_percent: Optional[int] = None
        self._layer_num: Optional[int] = None
        self._last_layer_num: Optional[int] = None
        self._job_layer_num: Optional[int] = None
        self._end_report_layer_num: Optional[int] = None
        self._total_layer_num: Optional[int] = None
        self._saw_layer_num: bool = False
        self._triggered_snapshots: set[str] = set()
        self._first_layer_timer: Optional[_CancellableTimer] = None
        self._loaded_filament_type: Optional[str] = None
        self._loaded_filament_reason: Optional[str] = None
        # Camera JPEG URL reported by the printer (from the ipcam topic).
        self._camera_url: Optional[str] = None

        # Guards telemetry reads/writes across the MQTT thread vs. the API
        # server thread that calls snapshot() / camera_url().
        self._lock = threading.Lock()
        self._last_link_write_mono = 0.0
        self._last_link_connected: Optional[bool] = None

        self._client = self._build_client()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Connect and start the background network loop."""
        log.info("[%s] Connecting to %s:%d …", self._name, self._hostname, self._PORT)
        self._client.connect_async(self._hostname, self._PORT, keepalive=self._KEEPALIVE)
        self._client.loop_start()

    def stop(self) -> None:
        """Gracefully stop the background loop and disconnect."""
        log.info("[%s] Stopping monitor.", self._name)
        self._cancel_first_layer_timer()
        self._client.loop_stop()
        self._client.disconnect()

    def is_connected(self) -> bool:
        """True if the MQTT client currently has a live connection to the printer."""
        return self._client.is_connected()

    @property
    def serial(self) -> str:
        return self._serial

    @property
    def name(self) -> str:
        return self._name

    @property
    def hostname(self) -> str:
        return self._hostname

    @property
    def baselined(self) -> bool:
        """True once the monitor has processed its first gcode_state report."""
        with self._lock:
            return self._baselined

    def snapshot(self) -> dict:
        """
        Thread-safe copy of the latest telemetry for the status API.

        Returns a plain dict so it can be JSON-serialised by the FastAPI server
        without holding the MQTT-thread lock during serialisation.
        """
        with self._lock:
            return {
                "name": self._name,
                "serial": self._serial,
                "ip": self._hostname,
                "connected": self._client.is_connected(),
                "state": self._gcode_state,
                "subtask_name": self._subtask_name,
                "gcode_file": self._gcode_file,
                "nozzle_temper": self._nozzle_temper,
                "bed_temper": self._bed_temper,
                "filament_type": self._filament_type,
                "camera_url": self._camera_url,
                "mc_percent": self._mc_percent,
                "mc_remaining_minutes": self._mc_remaining_minutes,
            }

    def camera_url(self) -> Optional[str]:
        """Latest camera JPEG URL reported by the printer, if any."""
        with self._lock:
            return self._camera_url

    def _record_link(self, **fields: object) -> None:
        now = time.monotonic()
        connected = fields.get("connected")
        connected_changed = (
            isinstance(connected, bool) and connected != self._last_link_connected
        )
        if (
            not connected_changed
            and self._last_link_write_mono
            and (now - self._last_link_write_mono) < _LINK_WRITE_INTERVAL_S
        ):
            return
        try:
            db.record_printer_link(self._serial, **fields)  # type: ignore[arg-type]
        except Exception as exc:  # noqa: BLE001 — link evidence must not stop MQTT
            log.warning("[%s] Printer link record failed: %s", self._name, exc)
            return
        self._last_link_write_mono = now
        if isinstance(connected, bool):
            self._last_link_connected = connected

    # ------------------------------------------------------------------
    # MQTT client construction
    # ------------------------------------------------------------------

    def _build_client(self) -> mqtt.Client:
        client_id = f"makerlab_{self._serial}"
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )

        # Bambu printers use a self-signed TLS cert — disable verification.
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        client.tls_set_context(ssl_ctx)

        client.username_pw_set("bblp", self._access_code)

        # Exponential back-off: 1 s → 2 s → 4 s … up to 60 s between retries.
        client.reconnect_delay_set(min_delay=1, max_delay=60)

        client.on_connect    = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message    = self._on_message

        return client

    # ------------------------------------------------------------------
    # MQTT callbacks (run in the paho background thread)
    # ------------------------------------------------------------------

    def _on_connect(self, client, userdata, connect_flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            log.error("[%s] Connection refused: %s", self._name, reason_code)
            self._record_link(connected=False, last_error="connect refused")
            return

        self._record_link(
            connected=True,
            last_connect_at=datetime.now(timezone.utc).isoformat(),
            last_error="",
        )
        topic = f"device/{self._serial}/report"
        client.subscribe(topic, qos=0)
        log.info("[%s] Connected. Subscribed to %s", self._name, topic)

        # Ask the printer for a full state dump so we pick up any in-progress print.
        self._request_pushall(client)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        self._record_link(
            connected=False,
            last_disconnect_at=datetime.now(timezone.utc).isoformat(),
            last_error="disconnect" if reason_code.is_failure else None,
        )
        if reason_code.is_failure:
            log.warning(
                "[%s] Unexpected disconnect (%s). Reconnecting with back-off…",
                self._name, reason_code,
            )
        else:
            log.info("[%s] Disconnected cleanly.", self._name)

    def _on_message(self, client, userdata, message) -> None:
        try:
            payload = json.loads(message.payload.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            log.debug("[%s] Unparseable message: %s", self._name, exc)
            return
        if not isinstance(payload, dict):
            # Valid JSON but not an object ([], null, "x", 1). Raising here would
            # propagate out of paho's callback and could stop this printer's
            # network loop, so drop it.
            log.debug("[%s] Ignoring non-object message.", self._name)
            return

        print_data = payload.get("print")
        if not isinstance(print_data, dict):
            # The ipcam topic (sibling of "print") carries the camera JPEG URL.
            ipcam = payload.get("ipcam")
            if isinstance(ipcam, dict):
                url = ipcam.get("ipcam_url")
                if url:
                    with self._lock:
                        self._camera_url = url
            return

        try:
            prev_layer, new_layer = self._update_telemetry(print_data)
        except Exception as exc:  # noqa: BLE001 — a bad report must not stop the MQTT loop
            log.warning("[%s] Ignoring printer telemetry after error: %s", self._name, exc)
            return

        self._record_link(
            last_message_at=datetime.now(timezone.utc).isoformat(),
            connected=True,
            last_gcode_state=print_data.get("gcode_state")
            if isinstance(print_data.get("gcode_state"), str)
            else None,
            last_subtask_name=print_data.get("subtask_name")
            if isinstance(print_data.get("subtask_name"), str) and print_data.get("subtask_name")
            else None,
            last_mc_percent=self._parse_mc_percent(print_data.get("mc_percent")),
        )

        new_state_raw = print_data.get("gcode_state")
        if not isinstance(new_state_raw, str) or not new_state_raw:
            self._evaluate_active_snapshot_triggers(prev_layer, new_layer)
            return
        new_state = new_state_raw

        with self._lock:
            self._gcode_state = new_state

        # First state seen for this printer: record a baseline. Only treat it as
        # a print start if the printer is already actively printing; an existing
        # FINISH/FAILED/IDLE is just leftover state and must not trigger an end event.
        if not self._baselined:
            self._baselined = True
            self._last_state = new_state
            if new_state in _PROGRESS_STATES:
                allow_create = new_state in _ACTIVE_STATES
                log.info("[%s] Baseline state %s — print already in progress.", self._name, new_state)
                self._on_print_start(is_baseline=True, allow_create=allow_create)
                if self._current_job_id is not None:
                    self._maybe_start_first_layer_timer(new_state)
                    self._evaluate_active_snapshot_triggers(prev_layer, new_layer)
            else:
                log.info("[%s] Baseline state %s — idle, no action.", self._name, new_state)
            return

        if new_state == self._last_state:
            self._evaluate_active_snapshot_triggers(prev_layer, new_layer)
            return

        log.info("[%s] State transition: %s → %s", self._name, self._last_state, new_state)
        self._handle_state_transition(new_state)
        self._last_state = new_state
        if self._current_job_id is not None and new_state in _PROGRESS_STATES:
            self._maybe_start_first_layer_timer(new_state)
            self._evaluate_active_snapshot_triggers(prev_layer, new_layer)

    # ------------------------------------------------------------------
    # State machine
    # ------------------------------------------------------------------

    def _handle_state_transition(self, new_state: str) -> None:
        entering_active = (
            new_state in _ACTIVE_STATES and self._last_state not in _ACTIVE_STATES
        )
        # PAUSE -> RUNNING resumes the SAME print. Without this, every pause
        # created a second job row and orphaned the first (never ended/labeled).
        # Only a job we are actually tracking can be resumed; RUNNING -> IDLE ->
        # RUNNING (no PAUSE) is still a new print.
        resuming = self._last_state in _PAUSED_STATES and self._current_job_id is not None
        if resuming and new_state in _ACTIVE_STATES:
            log.info("[%s] Print resumed after pause (job %s).", self._name, self._current_job_id)
        elif entering_active:
            self._on_print_start()

        elif new_state in _TERMINAL_STATES:
            if self._current_job_id:
                self._on_print_end(new_state)
            else:
                # Terminal state with no job we were tracking — this is leftover
                # state from before we observed a start, so ignore it (no end event).
                log.info(
                    "[%s] Terminal state %s with no tracked job — ignoring.", self._name, new_state
                )

        elif new_state == "IDLE" and self._current_job_id:
            # An aborted Bambu print returns to IDLE rather than FAILED.
            self._on_print_end("CANCELED")

    def _on_print_start(self, *, is_baseline: bool = False, allow_create: bool = True) -> None:
        self._cancel_first_layer_timer()
        reattached = None
        if is_baseline:
            try:
                reattached = db.find_reattachable_open_job(self._serial, self._subtask_name)
            except Exception as exc:  # noqa: BLE001 — fallback to new job row
                log.warning("[%s] Open job lookup failed on baseline: %s", self._name, exc)

        if reattached is not None:
            self._current_job_id = str(reattached["job_id"])
            try:
                existing_triggers = db.snapshot_triggers_for_job(self._current_job_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("[%s] Loading existing snapshot triggers failed: %s", self._name, exc)
                existing_triggers = set()
            with self._lock:
                self._triggered_snapshots = set(existing_triggers)
                self._job_mc_percent = self._mc_percent
                self._end_report_mc_percent = None
                self._job_layer_num = self._layer_num
                self._end_report_layer_num = None
                self._last_layer_num = self._layer_num
                self._saw_layer_num = self._layer_num is not None
            log.info(
                "[%s] Re-attached open job: %s  existing_snapshots=%d",
                self._name, self._current_job_id, len(existing_triggers),
            )
            return

        if not allow_create:
            log.info(
                "[%s] Paused baseline with no matching open job — tracking state only.",
                self._name,
            )
            return

        self._current_job_id = str(uuid.uuid4())
        self._print_error = None  # reset per-job error tracking
        # Telemetry for this start report already ran, so keep any progress and
        # loaded filament resolved from that message.
        with self._lock:
            self._triggered_snapshots = set()
            self._job_mc_percent = self._mc_percent
            self._end_report_mc_percent = None
            self._job_layer_num = self._layer_num
            self._end_report_layer_num = None
            self._last_layer_num = self._layer_num
            self._saw_layer_num = self._layer_num is not None
        now = datetime.now(timezone.utc).isoformat()
        log.info("[%s] Job started: %s  file=%s", self._name, self._current_job_id, self._subtask_name)

        db.create_job(
            job_id=self._current_job_id,
            printer_serial=self._serial,
            printer_ip=self._hostname,
            start_time=now,
            subtask_name=self._subtask_name,
            gcode_file=self._gcode_file,
            nozzle_temper=self._nozzle_temper,
            bed_temper=self._bed_temper,
            filament_type=self._filament_type,
        )
        try:
            db.link_job_gcode_archive(self._current_job_id)
        except Exception as exc:  # noqa: BLE001 — archive link must not drop the job row
            log.warning("[%s] G-code archive link failed at job start: %s", self._name, exc)
        try:
            db.fill_declared_job_fields(self._current_job_id)
        except Exception as exc:  # noqa: BLE001 — declared fields must not drop the job row
            log.warning("[%s] Declared job fields failed at job start: %s", self._name, exc)

    def _on_print_end(self, final_state: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        job_id = cast(str, self._current_job_id)
        self._cancel_first_layer_timer()
        with self._lock:
            progress = (
                self._end_report_mc_percent
                if self._end_report_mc_percent is not None
                else self._job_mc_percent
            )
            layer_at_end = (
                self._end_report_layer_num
                if self._end_report_layer_num is not None
                else self._job_layer_num
            )
            total_layers = self._total_layer_num
        # Capture the end snapshot immediately before any audit/archive work or
        # clearing live telemetry.
        self._enqueue_snapshot(
            job_id=job_id,
            trigger="end",
            layer_num=layer_at_end,
            mc_percent=progress,
            gcode_state=final_state,
            requested_at=now,
        )
        log.info("[%s] Job ended: %s  state=%s  file=%s", self._name, job_id, final_state, self._subtask_name)

        db.update_job_end(
            job_id=job_id,
            end_time=now,
            final_state=final_state,
            subtask_name=self._subtask_name,
            gcode_file=self._gcode_file,
            nozzle_temper=self._nozzle_temper,
            bed_temper=self._bed_temper,
            filament_type=self._filament_type,
            print_error=self._print_error,
        )
        actual_serial = self._serial if isinstance(self._serial, str) and self._serial else None
        actual_filament = self._loaded_filament_type
        log.info(
            "[%s] Job %s end actuals: progress=%s layer=%s/%s serial=%s filament=%s (%s)",
            self._name, job_id, progress, layer_at_end, total_layers, actual_serial, actual_filament,
            self._loaded_filament_reason or "no loaded tray resolved",
        )
        try:
            db.record_job_end_actuals(
                job_id,
                progress_pct_at_end=progress,
                actual_printer_serial=actual_serial,
                actual_filament_type=actual_filament,
                layer_num_at_end=layer_at_end,
                total_layer_num=total_layers,
            )
        except Exception as exc:  # noqa: BLE001 — actuals must not drop the end row
            log.warning("[%s] Recording job-end actuals failed: %s", self._name, exc)
        try:
            db.link_job_gcode_archive(job_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("[%s] G-code archive link failed at job end: %s", self._name, exc)
        try:
            db.fill_declared_job_fields(job_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("[%s] Declared job fields failed at job end: %s", self._name, exc)
        try:
            db.maybe_select_for_audit(job_id)
        except Exception as exc:  # noqa: BLE001 — audit pick must not drop the end row
            log.warning("[%s] Audit selection failed: %s", self._name, exc)

        self._event_queue.put(PrintEndEvent(
            job_id=job_id,
            printer_name=self._name,
            subtask_name=self._subtask_name,
            final_state=final_state,
        ))

        with self._lock:
            self._current_job_id = None
            self._job_mc_percent = None
            self._end_report_mc_percent = None
            self._layer_num = None
            self._last_layer_num = None
            self._job_layer_num = None
            self._end_report_layer_num = None
            self._total_layer_num = None
            self._saw_layer_num = False
            self._triggered_snapshots = set()
            self._loaded_filament_type = None
            self._loaded_filament_reason = None

    # ------------------------------------------------------------------
    # Snapshot triggers (non-blocking; work happens in SnapshotWorker)
    # ------------------------------------------------------------------

    def _snapshots_enabled(self) -> bool:
        return self._snapshot_worker is not None and self._snapshot_config.enabled

    def _cancel_first_layer_timer(self) -> None:
        with self._lock:
            timer = self._first_layer_timer
            self._first_layer_timer = None
        if timer is not None:
            timer.cancel()

    def _maybe_start_first_layer_timer(self, state: str) -> None:
        if not self._snapshots_enabled():
            return
        if state != "RUNNING":
            return
        with self._lock:
            job_id = self._current_job_id
            if (
                job_id is None
                or self._saw_layer_num
                or "first_layer" in self._triggered_snapshots
                or self._first_layer_timer is not None
            ):
                return
            delay_s = max(0.0, float(self._snapshot_config.fallback_first_layer_minutes) * 60.0)
            timer = self._timer_factory(delay_s, lambda: self._on_first_layer_fallback(job_id))
            self._first_layer_timer = timer
        timer.start()

    def _on_first_layer_fallback(self, expected_job_id: str) -> None:
        if not self._snapshots_enabled():
            return
        with self._lock:
            self._first_layer_timer = None
            if (
                self._current_job_id != expected_job_id
                or self._saw_layer_num
                or "first_layer" in self._triggered_snapshots
            ):
                return
            layer_num = self._job_layer_num
            mc_percent = self._job_mc_percent
            gcode_state = self._gcode_state
        self._enqueue_snapshot(
            job_id=expected_job_id,
            trigger="first_layer",
            layer_num=layer_num,
            mc_percent=mc_percent,
            gcode_state=gcode_state,
            requested_at=datetime.now(timezone.utc).isoformat(),
        )

    def _evaluate_active_snapshot_triggers(
        self, prev_layer: Optional[int], new_layer: Optional[int]
    ) -> None:
        if not self._snapshots_enabled():
            return
        with self._lock:
            job_id = self._current_job_id
            state = (self._gcode_state or "").upper()
            if job_id is None or state not in _PROGRESS_STATES:
                return
            mc_percent = self._job_mc_percent
            job_layer = self._job_layer_num
            raw_state = self._gcode_state
            mid_threshold = self._snapshot_config.mid_percent
            fire_first_layer = (
                prev_layer == 1
                and new_layer is not None
                and new_layer >= 2
                and "first_layer" not in self._triggered_snapshots
            )
            fire_mid = (
                mc_percent is not None
                and mc_percent >= mid_threshold
                and "mid" not in self._triggered_snapshots
            )
        now_iso = datetime.now(timezone.utc).isoformat()
        if fire_first_layer:
            self._cancel_first_layer_timer()
            self._enqueue_snapshot(
                job_id=job_id,
                trigger="first_layer",
                layer_num=new_layer,
                mc_percent=mc_percent,
                gcode_state=raw_state,
                requested_at=now_iso,
            )
        if fire_mid:
            self._enqueue_snapshot(
                job_id=job_id,
                trigger="mid",
                layer_num=job_layer,
                mc_percent=mc_percent,
                gcode_state=raw_state,
                requested_at=now_iso,
            )

    def _enqueue_snapshot(
        self,
        *,
        job_id: str,
        trigger: str,
        layer_num: Optional[int],
        mc_percent: Optional[int],
        gcode_state: Optional[str],
        requested_at: str,
    ) -> None:
        worker = self._snapshot_worker
        if worker is None or not self._snapshot_config.enabled:
            return
        with self._lock:
            if trigger in self._triggered_snapshots:
                return
            self._triggered_snapshots.add(trigger)
            camera_url = self._camera_url
        req = SnapshotRequest(
            job_id=job_id,
            trigger=trigger,
            printer_ip=self._hostname,
            access_code=self._access_code,
            camera_url=camera_url,
            layer_num=layer_num,
            mc_percent=mc_percent,
            gcode_state=gcode_state,
            requested_at=requested_at,
        )
        worker.enqueue(req)

    # ------------------------------------------------------------------
    # Telemetry helpers
    # ------------------------------------------------------------------

    def _update_telemetry(self, print_data: dict) -> tuple[Optional[int], Optional[int]]:
        """
        Accumulate the latest telemetry values from an incoming message.
        Only overwrites a field when the new value is non-empty/non-None.

        Returns ``(prev_layer_num, new_layer_num)`` for snapshot trigger checks.
        """
        def _pick(key: str) -> Optional[str]:
            val = print_data.get(key)
            return val if val else None

        with self._lock:
            prev_layer = self._last_layer_num
            new_layer: Optional[int] = None

            if _pick("subtask_name"):
                self._subtask_name = _pick("subtask_name")
            if _pick("gcode_file"):
                self._gcode_file = _pick("gcode_file")
            if "nozzle_temper" in print_data:
                self._nozzle_temper = print_data["nozzle_temper"]
            if "bed_temper" in print_data:
                self._bed_temper = print_data["bed_temper"]

            state_raw = print_data.get("gcode_state", self._gcode_state)
            state = state_raw.upper() if isinstance(state_raw, str) else ""
            pct = self._parse_mc_percent(print_data.get("mc_percent"))
            layer = self._parse_layer_num(print_data.get("layer_num"))
            total_layer = self._parse_layer_num(print_data.get("total_layer_num"))
            if state in _PROGRESS_STATES:
                if pct is not None:
                    self._mc_percent = pct
                    self._job_mc_percent = pct
                remaining = self._parse_mc_remaining_minutes(print_data.get("mc_remaining_time"))
                if remaining is not None:
                    self._mc_remaining_minutes = remaining
                if layer is not None:
                    self._layer_num = layer
                    self._job_layer_num = layer
                    self._last_layer_num = layer
                    self._saw_layer_num = True
                    new_layer = layer
                if total_layer is not None:
                    self._total_layer_num = total_layer
            else:
                self._mc_percent = None
                self._mc_remaining_minutes = None
                if pct is not None and self._current_job_id:
                    self._end_report_mc_percent = pct
                if layer is not None and self._current_job_id:
                    self._end_report_layer_num = layer
                if total_layer is not None and self._current_job_id:
                    self._total_layer_num = total_layer

            # Capture a non-zero print_error so a future team can see why a job failed.
            err = print_data.get("print_error")
            if err:
                try:
                    self._print_error = int(err)
                except (TypeError, ValueError):
                    pass

            # Filament type: try vt_tray (non-AMS) first, then first AMS tray.
            self._filament_type = self._extract_filament(print_data) or self._filament_type
            loaded, reason = self._extract_loaded_filament(print_data)
            if loaded:
                self._loaded_filament_type = loaded
                self._loaded_filament_reason = reason

            return prev_layer, new_layer

    @staticmethod
    def _parse_layer_num(raw: object) -> Optional[int]:
        val = PrinterMonitor._parse_mc_number(raw)
        if val is None or val < 0:
            return None
        return val

    @staticmethod
    def _parse_mc_number(raw: object) -> Optional[int]:
        if raw is None or isinstance(raw, bool):
            return None
        if isinstance(raw, (int, float)):
            return int(raw)
        if isinstance(raw, str):
            try:
                return int(float(raw))
            except ValueError:
                return None
        return None

    @staticmethod
    def _parse_mc_percent(raw: object) -> Optional[int]:
        pct = PrinterMonitor._parse_mc_number(raw)
        if pct is None:
            return None
        return max(0, min(100, pct))

    @staticmethod
    def _parse_mc_remaining_minutes(raw: object) -> Optional[int]:
        mins = PrinterMonitor._parse_mc_number(raw)
        if mins is None:
            return None
        return max(0, mins)

    @staticmethod
    def _tray_type(tray: object) -> Optional[str]:
        if not isinstance(tray, dict):
            return None
        ft = tray.get("tray_type")
        if isinstance(ft, str) and ft.strip():
            return ft.strip()
        return None

    @staticmethod
    def _extract_filament(print_data: dict) -> Optional[str]:
        """Best-effort extraction of the active filament type from a print payload."""
        vt = print_data.get("vt_tray")
        ft = PrinterMonitor._tray_type(vt)
        if ft:
            return ft

        ams_obj = print_data.get("ams")
        if isinstance(ams_obj, dict):
            units = ams_obj.get("ams", [])
            if not isinstance(units, list):
                return None
            for ams_unit in units:
                if not isinstance(ams_unit, dict):
                    continue
                trays = ams_unit.get("tray", [])
                if not isinstance(trays, list):
                    continue
                for tray in trays:
                    tray_ft = PrinterMonitor._tray_type(tray)
                    if tray_ft:
                        return tray_ft

        return None

    @staticmethod
    def _ams_global_id(ams_id: object, tray_id: object) -> Optional[int]:
        unit = PrinterMonitor._parse_mc_number(ams_id)
        slot = PrinterMonitor._parse_mc_number(tray_id)
        if unit is None:
            return None
        # AMS-HT units use id >= 128 and a single tray; the unit id is the global id.
        if unit >= 128:
            return unit
        if slot is None:
            return None
        return unit * 4 + slot

    @classmethod
    def _extract_loaded_filament(cls, print_data: dict) -> tuple[Optional[str], str]:
        """Pick the filament the current print is using.

        Prefer ``ams.tray_now``: 254 is the external ``vt_tray``, 255 means none
        loaded, any other value is the AMS global tray id. When ``tray_now`` is
        missing, use the only source that reports a type. If both the external
        spool and an AMS tray report a type and ``tray_now`` is absent, return
        NULL rather than guess.
        """
        if not isinstance(print_data, dict):
            return None, "print payload is not an object"

        ams_obj = print_data.get("ams")
        tray_now = None
        if isinstance(ams_obj, dict):
            tray_now = cls._parse_mc_number(ams_obj.get("tray_now"))

        vt_type = cls._tray_type(print_data.get("vt_tray"))

        ams_by_id: dict[int, str] = {}
        ams_types: list[str] = []
        if isinstance(ams_obj, dict):
            units = ams_obj.get("ams", [])
            if isinstance(units, list):
                for ams_unit in units:
                    if not isinstance(ams_unit, dict):
                        continue
                    trays = ams_unit.get("tray", [])
                    if not isinstance(trays, list):
                        continue
                    for tray in trays:
                        tray_ft = cls._tray_type(tray)
                        if not tray_ft:
                            continue
                        ams_types.append(tray_ft)
                        tray_id = tray.get("id") if isinstance(tray, dict) else None
                        global_id = cls._ams_global_id(ams_unit.get("id"), tray_id)
                        if global_id is not None:
                            ams_by_id[global_id] = tray_ft

        if tray_now is not None:
            if tray_now == _NO_TRAY_NOW:
                return None, "tray_now=255 (none loaded)"
            if tray_now == _EXTERNAL_TRAY_NOW:
                if vt_type:
                    return vt_type, "tray_now=254 external vt_tray"
                return None, "tray_now=254 but vt_tray.tray_type missing"
            if tray_now in ams_by_id:
                return ams_by_id[tray_now], f"tray_now={tray_now} AMS tray"
            return None, f"tray_now={tray_now} but that AMS tray has no tray_type"

        sources = []
        if vt_type:
            sources.append(("external vt_tray", vt_type))
        unique_ams = list(dict.fromkeys(ams_types))
        if len(unique_ams) == 1:
            sources.append(("single AMS tray_type", unique_ams[0]))
        elif len(unique_ams) > 1:
            return None, "tray_now missing and multiple AMS tray types loaded"

        if len(sources) == 1:
            reason, value = sources[0]
            return value, f"tray_now missing; {reason}"
        if len(sources) > 1:
            return None, "tray_now missing and both vt_tray and AMS report a type"
        return None, "no vt_tray or AMS tray_type in report"

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def _request_pushall(self, client: mqtt.Client) -> None:
        """
        Send a pushall command so the printer immediately broadcasts its full state.
        This lets us detect any in-progress print that started before the daemon launched.
        """
        topic = f"device/{self._serial}/request"
        payload = json.dumps({
            "pushing": {"sequence_id": "1", "command": "pushall"},
            "user_id": "makerlab",
        })
        client.publish(topic, payload, qos=0)
        log.debug("[%s] pushall sent.", self._name)


def _default_timer(delay_s: float, callback: Callable[[], None]) -> _CancellableTimer:
    timer = threading.Timer(delay_s, callback)
    timer.daemon = True
    return timer
