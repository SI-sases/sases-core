#!/usr/bin/env python3
"""Pull the HZ standby DB and merge it into the local live SQLite DB."""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import urllib.request
from pathlib import Path


def main() -> int:
    url = os.environ.get("SASES_STANDBY_URL", "http://127.0.0.1:8001/hive/standby/download")
    token = os.environ.get("HIVE_TOKEN", "").strip()
    live = os.environ.get("SASES_LIVE_DB", "/root/sases-docker/deploy/docker/data/users.db")
    if not token:
        print("[standby-pull] HIVE_TOKEN missing", file=sys.stderr)
        return 1

    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    fd, temp = tempfile.mkstemp(prefix="hz-standby-", suffix=".db")
    os.close(fd)
    try:
        with urllib.request.urlopen(req, timeout=30) as response, open(temp, "wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)

        source_conn = sqlite3.connect(f"file:{temp}?mode=ro", uri=True)
        dest_conn = sqlite3.connect(live)
        try:
            table_count = source_conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]
            if table_count <= 0:
                raise RuntimeError("downloaded standby DB is empty")
            source_conn.backup(dest_conn)
            dest_conn.commit()
        finally:
            dest_conn.close()
            source_conn.close()
        print(f"[standby-pull] applied {url} tables={table_count} live={live}")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[standby-pull] failed: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            os.unlink(temp)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
