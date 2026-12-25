"""
snapshot_export.py — Offline JSONL manifest export of ended jobs with snapshots.

Reads SQLite strictly in read-only URI mode and makes zero network calls.
Every emitted field passes through a deny-by-default declarative schema
(``OUTPUT_SCHEMA``) that binds every key to an explicit sanitizer. Keys without
a sanitizer cannot be emitted, and raw DB values never reach the JSON output.

    python analysis/snapshot_export.py --db print_dataset.db --out manifest.jsonl
    python analysis/snapshot_export.py --db copy.db --out manifest.jsonl --since 2026-12-01T00:00:00+00:00
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# Allow `python analysis/snapshot_export.py` from the repo root without installing.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from station.matching import parse_ts  # noqa: E402

Sanitizer = Callable[[Any], Any]

SERIAL_PREFIX_MODEL: dict[str, str] = {
    "00M": "X1C",
    "093": "H2S",
    "20P": "X2D",
}

VALID_SNAPSHOT_TRIGGERS: frozenset[str] = frozenset({"first_layer", "mid", "end"})

_INT_STR_RE = re.compile(r"^[+-]?[0-9]+$")
_FLOAT_STR_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_RE = re.compile(r"^[0-9.]+$")

_SLICER_PREFIXES: tuple[tuple[str, str], ...] = (
    ("bambustudio", "BambuStudio"),
    ("bambu studio", "BambuStudio"),
    ("orcaslicer", "OrcaSlicer"),
    ("orca slicer", "OrcaSlicer"),
    ("prusaslicer", "PrusaSlicer"),
    ("prusa slicer", "PrusaSlicer"),
    ("superslicer", "SuperSlicer"),
    ("cura", "Cura"),
)

_FILAMENT_COMPOSITES: tuple[tuple[str, str], ...] = (
    ("pla-cf", "PLA-CF"),
    ("pla cf", "PLA-CF"),
    ("petg-cf", "PETG-CF"),
    ("petg cf", "PETG-CF"),
    ("paht-cf", "PA-CF"),
    ("pa6-cf", "PA-CF"),
    ("pa12-cf", "PA-CF"),
    ("pa-cf", "PA-CF"),
    ("pa cf", "PA-CF"),
    ("pa6-gf", "PA-GF"),
    ("pa-gf", "PA-GF"),
    ("pa gf", "PA-GF"),
    ("pet-cf", "PET-CF"),
    ("pet cf", "PET-CF"),
    ("abs-gf", "ABS-GF"),
    ("abs gf", "ABS-GF"),
    ("asa-cf", "ASA-CF"),
    ("asa cf", "ASA-CF"),
    ("ppa-cf", "PPA-CF"),
    ("pps-cf", "PPS-CF"),
)

_FILAMENT_BASE_TOKENS: dict[str, str] = {
    "pla": "PLA",
    "petg": "PETG",
    "abs": "ABS",
    "asa": "ASA",
    "tpu": "TPU",
    "pa": "PA",
    "pa6": "PA",
    "pa12": "PA",
    "pc": "PC",
    "pva": "PVA",
    "hips": "HIPS",
    "bvoh": "BVOH",
    "pp": "PP",
}

_FILAMENT_PRESET_NOISE: frozenset[str] = frozenset(
    {
        "bambu",
        "lab",
        "generic",
        "esun",
        "polymaker",
        "hatchbox",
        "overture",
        "sunlu",
        "elegoo",
        "basic",
        "matte",
        "silk",
        "hf",
        "tough",
        "aero",
        "galaxy",
        "marble",
        "metal",
        "sparkle",
        "translucent",
        "transparent",
        "pro",
        "rapid",
        "high",
        "speed",
        "plus",
        "lite",
        "eco",
        "ams",
        "fr",
        "95a",
        "90a",
        "85a",
        "83a",
    }
)

_PRINTER_MODEL_ALLOWLIST: dict[str, str] = {
    "bambu lab x1 carbon": "X1C",
    "bambu lab x1c": "X1C",
    "x1 carbon": "X1C",
    "x1-carbon": "X1C",
    "x1c": "X1C",
    "bambu lab x1": "X1",
    "x1": "X1",
    "bambu lab x1e": "X1E",
    "x1e": "X1E",
    "bambu lab h2s": "H2S",
    "h2s": "H2S",
    "bambu lab h2d": "H2D",
    "h2d": "H2D",
    "bambu lab h2d pro": "H2D Pro",
    "h2d pro": "H2D Pro",
    "bambu lab h2c": "H2C",
    "h2c": "H2C",
    "bambu lab x2d": "X2D",
    "x2d": "X2D",
    "bambu lab p1s": "P1S",
    "p1s": "P1S",
    "bambu lab p1p": "P1P",
    "p1p": "P1P",
    "bambu lab a1": "A1",
    "a1": "A1",
    "bambu lab a1 mini": "A1 mini",
    "a1 mini": "A1 mini",
}

# Verified Bambu Studio machine profile model IDs only (LOW-26).
_PRINTER_MODEL_ID_ALLOWLIST: dict[str, str] = {
    "bl-p001": "BL-P001",  # X1C
    "bl-p002": "BL-P002",  # X1
    "c11": "C11",  # P1P
    "c12": "C12",  # P1S
    "c13": "C13",  # X1E
    "n1": "N1",  # A1 mini
    "n2s": "N2S",  # A1
    "n6": "N6",  # X2D
    "n7": "N7",  # P2S
    "n9": "N9",  # A2L
    "n10": "N10",  # H3C
    "n11": "N11",  # P3C
    "o1s": "O1S",  # H2S
    "o1c2": "O1C2",  # H2C
    "o1d": "O1D",  # H2D
    "o1e": "O1E",  # H2D Pro
}

_INFILL_PATTERN_ALLOWLIST: dict[str, str] = {
    name: name
    for name in (
        "gyroid",
        "grid",
        "rectilinear",
        "alignedrectilinear",
        "monotonic",
        "monotonicline",
        "concentric",
        "honeycomb",
        "3dhoneycomb",
        "cubic",
        "adaptivecubic",
        "supportcubic",
        "triangles",
        "tri-hexagon",
        "crosshatch",
        "hilbertcurve",
        "archimedeanchords",
        "octagramspiral",
        "lightning",
        "zigzag",
        "zig-zag",
        "line",
        "lines",
    )
}

_BED_TYPE_ALLOWLIST: dict[str, str] = {
    "textured pei plate": "Textured PEI Plate",
    "textured_plate": "Textured PEI Plate",
    "textured cool plate": "Textured Cool Plate",
    "smooth pei plate": "Smooth PEI Plate",
    "smooth_plate": "Smooth PEI Plate",
    "cool plate": "Cool Plate",
    "cool_plate": "Cool Plate",
    "default plate": "Default Plate",
    "engineering plate": "Engineering Plate",
    "eng_plate": "Engineering Plate",
    "high temp plate": "High Temp Plate",
    "hot plate": "Hot Plate",
    "hot_plate": "Hot Plate",
    "supertack plate": "SuperTack Plate",
    "supertack_plate": "SuperTack Plate",
}

_SUPPORT_TYPE_ALLOWLIST: dict[str, str] = {
    "normal(auto)": "normal(auto)",
    "normal(manual)": "normal(manual)",
    "tree(auto)": "tree(auto)",
    "tree(manual)": "tree(manual)",
    "hybrid(auto)": "hybrid(auto)",
    "hybrid(manual)": "hybrid(manual)",
    "normal": "normal",
    "tree": "tree",
    "hybrid": "hybrid",
    "none": "none",
}

_BRIM_TYPE_ALLOWLIST: dict[str, str] = {
    "auto_brim": "auto_brim",
    "outer_only": "outer_only",
    "inner_only": "inner_only",
    "outer_and_inner": "outer_and_inner",
    "no_brim": "no_brim",
    "brim_ears": "brim_ears",
    "painted": "painted",
}

_STATE_ALLOWLIST: dict[str, str] = {
    "finish": "FINISH",
    "failed": "FAILED",
    "canceled": "CANCELED",
    "running": "RUNNING",
    "prepare": "PREPARE",
    "pause": "PAUSE",
    "paused": "PAUSED",
    "idle": "IDLE",
}


# ---------------------------------------------------------------------------
# Pure field sanitizers (single choke point per type)
# ---------------------------------------------------------------------------


def printer_model_from_serial(serial: Optional[str]) -> str:
    """Map a printer serial prefix to a model name without exposing the serial."""
    if not serial:
        return "unknown"
    prefix = serial.strip().upper()[:3]
    return SERIAL_PREFIX_MODEL.get(prefix, "unknown")


def _printer_model_from_serial_any(raw: Any) -> str:
    return printer_model_from_serial(raw if isinstance(raw, str) else None)


def _coerce_int(raw: Any) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if _INT_STR_RE.fullmatch(stripped):
            return int(stripped)
    return None


def _coerce_float(raw: Any) -> Optional[float]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    if isinstance(raw, str):
        stripped = raw.strip()
        if _FLOAT_STR_RE.fullmatch(stripped):
            val = float(stripped)
            return val if math.isfinite(val) else None
    return None


def _sanitize_sha256(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().lower()
    return cleaned if _SHA256_RE.fullmatch(cleaned) else None


def _validate_job_id(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    try:
        parsed = uuid.UUID(raw)
    except ValueError:
        return None
    canonical = str(parsed)
    return canonical if canonical == raw else None


def _sanitize_iso_ts(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    dt = parse_ts(raw.strip())
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _sanitize_duration_pair(raw: Any) -> Optional[float]:
    if not isinstance(raw, tuple) or len(raw) != 2:
        return None
    start_raw, end_raw = raw
    start = parse_ts(start_raw) if isinstance(start_raw, str) else None
    end = parse_ts(end_raw) if isinstance(end_raw, str) else None
    if start is None or end is None:
        return None
    seconds = (end - start).total_seconds()
    return round(seconds, 3) if seconds >= 0 else None


def _map_allowlist(raw: Any, allowlist: Mapping[str, str], default: str = "other") -> Optional[str]:
    if raw is None:
        return None
    if not isinstance(raw, str):
        return default
    key = " ".join(raw.strip().lower().split())
    if not key:
        return None
    return allowlist.get(key, default)


def _make_allowlist_sanitizer(allowlist: Mapping[str, str], default: str = "other") -> Sanitizer:
    def _sanitize(raw: Any) -> Optional[str]:
        return _map_allowlist(raw, allowlist, default=default)

    return _sanitize


def _parse_slicer(raw: Any) -> tuple[Optional[str], Optional[str]]:
    if raw is None:
        return None, None
    if not isinstance(raw, str):
        return "other", None
    normalized = " ".join(raw.strip().split())
    if not normalized:
        return None, None
    lower = normalized.lower()
    for prefix, canonical in _SLICER_PREFIXES:
        if lower == prefix:
            return canonical, None
        if lower.startswith(prefix) and lower[len(prefix)] in (" ", "-", "_", "/"):
            remainder = normalized[len(prefix) :].lstrip(" -_/vV").strip()
            version = remainder if _VERSION_RE.fullmatch(remainder) else None
            return canonical, version
    return "other", None


def _sanitize_slicer_name(raw: Any) -> Optional[str]:
    return _parse_slicer(raw)[0]


def _sanitize_slicer_version(raw: Any) -> Optional[str]:
    return _parse_slicer(raw)[1]


def _normalize_filament_entry(entry: str) -> str:
    # Strip any Bambu Studio "@<printer preset>" suffix before normalizing.
    without_preset = entry.split("@", 1)[0]
    cleaned = " ".join(without_preset.strip().lower().replace("+", " ").split())
    if not cleaned:
        return "other"
    if "support" in cleaned:
        return "Support"
    for needle, canonical in _FILAMENT_COMPOSITES:
        if re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", cleaned):
            return canonical
    tokens = [tok for tok in re.split(r"[\s_/()-]+", cleaned) if tok]
    kept = [tok for tok in tokens if tok not in _FILAMENT_PRESET_NOISE]
    if len(kept) == 1 and kept[0] in _FILAMENT_BASE_TOKENS:
        return _FILAMENT_BASE_TOKENS[kept[0]]
    return "other"


def _normalize_filament_list(raw: Any) -> Optional[list[str]]:
    if raw is None:
        return None
    if not isinstance(raw, str):
        return ["other"]
    stripped = raw.strip()
    if not stripped:
        return None
    parts = [p for p in stripped.split(",") if p.strip()]
    if not parts:
        return None
    return [_normalize_filament_entry(p) for p in parts]


def _sanitize_snapshot_path(raw: Any) -> Optional[str]:
    if not isinstance(raw, tuple) or len(raw) != 2:
        return None
    raw_path, raw_job_id = raw
    job_id = _validate_job_id(raw_job_id)
    if job_id is None or not isinstance(raw_path, str):
        return None
    cleaned = raw_path.replace("\\", "/").strip()
    pattern = rf"{re.escape(job_id)}/(first_layer|mid|end)\.jpg"
    if re.fullmatch(pattern, cleaned):
        return cleaned
    return None


def _apply_schema(schema: Mapping[str, Sanitizer], raw_fields: Mapping[str, Any]) -> dict[str, Any]:
    """Build an output dict strictly through ``schema`` (deny by default).

    A key not present in ``schema`` cannot be emitted, and every emitted value
    passes through its registered sanitizer function.
    """
    return {key: sanitizer(raw_fields.get(key)) for key, sanitizer in schema.items()}


# ---------------------------------------------------------------------------
# Declarative deny-by-default output schema (single source of truth)
# ---------------------------------------------------------------------------

DURATIONS_SCHEMA: dict[str, Sanitizer] = {
    "actual_duration_s": _sanitize_duration_pair,
}

FILAMENT_SCHEMA: dict[str, Sanitizer] = {
    "actual_filament_type": _normalize_filament_list,
    "sliced_filament_type": _normalize_filament_list,
    "filament_type": _normalize_filament_list,
}

SNAPSHOT_ENTRY_SCHEMA: dict[str, Sanitizer] = {
    "path": _sanitize_snapshot_path,
    "sha256": _sanitize_sha256,
    "bytes": _coerce_int,
    "captured_at": _sanitize_iso_ts,
    "layer_num": _coerce_int,
    "mc_percent": _coerce_int,
    "gcode_state": _make_allowlist_sanitizer(_STATE_ALLOWLIST, default="other"),
}

FILE_FEATURES_SCHEMA: dict[str, Sanitizer] = {
    # Provenance / categorical
    "slicer": _sanitize_slicer_name,
    "slicer_version": _sanitize_slicer_version,
    "printer_model": _make_allowlist_sanitizer(_PRINTER_MODEL_ALLOWLIST, default="unknown"),
    "printer_model_id": _make_allowlist_sanitizer(_PRINTER_MODEL_ID_ALLOWLIST, default="other"),
    "filament_type": _normalize_filament_list,
    "infill_pattern": _make_allowlist_sanitizer(_INFILL_PATTERN_ALLOWLIST, default="other"),
    "bed_type": _make_allowlist_sanitizer(_BED_TYPE_ALLOWLIST, default="other"),
    "support_type": _make_allowlist_sanitizer(_SUPPORT_TYPE_ALLOWLIST, default="other"),
    "brim_type": _make_allowlist_sanitizer(_BRIM_TYPE_ALLOWLIST, default="other"),
    # Numeric metadata / settings
    "plate_count": _coerce_int,
    "nozzle_diameter": _coerce_float,
    "est_time_s": _coerce_float,
    "model_time_s": _coerce_float,
    "first_layer_time_s": _coerce_float,
    "layer_count": _coerce_int,
    "max_z_mm": _coerce_float,
    "filament_g": _coerce_float,
    "filament_mm": _coerce_float,
    "filament_count": _coerce_int,
    "object_count": _coerce_int,
    "footprint_area_mm2": _coerce_float,
    "bbox_x_mm": _coerce_float,
    "bbox_y_mm": _coerce_float,
    "layer_height": _coerce_float,
    "initial_layer_height": _coerce_float,
    "infill_density": _coerce_float,
    "wall_loops": _coerce_int,
    "top_shell_layers": _coerce_int,
    "bottom_shell_layers": _coerce_int,
    "outer_wall_speed": _coerce_float,
    "inner_wall_speed": _coerce_float,
    "sparse_infill_speed": _coerce_float,
    "initial_layer_speed": _coerce_float,
    "travel_speed": _coerce_float,
    "nozzle_temp": _coerce_float,
    "nozzle_temp_initial": _coerce_float,
    "bed_temp": _coerce_float,
    "retraction_length": _coerce_float,
    "fan_max_speed": _coerce_float,
    "filament_max_volumetric_speed": _coerce_float,
    "support_used": _coerce_int,
    "brim_width": _coerce_float,
    # Measured from the G-code itself (LOW-28)
    "retraction_count": _coerce_int,
    "extrusion_mm": _coerce_float,
    "travel_mm": _coerce_float,
    "travel_extrusion_ratio": _coerce_float,
    "bridge_feature_count": _coerce_int,
    "overhang_feature_count": _coerce_int,
    "support_feature_count": _coerce_int,
}


def _sanitize_durations_obj(raw: Any) -> dict[str, Any]:
    return _apply_schema(DURATIONS_SCHEMA, raw if isinstance(raw, Mapping) else {})


def _sanitize_filament_obj(raw: Any) -> dict[str, Any]:
    return _apply_schema(FILAMENT_SCHEMA, raw if isinstance(raw, Mapping) else {})


def _sanitize_snapshots_map(raw: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for trigger, entry_raw in raw.items():
        if trigger not in VALID_SNAPSHOT_TRIGGERS or not isinstance(entry_raw, Mapping):
            continue
        out[str(trigger)] = _apply_schema(SNAPSHOT_ENTRY_SCHEMA, entry_raw)
    return out


def _sanitize_file_features_obj(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    sanitized = _apply_schema(FILE_FEATURES_SCHEMA, raw)
    if sanitized.get("slicer_version") is None:
        sanitized.pop("slicer_version", None)
    return sanitized


TOP_LEVEL_SCHEMA: dict[str, Sanitizer] = {
    "job_id": _validate_job_id,
    "file_sha256": _sanitize_sha256,
    "final_state": _make_allowlist_sanitizer(_STATE_ALLOWLIST, default="other"),
    "print_error": _coerce_int,
    "progress_pct_at_end": _coerce_int,
    "layer_num_at_end": _coerce_int,
    "total_layer_num": _coerce_int,
    "durations": _sanitize_durations_obj,
    "filament": _sanitize_filament_obj,
    "printer_model": _printer_model_from_serial_any,
    "snapshots": _sanitize_snapshots_map,
    "file_features": _sanitize_file_features_obj,
}

OUTPUT_SCHEMA: dict[str, dict[str, Sanitizer]] = {
    "top_level": TOP_LEVEL_SCHEMA,
    "durations": DURATIONS_SCHEMA,
    "filament": FILAMENT_SCHEMA,
    "snapshot_entry": SNAPSHOT_ENTRY_SCHEMA,
    "file_features": FILE_FEATURES_SCHEMA,
}

# Columns selected from each table (derived from schema; no drift possible).
_PRINT_JOBS_SQL_COLUMNS: tuple[str, ...] = (
    "job_id",
    "printer_serial",
    "actual_printer_serial",
    "start_time",
    "end_time",
    "final_state",
    "print_error",
    "progress_pct_at_end",
    "layer_num_at_end",
    "total_layer_num",
    "filament_type",
    "sliced_filament_type",
    "actual_filament_type",
)

_FILE_FEATURE_SQL_COLUMNS: tuple[str, ...] = tuple(
    col for col in FILE_FEATURES_SCHEMA if col != "slicer_version"
)


# ---------------------------------------------------------------------------
# Read-only DB loaders (no sanitization duplicated here; emit sanitizes once)
# ---------------------------------------------------------------------------


def connect_readonly(path: Path) -> sqlite3.Connection:
    """Open SQLite in read-only URI mode."""
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})")}


def _row_value(row: sqlite3.Row, col: str) -> Any:
    return row[col] if col in row.keys() else None


def _load_file_sha_by_job(conn: sqlite3.Connection, tables: set[str]) -> dict[str, Any]:
    if "gcode_archives" not in tables:
        return {}
    out: dict[str, Any] = {}
    for row in conn.execute(
        "SELECT job_id, file_sha256 FROM gcode_archives WHERE job_id IS NOT NULL AND file_sha256 IS NOT NULL"
    ):
        out[str(row["job_id"])] = row["file_sha256"]
    return out


def _load_file_features_by_sha(
    conn: sqlite3.Connection, tables: set[str]
) -> dict[str, dict[str, Any]]:
    if "file_features" not in tables:
        return {}
    existing = _columns(conn, "file_features")
    wanted = [col for col in _FILE_FEATURE_SQL_COLUMNS if col in existing]
    if not wanted:
        return {}
    sql = f"SELECT file_sha256, {', '.join(wanted)} FROM file_features"
    out: dict[str, dict[str, Any]] = {}
    for row in conn.execute(sql):
        raw_sha = row["file_sha256"]
        if not isinstance(raw_sha, str):
            continue
        raw_map: dict[str, Any] = {col: row[col] for col in wanted}
        if "slicer" in raw_map:
            raw_map["slicer_version"] = raw_map["slicer"]
        out[raw_sha.strip().lower()] = raw_map
    return out


def _load_ok_snapshots_by_job(
    conn: sqlite3.Connection, tables: set[str]
) -> dict[str, list[sqlite3.Row]]:
    if "job_snapshots" not in tables:
        return {}
    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in conn.execute(
        """SELECT job_id, trigger, captured_at, layer_num, mc_percent,
                  gcode_state, path, sha256, bytes
           FROM job_snapshots
           WHERE status = 'ok'
           ORDER BY id ASC"""
    ):
        grouped.setdefault(str(row["job_id"]), []).append(row)
    return grouped


def export_snapshots(
    db_path: Path,
    out_path: Path,
    *,
    snapshot_dir: Optional[Path] = None,
    since: Optional[str] = None,
) -> dict[str, int]:
    """Write a privacy-stripped JSONL manifest of ended jobs with ``ok`` snapshots."""
    since_dt: Optional[datetime] = None
    if since is not None:
        since_dt = parse_ts(since)
        if since_dt is None:
            raise ValueError(f"invalid --since timestamp: {since!r}")
        if since_dt.tzinfo is None:
            since_dt = since_dt.replace(tzinfo=timezone.utc)

    summary = {
        "jobs_exported": 0,
        "snapshots_exported": 0,
        "missing_files": 0,
        "unreadable_files": 0,
        "nonstandard_path": 0,
        "invalid_job_id": 0,
        "skipped_jobs_no_snapshots": 0,
    }
    snap_root = snapshot_dir.resolve() if snapshot_dir is not None else None
    out_path.parent.mkdir(parents=True, exist_ok=True)

    conn = connect_readonly(db_path)
    try:
        tables = _tables(conn)
        if "print_jobs" not in tables or "job_snapshots" not in tables:
            out_path.write_text("", encoding="utf-8")
            return summary

        job_cols = _columns(conn, "print_jobs")
        select_cols = [col for col in _PRINT_JOBS_SQL_COLUMNS if col in job_cols]
        jobs = conn.execute(
            f"""SELECT {', '.join(select_cols)}
                FROM print_jobs
                WHERE final_state IS NOT NULL
                ORDER BY end_time ASC, job_id ASC"""
        ).fetchall()

        sha_by_job = _load_file_sha_by_job(conn, tables)
        features_by_sha = _load_file_features_by_sha(conn, tables)
        snaps_by_job = _load_ok_snapshots_by_job(conn, tables)
    finally:
        conn.close()

    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        for job in jobs:
            job_id = _validate_job_id(job["job_id"])
            if job_id is None:
                summary["invalid_job_id"] += 1
                continue
            if since_dt is not None:
                ended = parse_ts(_row_value(job, "end_time"))
                if ended is None or ended < since_dt:
                    continue

            rows = snaps_by_job.get(job_id)
            if not rows:
                summary["skipped_jobs_no_snapshots"] += 1
                continue

            raw_snaps: dict[str, dict[str, Any]] = {}
            for srow in rows:
                trigger_raw = srow["trigger"]
                if trigger_raw not in VALID_SNAPSHOT_TRIGGERS:
                    continue
                trigger = str(trigger_raw)
                raw_entry: dict[str, Any] = {
                    "path": (srow["path"], job_id),
                    "sha256": srow["sha256"],
                    "bytes": srow["bytes"],
                    "captured_at": srow["captured_at"],
                    "layer_num": srow["layer_num"],
                    "mc_percent": srow["mc_percent"],
                    "gcode_state": srow["gcode_state"],
                }
                checked_path = _sanitize_snapshot_path(raw_entry["path"])
                if checked_path is None:
                    summary["nonstandard_path"] += 1
                elif snap_root is not None:
                    candidate = snap_root / checked_path
                    try:
                        resolved = candidate.resolve()
                    except OSError:
                        summary["unreadable_files"] += 1
                        continue
                    if not resolved.is_relative_to(snap_root):
                        summary["nonstandard_path"] += 1
                        raw_entry["path"] = None
                    else:
                        try:
                            os.stat(candidate)
                        except (FileNotFoundError, NotADirectoryError):
                            summary["missing_files"] += 1
                            continue
                        except OSError:
                            summary["unreadable_files"] += 1
                            continue
                raw_snaps[trigger] = raw_entry

            if not raw_snaps:
                summary["skipped_jobs_no_snapshots"] += 1
                continue

            raw_sha = sha_by_job.get(job_id)
            sanitized_sha_for_lookup = _sanitize_sha256(raw_sha)
            raw_features = (
                features_by_sha.get(sanitized_sha_for_lookup)
                if sanitized_sha_for_lookup is not None
                else None
            )
            serial = _row_value(job, "actual_printer_serial") or _row_value(job, "printer_serial")

            raw_record: dict[str, Any] = {
                "job_id": job_id,
                "file_sha256": raw_sha,
                "final_state": _row_value(job, "final_state"),
                "print_error": _row_value(job, "print_error"),
                "progress_pct_at_end": _row_value(job, "progress_pct_at_end"),
                "layer_num_at_end": _row_value(job, "layer_num_at_end"),
                "total_layer_num": _row_value(job, "total_layer_num"),
                "durations": {
                    "actual_duration_s": (
                        _row_value(job, "start_time"),
                        _row_value(job, "end_time"),
                    ),
                },
                "filament": {
                    "actual_filament_type": _row_value(job, "actual_filament_type"),
                    "sliced_filament_type": _row_value(job, "sliced_filament_type"),
                    "filament_type": _row_value(job, "filament_type"),
                },
                "printer_model": serial,
                "snapshots": raw_snaps,
                "file_features": raw_features,
            }

            record = _apply_schema(TOP_LEVEL_SCHEMA, raw_record)
            if record.get("file_features") is None:
                record.pop("file_features", None)

            handle.write(json.dumps(record, sort_keys=True) + "\n")
            summary["jobs_exported"] += 1
            summary["snapshots_exported"] += len(record["snapshots"])

    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export a privacy-stripped JSONL manifest of ended jobs with snapshots."
    )
    parser.add_argument("--db", required=True, help="Path to print_dataset.db (opened read-only)")
    parser.add_argument("--out", required=True, help="Output JSONL manifest path")
    parser.add_argument(
        "--since",
        default=None,
        help="Optional ISO-8601 timestamp; only export jobs ended at or after this time",
    )
    parser.add_argument(
        "--snapshot-dir",
        default=None,
        help="Optional snapshot directory to verify files exist (default: <db_dir>/snapshots)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"error: database not found: {db_path}", file=sys.stderr)
        return 1
    snap_dir = Path(args.snapshot_dir) if args.snapshot_dir else db_path.resolve().parent / "snapshots"
    try:
        summary = export_snapshots(db_path, Path(args.out), snapshot_dir=snap_dir, since=args.since)
    except (OSError, sqlite3.DatabaseError, ValueError) as exc:
        print(f"error: export failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(
        f"Exported {summary['jobs_exported']} job(s), "
        f"{summary['snapshots_exported']} snapshot(s), "
        f"missing_files={summary['missing_files']}, "
        f"unreadable_files={summary['unreadable_files']}, "
        f"nonstandard_path={summary['nonstandard_path']}, "
        f"invalid_job_id={summary['invalid_job_id']}, "
        f"skipped_jobs={summary['skipped_jobs_no_snapshots']}"
    )
    return 0


__all__ = [
    "DURATIONS_SCHEMA",
    "FILE_FEATURES_SCHEMA",
    "FILAMENT_SCHEMA",
    "OUTPUT_SCHEMA",
    "SERIAL_PREFIX_MODEL",
    "SNAPSHOT_ENTRY_SCHEMA",
    "TOP_LEVEL_SCHEMA",
    "VALID_SNAPSHOT_TRIGGERS",
    "connect_readonly",
    "export_snapshots",
    "main",
    "printer_model_from_serial",
]


if __name__ == "__main__":
    sys.exit(main())
