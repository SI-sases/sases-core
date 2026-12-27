"""Client remote operations queue (allowlisted, no arbitrary shell)."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from typing import Any

from core.db import db_cursor

ALLOWED_ACTIONS = {
    "status",
    "gpu_status",
    "update_client",
    "start_client",
    "stop_client",
    "restart_client",
    "install_wireguard",
    "import_tunnel",
    "capture_screen",
    "node_graphs_status",
    "target_identity",
    "show_target_marker",
    "scheduled_debug",
    "scheduled_run",
    "scheduled_create",
    "main_agi_task",
}

LEASE_SECONDS = 60
MAX_ATTEMPTS = 3


class ClientOpsError(Exception):
    pass


def _now() -> str:
    return datetime.utcnow().isoformat()


def _ensure_client_columns() -> None:
    with db_cursor(commit=True) as cur:
        for table in ("client_operations", "client_agent_events"):
            cols = {r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()}
            if cols and "client_device_id" not in cols:
                try:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN client_device_id TEXT")
                except Exception:
                    pass


def touch_agent(node_id: str, client_device_id: str = "") -> None:
    """Record an agent liveness heartbeat from its polling claim call.

    The agent polls every few seconds, so a server-side heartbeat is more
    reliable than asking the client to post another event.  Throttle writes to
    one per minute per node and never fail the claim path on telemetry errors.
    """
    if not node_id:
        return
    try:
        _ensure_client_columns()
        with db_cursor(commit=True) as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS client_agent_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                node_id TEXT NOT NULL, client_device_id TEXT, event_type TEXT NOT NULL,
                message TEXT, payload TEXT, created_at TEXT NOT NULL)""")
            last = cur.execute(
                "SELECT created_at FROM client_agent_events WHERE node_id=? AND event_type='heartbeat' "
                "ORDER BY id DESC LIMIT 1", (str(node_id),)).fetchone()
            now = datetime.utcnow()
            if last:
                try:
                    seen = datetime.fromisoformat(str(last["created_at"]))
                    if (now - seen).total_seconds() < 60:
                        return
                except (TypeError, ValueError):
                    pass
            cur.execute(
                "INSERT INTO client_agent_events(node_id,client_device_id,event_type,message,payload,created_at) "
                "VALUES (?,?,?,?,?,?)",
                (str(node_id), str(client_device_id or node_id), "heartbeat",
                 "client_ops_agent polling", json.dumps({"source": "claim"}, ensure_ascii=False),
                 now.isoformat()),
            )
    except Exception:
        return


def enqueue(
    node_id: str,
    action: str,
    payload: dict | None = None,
    requested_by: int | None = None,
    idempotency_key: str | None = None,
    client_device_id: str = "",
) -> dict[str, Any]:
    if action not in ALLOWED_ACTIONS:
        raise ClientOpsError(f"action not allowed: {action}")
    if not node_id:
        raise ClientOpsError("node_id required")
    _ensure_client_columns()
    if idempotency_key:
        with db_cursor() as cur:
            row = cur.execute(
                "SELECT id, status FROM client_operations WHERE idempotency_key=? "
                "ORDER BY id DESC LIMIT 1",
                (idempotency_key,),
            ).fetchone()
        if row:
            return {"id": row["id"], "node_id": node_id, "action": action, "status": row["status"]}
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO client_operations(node_id, client_device_id, action, payload, status, requested_by, "
            "created_at, attempts, idempotency_key) VALUES (?,?,?,?, 'pending', ?, ?, 0, ?)",
            (node_id, client_device_id or node_id, action, json.dumps(payload or {}, ensure_ascii=False), requested_by, _now(), idempotency_key),
        )
        op_id = cur.lastrowid
    return {"id": op_id, "node_id": node_id, "client_device_id": client_device_id or node_id, "action": action, "status": "pending"}


def claim_next(node_id: str) -> dict[str, Any] | None:
    now = datetime.utcnow()
    now_text = now.isoformat()
    lease_until = (now + timedelta(seconds=LEASE_SECONDS)).isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE client_operations SET status='failed', finished_at=?, lease_until=NULL "
            "WHERE status='running' AND lease_until IS NOT NULL AND lease_until < ? "
            "AND attempts >= ?",
            (now_text, now_text, MAX_ATTEMPTS),
        )
        cur.execute(
            "UPDATE client_operations SET status='pending', lease_until=NULL "
            "WHERE status='running' AND lease_until IS NOT NULL AND lease_until < ? "
            "AND attempts < ?",
            (now_text, MAX_ATTEMPTS),
        )
        row = cur.execute(
            "SELECT * FROM client_operations WHERE node_id=? AND status='pending' "
            "ORDER BY id LIMIT 1",
            (node_id,),
        ).fetchone()
        if not row:
            return None
        changed = cur.execute(
            "UPDATE client_operations SET status='running', started_at=COALESCE(started_at, ?), "
            "attempts=attempts+1, lease_until=? WHERE id=? AND status='pending'",
            (now_text, lease_until, row["id"]),
        ).rowcount
        if not changed:
            return None
        updated = cur.execute("SELECT * FROM client_operations WHERE id=?", (row["id"],)).fetchone()
    item = dict(updated)
    try:
        item["payload"] = json.loads(item.get("payload") or "{}")
    except (TypeError, ValueError):
        item["payload"] = {}
    return item


def complete(op_id: int, status: str, result: Any = None) -> bool:
    if status not in ("done", "failed"):
        raise ClientOpsError("status must be done/failed")
    with db_cursor(commit=True) as cur:
        changed = cur.execute(
            "UPDATE client_operations SET status=?, finished_at=?, lease_until=NULL, result=? WHERE id=?",
            (status, _now(), json.dumps(result, ensure_ascii=False) if result is not None else None, op_id),
        ).rowcount
    return bool(changed)


def list_operations(node_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    sql = "SELECT * FROM client_operations"
    args: list[Any] = []
    if node_id:
        sql += " WHERE node_id=?"
        args.append(node_id)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(int(limit), 100)))
    with db_cursor() as cur:
        rows = cur.execute(sql, args).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        for key in ("payload", "result"):
            try:
                item[key] = json.loads(item[key]) if item.get(key) else None
            except (TypeError, ValueError):
                pass
        result.append(item)
    return result


def record_event(node_id: str, event_type: str, message: str = "", payload: dict | None = None,
                 client_device_id: str = "") -> None:
    _ensure_client_columns()
    with db_cursor(commit=True) as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS client_agent_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            node_id TEXT NOT NULL, client_device_id TEXT, event_type TEXT NOT NULL,
            message TEXT, payload TEXT, created_at TEXT NOT NULL)""")
        cur.execute("INSERT INTO client_agent_events(node_id,client_device_id,event_type,message,payload,created_at) VALUES (?,?,?,?,?,?)",
                    (str(node_id), str(client_device_id or node_id), str(event_type), str(message)[:1000], json.dumps(payload or {}, ensure_ascii=False), _now()))


def list_events(node_id: str | None = None, limit: int = 50) -> list[dict]:
    _ensure_client_columns()
    with db_cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS client_agent_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            node_id TEXT NOT NULL, client_device_id TEXT, event_type TEXT NOT NULL,
            message TEXT, payload TEXT, created_at TEXT NOT NULL)""")
        if node_id:
            cur.execute("SELECT * FROM client_agent_events WHERE node_id=? ORDER BY id DESC LIMIT ?", (node_id, int(limit)))
        else:
            cur.execute("SELECT * FROM client_agent_events ORDER BY id DESC LIMIT ?", (int(limit),))
        return [dict(r) for r in cur.fetchall()]
