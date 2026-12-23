#!/usr/bin/env python3
"""Fail if branch lockfile is missing optional platform entries present on main."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = REPO_ROOT / "web" / "package-lock.json"


def optional_pkg_keys(data: dict) -> set[str]:
    keys: set[str] = set()
    for name, entry in data.get("packages", {}).items():
        if not isinstance(entry, dict):
            continue
        if entry.get("optional") or entry.get("os") or entry.get("cpu"):
            keys.add(name)
    return keys


def load_lock(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    main_lock = subprocess.check_output(
        ["git", "show", "origin/main:web/package-lock.json"],
        cwd=REPO_ROOT,
        text=True,
    )
    main_keys = optional_pkg_keys(json.loads(main_lock))
    branch_keys = optional_pkg_keys(load_lock(LOCK_PATH))
    missing = sorted(main_keys - branch_keys)
    extra = sorted(branch_keys - main_keys)

    print(f"main optional platform-ish keys: {len(main_keys)}")
    print(f"branch optional platform-ish keys: {len(branch_keys)}")
    print(f"missing from branch: {len(missing)}")
    for key in missing:
        print(f"  - {key}")
    if extra:
        print(f"extra on branch (not on main): {len(extra)}")
        for key in extra:
            print(f"  + {key}")
    if missing:
        return 1
    print("OK: every main optional platform entry is present in the branch lockfile.")
    return 0


if __name__ == "__main__":
    sys.exit(main())