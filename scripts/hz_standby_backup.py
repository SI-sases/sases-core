#!/usr/bin/env python3
"""Create a consistent SQLite standby backup for the HZ Hive leader."""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path


def main() -> int:
    source = os.environ.get("SASES_DB_PATH", "/root/sases-unified/users.db")
    target = os.environ.get("SASES_STANDBY_DB", "/root/sases_backups/standby/users.db")
    target_path = Path(target)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp = target_path.with_suffix(target_path.suffix + ".tmp")

    if not Path(source).exists():
        print(f"[standby-backup] source missing: {source}", file=sys.stderr)
        return 1

    source_conn = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dest_conn = sqlite3.connect(str(temp))
    try:
        source_conn.backup(dest_conn)
        dest_conn.commit()
    finally:
        dest_conn.close()
        source_conn.close()

    table_count = sqlite3.connect(str(temp)).execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
    ).fetchone()[0]
    if table_count <= 0:
        print("[standby-backup] empty backup rejected", file=sys.stderr)
        return 1
    os.replace(temp, target)
    print(f"[standby-backup] wrote {target} tables={table_count} bytes={target_path.stat().st_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
