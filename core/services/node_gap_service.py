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
        for name, ddl in (
            ("decision", "TEXT NOT NULL DEFAULT 'pending'"),
            ("decision_note", "TEXT NOT NULL DEFAULT ''"),
            ("decided_at", "TEXT NOT NULL DEFAULT ''"),
        ):
            try:
                cur.execute("ALTER TABLE node_gaps ADD COLUMN " + name + " " + ddl)
            except Exception:
                pass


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
        requirement_text = str(requirement or "").strip()
        digest = hashlib.sha1(
            (str(owner_sases_id) + ":" + str(graph_uid) + ":" + requirement_text + ":" + text).encode("utf-8")
        ).hexdigest()[:16]
        feedback_body = (requirement_text + "\n" + text).strip() if requirement_text else text
        feedback_id = feedback_inbox_service.add(
            conversation_id=conversation_id,
            source="node_graph",
            severity="P1",
            title="节点缺口：" + str(graph_uid),
            body=feedback_body[:4000],
            dedupe_key="node_gap:" + str(owner_sases_id) + ":" + str(graph_uid) + ":" + digest,
        )
    except Exception as exc:
        print("[node-gap] feedback failed: " + str(exc))
    return {"id": row_id, "owner_sases_id": owner_sases_id, "graph_uid": graph_uid,
            "conversation_id": conversation_id, "message": text[:4000],
            "requirement": str(requirement or "")[:2000], "error_code": str(error_code or "NODE_GAP"),
            "feedback_id": feedback_id,
            "decision": "pending", "decision_note": "", "decided_at": "",
            "status": "open", "created_at": now, "updated_at": now}


def list_open(owner_sases_id: str, graph_uid: str, limit: int = 20) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute(
            "SELECT id,owner_sases_id,graph_uid,conversation_id,message,requirement,"
            "error_code,status,decision,decision_note,decided_at,created_at,updated_at FROM node_gaps "
            "WHERE owner_sases_id=? AND graph_uid=? AND status='open' "
            "ORDER BY id DESC LIMIT ?",
            (str(owner_sases_id), str(graph_uid), max(1, min(int(limit or 20), 100))),
        )
        return [dict(r) for r in cur.fetchall()]


DECISIONS = ("pending", "existing_node", "compose_subgraph", "request_new_node", "defer")


def decide(owner_sases_id: str, graph_uid: str, gap_id: int, decision: str,
           note: str = "") -> dict:
    ensure_schema()
    value = str(decision or "").strip().lower()
    if value not in DECISIONS:
        raise ValueError("invalid node gap decision")
    with db_cursor(commit=True) as cur:
        row = cur.execute(
            "SELECT id FROM node_gaps WHERE id=? AND owner_sases_id=? AND graph_uid=? AND status='open'",
            (int(gap_id), str(owner_sases_id), str(graph_uid)),
        ).fetchone()
        if not row:
            raise KeyError("node gap not found")
        now = _now()
        cur.execute(
            "UPDATE node_gaps SET decision=?, decision_note=?, decided_at=?, updated_at=? "
            "WHERE id=? AND owner_sases_id=? AND graph_uid=?",
            (value, str(note or "")[:2000], now, now, int(gap_id),
             str(owner_sases_id), str(graph_uid)),
        )
        out = cur.execute(
            "SELECT id,owner_sases_id,graph_uid,conversation_id,message,requirement,"
            "error_code,status,decision,decision_note,decided_at,created_at,updated_at "
            "FROM node_gaps WHERE id=?",
            (int(gap_id),),
        ).fetchone()
        return dict(out)


def resolve(owner_sases_id: str, gap_id: int) -> bool:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE node_gaps SET status='resolved', updated_at=? "
            "WHERE id=? AND owner_sases_id=? AND status='open'",
            (_now(), int(gap_id), str(owner_sases_id)),
        )
        return bool(cur.rowcount)
