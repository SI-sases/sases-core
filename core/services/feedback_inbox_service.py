"""Unified feedback inbox for chat/main-AGI projection."""
from __future__ import annotations

import time
from core.db import db_cursor


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS feedback_inbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER,
                source TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'P2',
                title TEXT NOT NULL,
                body TEXT,
                status TEXT NOT NULL DEFAULT 'unread',
                dedupe_key TEXT UNIQUE,
                created_at TEXT NOT NULL,
                delivered_at TEXT,
                resolved_at TEXT
            )
            """
        )

# Read-time triage metadata.  Storage stays in feedback_inbox; audit tables
# (agent_feedback/task_feedback/subagent_reports) remain untouched.
_SOURCE_TRIAGE = {
    "subagent": ("main_agi", "execution"),
    "run_trace": ("main_agi", "execution"),
    "trace": ("main_agi", "execution"),
    "node_graph": ("main_agi", "node_graph"),
    "customer": ("main_agi", "customer"),
    "hive": ("dsh", "hive"),
    "hive_alert": ("dsh", "hive"),
    "incident": ("dsh", "incident"),
    "node_health": ("dsh", "infrastructure"),
    "agent": ("main_agi", "execution"),
}


def triage(item: dict) -> dict:
    source = str((item or {}).get("source") or "agent").strip().lower()
    owner, category = _SOURCE_TRIAGE.get(source, ("main_agi", "execution"))
    return {"owner": owner, "category": category}


def _with_triage(row) -> dict:
    item = dict(row)
    item.update(triage(item))
    return item


def add(conversation_id=None, source="agent", severity="P2", title="", body="",
        dedupe_key="") -> int:
    ensure_schema()
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT OR IGNORE INTO feedback_inbox"
            "(conversation_id,source,severity,title,body,status,dedupe_key,created_at) "
            "VALUES (?,?,?,?,?,'unread',?,?)",
            (int(conversation_id) if conversation_id else None, str(source or "agent"),
             str(severity or "P2"), str(title or "反馈")[:300], str(body or "")[:4000],
             str(dedupe_key or ""), now),
        )
        row_id = int(cur.lastrowid or 0)
        if not row_id and dedupe_key:
            row = cur.execute(
                "SELECT id FROM feedback_inbox WHERE dedupe_key=?",
                (str(dedupe_key),),
            ).fetchone()
            row_id = int(row[0]) if row else 0
        return row_id


def pending(conversation_id=None, limit=20) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        if conversation_id:
            cur.execute(
                "SELECT * FROM feedback_inbox WHERE conversation_id=? AND status='unread' "
                "ORDER BY id LIMIT ?", (int(conversation_id), int(limit)))
        else:
            cur.execute(
                "SELECT * FROM feedback_inbox WHERE status='unread' ORDER BY id LIMIT ?",
                (int(limit),))
        return [_with_triage(r) for r in cur.fetchall()]


def mark_delivered(ids) -> int:
    if not ids:
        return 0
    ensure_schema()
    marks = ",".join("?" for _ in ids)
    with db_cursor(commit=True) as cur:
        cur.execute(
            f"UPDATE feedback_inbox SET status='delivered', delivered_at=CURRENT_TIMESTAMP "
            f"WHERE status='unread' AND id IN ({marks})", [int(i) for i in ids])
        return int(cur.rowcount)


def resolve(feedback_id) -> bool:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE feedback_inbox SET status='resolved', resolved_at=CURRENT_TIMESTAMP "
            "WHERE id=?", (int(feedback_id),))
        return cur.rowcount > 0

def recent(limit=20) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute(
            "SELECT * FROM feedback_inbox WHERE status<>'resolved' ORDER BY id DESC LIMIT ?",
            (int(limit),))
        return [_with_triage(r) for r in cur.fetchall()]


_SOURCE_LABELS = {
    "subagent": "子 AGI",
    "run_trace": "运行轨迹",
    "node_graph": "节点图",
    "hive": "Hive",
    "hive_alert": "Hive 告警",
    "customer": "客户反馈",
    "incident": "事故",
    "trace": "运行轨迹",
}
_SEVERITY_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "info": 4}


def grouped_recent(limit=20) -> list[dict]:
    """Aggregate non-resolved feedback by source and severity for display."""
    ensure_schema()
    with db_cursor() as cur:
        cur.execute(
            "SELECT * FROM feedback_inbox WHERE status<>'resolved' ORDER BY id DESC LIMIT 2000")
        rows = [_with_triage(r) for r in cur.fetchall()]
    groups = {}
    for item in rows:
        source = str(item.get("source") or "agent")
        severity = str(item.get("severity") or "P2")
        key = (source, severity)
        group = groups.setdefault(key, {"count": 0, "latest": item})
        group["count"] += 1
    out = []
    for (source, severity), group in groups.items():
        latest = dict(group["latest"])
        count = group["count"]
        owner = latest.get("owner") or "main_agi"
        category = latest.get("category") or "execution"
        label = _SOURCE_LABELS.get(source, source)
        latest["count"] = count
        latest["owner"] = owner
        latest["category"] = category
        latest["group_key"] = f"{source}:{severity}"
        if count > 1:
            latest["title"] = f"{label} ×{count}"
            latest["body"] = "最近: " + str(latest.get("title") or "") + " — " + str(latest.get("body") or "")
        out.append(latest)
    out.sort(key=lambda x: (_SEVERITY_RANK.get(str(x.get("severity") or "P2"), 9),
                            -int(x.get("count") or 1), -int(x.get("id") or 0)))
    return out[:max(1, int(limit))]
