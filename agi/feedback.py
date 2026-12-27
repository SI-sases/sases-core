"""One consolidated feedback message for the commander."""
from __future__ import annotations

import sqlite3
import time

from . import agents, approvals, clients, escalation, incidents, notifications


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS agi_feedback_outbox ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, correlation_id TEXT, incident_id INTEGER, "
        "severity TEXT, message TEXT, requires_approval INTEGER DEFAULT 0, approval_id INTEGER, "
        "client_id TEXT, tenant_id TEXT, task_id TEXT, agent_id TEXT, parent_run_id TEXT, "
        "envelope_json TEXT, "
        "user_delivered_at INTEGER, dsh_delivered_at INTEGER, acked_at INTEGER, created_at INTEGER NOT NULL)"
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(agi_feedback_outbox)")}
    for name in ("client_id", "tenant_id", "task_id", "agent_id", "parent_run_id", "envelope_json"):
        if name not in cols:
            conn.execute(f"ALTER TABLE agi_feedback_outbox ADD COLUMN {name} TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uniq_feedback_correlation "
        "ON agi_feedback_outbox(correlation_id) WHERE correlation_id IS NOT NULL"
    )
    conn.commit()


def _count(conn: sqlite3.Connection, sql: str, args=()) -> int:
    row = conn.execute(sql, args).fetchone()
    return int(row[0] or 0) if row else 0


def summary(conn: sqlite3.Connection, limit: int = 5) -> dict:
    agents.ensure_schema(conn)
    incidents.ensure_schema(conn)
    approvals.ensure_schema(conn)
    failed = conn.execute(
        "SELECT name,agent_id,substr(result_json,1,160) FROM agi_agents "
        "WHERE status='failed' ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
    escalated = incidents.list_by_status(conn, "escalated", limit)
    blocked = conn.execute(
        "SELECT name,agent_id,progress FROM agi_agents "
        "WHERE status='blocked' ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
    pending = approvals.list_pending(conn, limit)
    failed_total = _count(conn, "SELECT COUNT(*) FROM agi_agents WHERE status='failed'")
    escalated_total = _count(conn, "SELECT COUNT(*) FROM agi_incidents WHERE status='escalated'")
    blocked_total = _count(conn, "SELECT COUNT(*) FROM agi_agents WHERE status='blocked'")
    pending_total = _count(conn, "SELECT COUNT(*) FROM agi_approvals WHERE status='pending'")
    oldest = conn.execute(
        "SELECT MIN(created_at) FROM agi_approvals WHERE status='pending'"
    ).fetchone()
    oldest_age_h = 0
    if oldest and oldest[0]:
        oldest_age_h = max(0, int((time.time() - int(oldest[0])) // 3600))
    lines = []
    if failed:
        lines.append(f"失败任务（共 {failed_total} 条）：")
        for row in failed:
            lines.append(f"- {row[0]} ({row[1]}) {row[2]}")
    if escalated:
        lines.append(f"已升级（共 {escalated_total} 条）：")
        for row in escalated:
            lines.append(f"- #{row['id']} {row['failure_type']} {row['agent_id']}")
    if blocked:
        lines.append(f"被阻塞（共 {blocked_total} 条）：")
        for row in blocked:
            lines.append(f"- {row[0]} ({row[1]}) {row[2] or ''}")
    if pending:
        lines.append(f"待处理审批（共 {pending_total} 条，最老约 {oldest_age_h} 小时）：")
        for row in pending:
            lines.append(f"- #{row['id']} {row.get('description') or row.get('tool')}")
    return {"ok": True, "message": "\n".join(lines), "failed": failed_total,
            "escalated": escalated_total, "blocked": blocked_total,
            "pending": pending_total, "pending_oldest_age_hours": oldest_age_h}


def publish(conn: sqlite3.Connection, conversation_id: int | None = None,
            severity: str = "high", incident_id: int = 0,
            correlation_id: str = "", approval_id: int = 0) -> int:
    ensure_schema(conn)
    data = summary(conn)
    if not data["message"]:
        return 0
    message = "SASES 需要你处理\n\n" + data["message"]
    corr = correlation_id or (f"incident:{incident_id}" if incident_id else "")
    if corr:
        row = conn.execute("SELECT id FROM agi_feedback_outbox WHERE correlation_id=?",
                           (corr,)).fetchone()
        if row:
            return int(row[0])
    cur = conn.execute(
        "INSERT INTO agi_feedback_outbox(correlation_id,incident_id,severity,message,"
        "requires_approval,approval_id,created_at) VALUES(?,?,?,?,?,?,strftime('%s','now'))",
        (corr, int(incident_id or 0), severity, message, 1 if approval_id else 0,
         int(approval_id or 0)))
    conn.commit()
    notifications.create_dedup(conn, message, conversation_id, severity, cooldown=300)
    return int(cur.lastrowid)


def report(conn: sqlite3.Connection, node_id: str, message: str,
           severity: str = "high", correlation_id: str = "",
           client_id: str = "", tenant_id: str = "",
           task_id: str = "", agent_id: str = "", parent_run_id: str = "",
           envelope: dict | None = None) -> int:
    ensure_schema(conn)
    if client_id and not clients.allow_report(conn, client_id):
        return 0
    corr = correlation_id or f"node:{node_id}:{int(time.time())}"
    row = conn.execute("SELECT id FROM agi_feedback_outbox WHERE correlation_id=?", (corr,)).fetchone()
    if row:
        return int(row[0])
    import json as _json
    cur = conn.execute(
        "INSERT INTO agi_feedback_outbox(correlation_id,incident_id,severity,message,"
        "client_id,tenant_id,task_id,agent_id,parent_run_id,envelope_json,created_at) "
        "VALUES(?,0,?,?,?,?,?,?,?,?,strftime('%s','now'))",
        (corr, severity, message, client_id, tenant_id, task_id, agent_id, parent_run_id,
         _json.dumps(envelope, ensure_ascii=False) if envelope is not None else None))
    conn.commit()
    if client_id:
        clients.audit(conn, client_id, tenant_id, "report")
    notifications.create_dedup(conn, message, None, severity, cooldown=300)
    return int(cur.lastrowid)


def pending(conn: sqlite3.Connection, channel: str = "dsh", limit: int = 20) -> list[dict]:
    ensure_schema(conn)
    mark = "dsh_delivered_at" if channel == "dsh" else "user_delivered_at"
    rows = conn.execute(
        f"SELECT id,correlation_id,incident_id,severity,message,requires_approval,approval_id,created_at,client_id,tenant_id,"
        f"task_id,agent_id,parent_run_id,envelope_json "
        f"FROM agi_feedback_outbox WHERE acked_at IS NULL AND {mark} IS NULL "
        f"ORDER BY id LIMIT ?", (max(1, min(limit, 100)),)).fetchall()
    keys = ("id", "correlation_id", "incident_id", "severity", "message",
            "requires_approval", "approval_id", "created_at", "client_id", "tenant_id",
            "task_id", "agent_id", "parent_run_id", "envelope_json")
    return [dict(zip(keys, row)) for row in rows]


def mark_delivered(conn: sqlite3.Connection, ids: list[int], channel: str = "dsh") -> None:
    if not ids:
        return
    ensure_schema(conn)
    mark = "dsh_delivered_at" if channel == "dsh" else "user_delivered_at"
    marks = ",".join("?" for _ in ids)
    conn.execute(f"UPDATE agi_feedback_outbox SET {mark}=strftime('%s','now') "
                 f"WHERE id IN ({marks})", [int(i) for i in ids])
    conn.commit()


def ack(conn: sqlite3.Connection, ids: list[int]) -> int:
    if not ids:
        return 0
    ensure_schema(conn)
    marks = ",".join("?" for _ in ids)
    cur = conn.execute(f"UPDATE agi_feedback_outbox SET acked_at=strftime('%s','now') "
                       f"WHERE acked_at IS NULL AND id IN ({marks})", [int(i) for i in ids])
    conn.commit()
    return int(cur.rowcount)


def resolve(conn: sqlite3.Connection, escalation_id: int) -> bool:
    return escalation.resolve(conn, escalation_id)
