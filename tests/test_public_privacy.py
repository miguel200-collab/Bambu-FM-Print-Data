"""M3: public printer and label surfaces must not leak station secrets or NetIDs."""

from fastapi.testclient import TestClient

from station import api_server
from station.public_api import public_printer_snapshot


class LeakyMonitor:
    name = "The Allee"
    serial = "01S00CSECRET"

    def snapshot(self):
        return {
            "name": self.name,
            "serial": self.serial,
            "ip": "192.168.1.50",
            "connected": True,
            "state": "RUNNING",
            "subtask_name": "ab1234_benchy",
            "gcode_file": "ab1234_benchy.gcode",
            "nozzle_temper": 220.0,
            "bed_temper": 60.0,
            "filament_type": "PLA",
            "camera_url": "http://192.168.1.50/jpg",
            "mc_percent": 42,
            "mc_remaining_minutes": 15,
        }


FORBIDDEN_KEYS = {"serial", "ip", "access_code", "camera_url", "gcode_file"}


def test_public_printer_snapshot_redacts_internals():
    row = public_printer_snapshot(LeakyMonitor())
    assert FORBIDDEN_KEYS.isdisjoint(row.keys())
    assert row["id"] == "the_allee"
    assert row["subtask_name"] == "benchy"
    assert "ab1234" not in (row["subtask_name"] or "")
    assert row["mc_percent"] == 42
    assert row["mc_remaining_minutes"] == 15


def test_api_printers_json_has_no_secrets():
    app = api_server.create_app(lambda: [LeakyMonitor()])
    rows = TestClient(app).get("/api/printers").json()
    assert len(rows) == 1
    assert FORBIDDEN_KEYS.isdisjoint(rows[0].keys())
    assert "ab1234" not in str(rows[0])