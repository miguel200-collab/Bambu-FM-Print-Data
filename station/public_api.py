"""
public_api.py — Fields safe to expose on unauthenticated /api/printers responses.

The station and the Vercel proxy must return only these shapes to browsers. LAN
IPs, serials, access codes, camera URLs, and raw student filenames stay on the
station side.
"""

from __future__ import annotations

from mqtt_listener import PrinterMonitor
from station.matching import printer_slug, public_job_display_name


def public_printer_snapshot(monitor: PrinterMonitor) -> dict:
    """One printer row for GET /api/printers (no secrets, no student NetIDs)."""
    raw = monitor.snapshot()
    return {
        "id": printer_slug(monitor.name),
        "name": monitor.name,
        "connected": raw["connected"],
        "state": raw["state"],
        "subtask_name": public_job_display_name(raw.get("subtask_name")),
        "nozzle_temper": raw.get("nozzle_temper"),
        "bed_temper": raw.get("bed_temper"),
        "filament_type": raw.get("filament_type"),
        "mc_percent": raw.get("mc_percent"),
        "mc_remaining_minutes": raw.get("mc_remaining_minutes"),
    }


__all__ = ["public_printer_snapshot"]