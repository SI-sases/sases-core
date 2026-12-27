"""Recover remote-model commands left pending/running after crashes/timeouts."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime

from core.db import db_cursor

from . import device_command_service

_started = False
_lock = threading.Lock()


def recover_once(max_age_seconds: int = 300) -> int:
    device_command_service.ensure_schema()
    now = datetime.now()
    recovered = 0
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT id,user_id,content,created_at FROM device_commands "
            "WHERE status IN ('pending','running') ORDER BY id DESC LIMIT 200"
        ).fetchall()
    for row in rows:
        try:
            payload = json.loads(str(row["content"] or ""))
        except Exception:
            continue
        if not isinstance(payload, dict) or payload.get("action") != "remote_model.chat":
            continue
        try:
            age = (now - datetime.fromisoformat(str(row["created_at"]))).total_seconds()
        except Exception:
            continue
        if age <= max_age_seconds:
            continue
        if device_command_service.cancel(int(row["user_id"]), int(row["id"])):
            device_command_service.scrub_command(int(row["user_id"]), int(row["id"]))
            recovered += 1
    return recovered


def _loop(interval: int, max_age: int) -> None:
    while True:
        time.sleep(float(interval))
        try:
            recover_once(max_age)
        except Exception:
            pass


def start_recovery_worker(interval: int | None = None, max_age: int | None = None) -> bool:
    global _started
    if os.environ.get("SASES_REMOTE_COMMAND_RECOVERY", "1") == "0":
        return False
    with _lock:
        if _started:
            return False
        _started = True
    seconds = int(interval or os.environ.get("SASES_REMOTE_COMMAND_RECOVERY_INTERVAL", "60"))
    age = int(max_age or os.environ.get("SASES_REMOTE_COMMAND_MAX_AGE", "300"))
    threading.Thread(target=_loop, args=(max(15, seconds), max(30, age)),
                     name="remote-command-recovery", daemon=True).start()
    return True
