"""List open jobs the sweep marked unresolved, grouped by reason.

    python analysis/unresolved_jobs.py
    python analysis/unresolved_jobs.py path/to/print_dataset.db

Prints only job_id, printer name, and start time. Read-only.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def connect_readonly(path: Path | str) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def printer_names(config_path: Path) -> dict[str, str]:
    if not config_path.exists():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    names: dict[str, str] = {}
    for printer in data.get("printers") or []:
        if not isinstance(printer, dict):
            continue
        serial = printer.get("serial")
        name = printer.get("name")
        if isinstance(serial, str) and serial and isinstance(name, str) and name:
            names[serial] = name
    return names


def list_unresolved(db_path: Path | str) -> dict[str, list[dict[str, str]]]:
    conn = connect_readonly(db_path)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(print_jobs)")}
        if "unresolved_reason" not in cols:
            return {}
        rows = conn.execute(
            """SELECT job_id, printer_serial, start_time, unresolved_reason
               FROM print_jobs
               WHERE final_state IS NULL AND unresolved_reason IS NOT NULL
               ORDER BY unresolved_reason ASC, start_time ASC, job_id ASC"""
        ).fetchall()
    finally:
        conn.close()
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["unresolved_reason"])].append({
            "job_id": str(row["job_id"]),
            "printer_serial": str(row["printer_serial"] or ""),
            "start_time": str(row["start_time"] or ""),
        })
    return dict(grouped)


def format_report(
    grouped: dict[str, list[dict[str, str]]], names: dict[str, str]
) -> str:
    if not grouped:
        return "No unresolved jobs."
    lines: list[str] = []
    for reason in sorted(grouped):
        lines.append(reason)
        for row in grouped[reason]:
            printer = names.get(row["printer_serial"], row["printer_serial"])
            lines.append(f"  {row['job_id']}  {printer}  {row['start_time']}")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="List unresolved print jobs by reason")
    parser.add_argument(
        "db",
        nargs="?",
        default=str(Path(__file__).resolve().parent.parent / "print_dataset.db"),
    )
    parser.add_argument(
        "--config",
        default=str(Path(__file__).resolve().parent.parent / "config.json"),
    )
    args = parser.parse_args(argv)
    if not Path(args.db).exists():
        print(f"error: {args.db} not found", file=sys.stderr)
        return 1
    try:
        grouped = list_unresolved(args.db)
    except sqlite3.Error as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_report(grouped, printer_names(Path(args.config))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
