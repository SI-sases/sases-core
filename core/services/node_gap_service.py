"""Persistent node/capability gaps reported by the main AGI.

A gap is not a fake graph node: it is a requirement record that the main AGI
can inspect, the UI can display, and future node-authoring work can consume.
"""
from __future__ import annotations

import hashlib
import time

from core.db import db_cursor


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS node_gaps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_sases_id TEXT NOT NULL,
                graph_uid TEXT NOT NULL,
                conversation_id INTEGER,
                message TEXT NOT NULL,
                requirement TEXT NOT NULL DEFAULT '',
                error_code TEXT NOT NULL DEFAULT 'NODE_GAP',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


def record(owner_sases_id: str, graph_uid: str, message: str,
           conversation_id: int | None = None, requirement: str = "",
           error_code: str = "NODE_GAP") -> dict:
    ensure_schema()
    text = str(message or "").strip()
    if not owner_sases_id or not graph_uid or not text:
        raise ValueError("owner, graph and message are required")
    now = _now()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO node_gaps(owner_sases_id,graph_uid,conversation_id,message,"
            "requirement,error_code,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (str(owner_sases_id), str(graph_uid), conversation_id, text[:4000],
             str(requirement or "")[:2000], str(error_code or "NODE_GAP"),
             "open", now, now),
        )
        row_id = cur.lastrowid
    feedback_id = 0
    try:
        from . import feedback_inbox_service
        digest = hashlib.sha1(
            (str(owner_sases_id) + ":" + str(graph_uid) + ":" + text).encode("utf-8")
        ).hexdigest()[:16]
        feedback_id = feedback_inbox_service.add(
            conversation_id=conversation_id,
            source="node_graph",
            severity="P1",
            title="节点缺口：" + str(graph_uid),
            body=text[:4000],
            dedupe_key="node_gap:" + str(owner_sases_id) + ":" + str(graph_uid) + ":" + digest,
        )
    except Exception as exc:
        print("[node-gap] feedback failed: " + str(exc))
    return {"id": row_id, "owner_sases_id": owner_sases_id, "graph_uid": graph_uid,
            "conversation_id": conversation_id, "message": text[:4000],
            "requirement": str(requirement or "")[:2000], "error_code": str(error_code or "NODE_GAP"),
            "feedback_id": feedback_id,
            "status": "open", "created_at": now, "updated_at": now}


def list_open(owner_sases_id: str, graph_uid: str, limit: int = 20) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute(
            "SELECT id,owner_sases_id,graph_uid,conversation_id,message,requirement,"
            "error_code,status,created_at,updated_at FROM node_gaps "
            "WHERE owner_sases_id=? AND graph_uid=? AND status='open' "
            "ORDER BY id DESC LIMIT ?",
            (str(owner_sases_id), str(graph_uid), max(1, min(int(limit or 20), 100))),
        )
        return [dict(r) for r in cur.fetchall()]


def resolve(owner_sases_id: str, gap_id: int) -> bool:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE node_gaps SET status='resolved', updated_at=? "
            "WHERE id=? AND owner_sases_id=? AND status='open'",
            (_now(), int(gap_id), str(owner_sases_id)),
        )
        return bool(cur.rowcount)
