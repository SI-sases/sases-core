#!/usr/bin/env python3
"""Check HZ standby backup and node-A live DB freshness; report incidents to AGI."""
from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HZ_DB = "/root/sases-unified/users.db"
STANDBY = "/root/sases_backups/standby/users.db"
NODE_A_DB = "/root/sases-docker/deploy/docker/data/users.db"
NODE_A_KEY = "/root/.ssh/nodea_deploy"
MAX_AGE = 900
MIN_TABLES = 200


def inspect(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        return {"path": path, "ok": False, "error": "missing"}
    age = max(0, int(time.time() - p.stat().st_mtime))
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        tables = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        conn.close()
    except Exception as exc:  # noqa: BLE001
        return {"path": path, "ok": False, "age": age, "tables": 0, "error": str(exc)}
    return {
        "path": path, "ok": age <= MAX_AGE and tables >= MIN_TABLES,
        "age": age, "tables": tables,
    }


def inspect_node_a() -> dict:
    code = (
        "import json,os,sqlite3,time;"
        f"p={NODE_A_DB!r};"
        "st=os.stat(p);"
        "c=sqlite3.connect('file:'+p+'?mode=ro',uri=True);"
        "t=c.execute(\"select count(*) from sqlite_master where type='table'\").fetchone()[0];"
        "print(json.dumps({'tables':t,'age':int(time.time()-st.st_mtime),'exists':True}))"
    )
    cmd = "python3 -c " + shlex.quote(code)
    try:
        result = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
             "-o", "StrictHostKeyChecking=no", "-i", NODE_A_KEY,
             "root@127.0.0.3", cmd],
            capture_output=True, text=True, timeout=20,
        )
        if result.returncode != 0:
            return {"path": NODE_A_DB, "ok": False, "error": (result.stderr or "ssh failed")[:300]}
        data = json.loads(result.stdout.strip().splitlines()[-1])
        data.update({"path": NODE_A_DB, "ok": data.get("age", MAX_AGE + 1) <= MAX_AGE
                     and data.get("tables", 0) >= MIN_TABLES})
        return data
    except Exception as exc:  # noqa: BLE001
        return {"path": NODE_A_DB, "ok": False, "error": str(exc)[:300]}


def report_alert(message: str, severity: str = "high", correlation_id: str = "") -> None:
    try:
        env = Path("/root/sases-unified/.env").read_text(encoding="utf-8", errors="replace")
        token = ""
        url = "http://127.0.0.1:8099"
        for line in env.splitlines():
            if line.startswith("SASES_AGI_TOKEN="):
                token = line.split("=", 1)[1].strip().strip('"').strip("'")
            elif line.startswith("SASES_AGI_URL="):
                url = line.split("=", 1)[1].strip().strip('"').strip("'").rstrip("/")
        if not token:
            return
        correlation = correlation_id or ("standby-sync-check:" + time.strftime("%Y%m%d%H"))
        body = json.dumps({"message": message, "severity": severity,
                           "correlation_id": correlation}).encode()
        req = urllib.request.Request(
            url + "/feedback/report", data=body, method="POST",
            headers={"Content-Type": "application/json", "X-SASES-AGI-Token": token})
        with urllib.request.urlopen(req, timeout=10) as response:
            response.read()
    except Exception as exc:  # noqa: BLE001
        print("[standby-check] alert failed: " + str(exc)[:300], file=sys.stderr)


def main() -> int:
    state_path = Path("/root/sases_backups/standby/sync_state.json")
    previous_ok = None
    try:
        previous_ok = json.loads(state_path.read_text(encoding="utf-8")).get("ok")
    except Exception:
        pass

    result = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "hz_standby": inspect(STANDBY),
        "node_a": inspect_node_a(),
    }
    errors = []
    for key in ("hz_standby", "node_a"):
        item = result[key]
        if not item.get("ok"):
            errors.append(f"{key}: {item}")
    result["ok"] = not errors
    print(json.dumps(result, ensure_ascii=False))

    if errors:
        report_alert("SASES standby sync check failed: " + "; ".join(errors)[:1500],
                     severity="high", correlation_id="standby-sync-check:" + time.strftime("%Y%m%d%H"))
    elif previous_ok is False:
        report_alert("SASES standby sync recovered; HZ standby and node-A live DB are fresh.",
                     severity="info",
                     correlation_id="standby-sync-recovered:" + str(int(time.time())))
    state_path.write_text(
        json.dumps({"ok": result["ok"], "ts": result["ts"], "errors": errors},
                   ensure_ascii=False), encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
