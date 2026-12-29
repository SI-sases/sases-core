"""User memory store (global and per-session)."""
from __future__ import annotations

import time

from core.db import db_cursor

SCOPES = {"global", "session", "device", "agent"}


def _device_id() -> str:
    import os
    return str(os.environ.get("SASES_NODE_ID") or "").strip()


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS memory_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                scope TEXT NOT NULL DEFAULT 'global',
                session_id INTEGER NOT NULL DEFAULT 0,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, scope, session_id, key)
            )
            """
        )
        cols = {r[1] for r in cur.execute("PRAGMA table_info(memory_entries)")}
        for name in ("device_id", "agent_id"):
            if name not in cols:
                cur.execute(f"ALTER TABLE memory_entries ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
        # Durable project memory. These tables are global project knowledge,
        # separate from chat-message memories, and are injected at agent start.
        cur.execute("""CREATE TABLE IF NOT EXISTS project_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        cur.execute("""CREATE TABLE IF NOT EXISTS execution_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL DEFAULT '',
            actor TEXT NOT NULL DEFAULT '',
            target TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL DEFAULT '',
            version TEXT NOT NULL DEFAULT '',
            result TEXT NOT NULL DEFAULT '',
            evidence TEXT NOT NULL DEFAULT '',
            rollback TEXT NOT NULL DEFAULT '',
            secret_ref TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )""")
        cur.execute("""CREATE TABLE IF NOT EXISTS runbooks (
            name TEXT PRIMARY KEY,
            steps TEXT NOT NULL,
            verification TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )""")
        cur.execute("""CREATE TABLE IF NOT EXISTS secret_refs (
            name TEXT PRIMARY KEY,
            provider TEXT NOT NULL DEFAULT '',
            reference TEXT NOT NULL,
            last_rotated TEXT NOT NULL DEFAULT ''
        )""")
        cur.execute("""CREATE TABLE IF NOT EXISTS version_registry (
            release TEXT PRIMARY KEY,
            git_commit TEXT NOT NULL DEFAULT '',
            sha256 TEXT NOT NULL DEFAULT '',
            target_node TEXT NOT NULL DEFAULT '',
            deployed_at TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 0,
            verified INTEGER NOT NULL DEFAULT 0
        )""")
        cur.execute("""CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL DEFAULT '',
            target TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL DEFAULT '',
            error TEXT NOT NULL DEFAULT '',
            evidence TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )""")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def list_memory(user_id: int, scope: str = "global", session_id: int | None = None,
                device_id: str | None = None, agent_id: str | None = None) -> list[dict]:
    ensure_schema()
    if scope not in SCOPES:
        raise ValueError("invalid scope")
    dev = (device_id if device_id is not None else _device_id())
    with db_cursor() as cur:
        if scope == "device":
            cur.execute(
                "SELECT id,scope,session_id,key,value,created_at,updated_at FROM memory_entries "
                "WHERE scope='device' AND device_id=? ORDER BY updated_at DESC", (dev,),
            )
        elif scope == "agent":
            cur.execute(
                "SELECT id,scope,session_id,key,value,created_at,updated_at FROM memory_entries "
                "WHERE user_id=? AND scope='agent' AND agent_id=? ORDER BY updated_at DESC",
                (user_id, agent_id or ""),
            )
        elif scope == "session":
            cur.execute(
                "SELECT id,scope,session_id,key,value,created_at,updated_at FROM memory_entries "
                "WHERE user_id=? AND scope='session' AND session_id=? ORDER BY updated_at DESC",
                (user_id, session_id),
            )
        else:
            cur.execute(
                "SELECT id,scope,session_id,key,value,created_at,updated_at FROM memory_entries "
                "WHERE user_id=? AND scope='global' AND session_id=0 ORDER BY updated_at DESC",
                (user_id,),
            )
        rows = cur.fetchall()
    return [
        {"id": r[0], "scope": r[1], "session_id": r[2],
         "key": (str(r[3]).split(":", 1)[1] if r[1] in ("agent", "device") and ":" in str(r[3]) else r[3]),
         "value": r[4], "created_at": r[5], "updated_at": r[6]}
        for r in rows
    ]


def set_memory(user_id: int, key: str, value: str, scope: str = "global",
               session_id: int | None = None, device_id: str | None = None,
               agent_id: str | None = None) -> dict:
    ensure_schema()
    if scope not in SCOPES:
        raise ValueError("invalid scope")
    if scope == "session" and not session_id:
        raise ValueError("session_id required")
    if scope in ("device", "agent") and not (device_id or agent_id or _device_id()):
        raise ValueError("device_id or agent_id required")
    now = _now()
    owner_id = 0 if scope == "device" else user_id
    dev = device_id if device_id is not None else _device_id()
    stored_key = key
    if scope == "agent":
        stored_key = str(agent_id or "") + ":" + str(key)
    elif scope == "device":
        stored_key = str(dev or "") + ":" + str(key)
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO memory_entries(user_id,scope,session_id,key,value,created_at,updated_at,device_id,agent_id) "
            "VALUES (?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(user_id,scope,session_id,key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, device_id=excluded.device_id, agent_id=excluded.agent_id",
            (owner_id, scope, session_id if scope == "session" else 0, stored_key, value, now, now,
             dev, agent_id or ""),
        )
        cur.execute(
            "SELECT id,scope,session_id,key,value,created_at,updated_at FROM memory_entries "
            "WHERE user_id=? AND scope=? AND session_id=? AND key=? AND device_id=? AND agent_id=?",
            (owner_id, scope, session_id if scope == "session" else 0, stored_key, dev, agent_id or ""),
        )
        r = cur.fetchone()
    return {"id": r[0], "scope": r[1], "session_id": r[2], "key": r[3],
            "value": r[4], "created_at": r[5], "updated_at": r[6]}


def delete_memory(user_id: int, memory_id: int) -> bool:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM memory_entries WHERE id=? AND user_id=?", (memory_id, user_id))
        return cur.rowcount > 0


def summarize_work_logs(user_id: int, hours: int = 6) -> int:
    """Store a bounded summary of recent work logs as global memory."""
    from datetime import datetime, timedelta
    cutoff = (datetime.now() - timedelta(hours=max(1, hours))).isoformat()
    with db_cursor() as cur:
        cur.execute(
            "SELECT id,agent_id,command,output,status,created_at FROM work_logs "
            "WHERE user_id=? AND created_at>=? ORDER BY id DESC LIMIT 50",
            (user_id, cutoff),
        )
        rows = cur.fetchall()
    if not rows:
        return 0
    lines = []
    for r in rows[:20]:
        task = str(r["command"] or r["agent_id"] or "")[:120]
        status = str(r["status"] or "")
        summary = str(r["output"] or "")[:160]
        lines.append(f"- {task} [{status}] {summary}".strip())
    value = "Recent work logs:\n" + "\n".join(lines)
    return int(set_memory(user_id, "work_summary", value)["id"])


def set_project_state(key: str, value: str) -> None:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO project_state(key,value,updated_at) VALUES(?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
                    (str(key), str(value), _now()))


def list_project_state(limit: int = 30) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        rows = cur.execute("SELECT key,value,updated_at FROM project_state ORDER BY updated_at DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def append_execution(action: str, target: str = "", result: str = "", evidence: str = "",
                     rollback: str = "", secret_ref: str = "", actor: str = "",
                     run_id: str = "", version: str = "") -> None:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO execution_ledger(run_id,actor,target,action,version,result,evidence,rollback,secret_ref,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (str(run_id), str(actor), str(target), str(action), str(version), str(result),
                     str(evidence), str(rollback), str(secret_ref), _now()))


def record_incident(error: str, target: str = "", action: str = "", run_id: str = "",
                    evidence: str = "") -> None:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO incidents(run_id,target,action,error,evidence,created_at) VALUES(?,?,?,?,?,?)",
                    (str(run_id), str(target), str(action), str(error)[:1000], str(evidence)[:1000], _now()))


def list_incidents(limit: int = 20) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        rows = cur.execute("SELECT * FROM incidents ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def list_executions(limit: int = 8) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        rows = cur.execute("SELECT * FROM execution_ledger ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def set_runbook(name: str, steps: str, verification: str = "") -> None:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO runbooks(name,steps,verification,updated_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(name) DO UPDATE SET steps=excluded.steps,verification=excluded.verification,updated_at=excluded.updated_at",
                    (str(name), str(steps), str(verification), _now()))


def set_secret_ref(name: str, reference: str, provider: str = "", last_rotated: str = "") -> None:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO secret_refs(name,provider,reference,last_rotated) VALUES(?,?,?,?) "
                    "ON CONFLICT(name) DO UPDATE SET provider=excluded.provider,reference=excluded.reference,last_rotated=excluded.last_rotated",
                    (str(name), str(provider), str(reference), str(last_rotated)))


def register_version(release: str, commit: str = "", sha256: str = "", target_node: str = "",
                     active: bool = False, verified: bool = False) -> None:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("INSERT INTO version_registry(release,git_commit,sha256,target_node,deployed_at,active,verified) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(release) DO UPDATE SET "
                    "git_commit=excluded.git_commit,sha256=excluded.sha256,target_node=excluded.target_node,"
                    "deployed_at=excluded.deployed_at,active=excluded.active,verified=excluded.verified",
                    (str(release), str(commit), str(sha256), str(target_node), _now(), 1 if active else 0, 1 if verified else 0))


def project_prompt(max_chars: int = 1600) -> str:
    states = list_project_state(20)
    ledger = list_executions(5)
    if not states and not ledger:
        return ""
    lines = ["## Project state (durable)", "Use this current state before relying on chat history."]
    used = 0
    for row in states:
        line = "- " + str(row.get("key")) + ": " + str(row.get("value")).replace("\n", " ")[:300]
        if used + len(line) > max_chars:
            break
        lines.append(line); used += len(line)
    if ledger:
        lines.append("Recent execution ledger:")
        for row in ledger:
            line = "- " + str(row.get("created_at")) + " " + str(row.get("action")) + " -> " + str(row.get("result")).replace("\n", " ")[:180]
            if used + len(line) > max_chars:
                break
            lines.append(line); used += len(line)
    return "\n".join(lines) if len(lines) > 2 else ""


def prompt_for(user_id: int, session_id: int | None = None, max_chars: int = 2000,
               device_id: str | None = None, agent_id: str | None = None) -> str:
    """Bounded prompt block: device main + user global + session + optional agent."""
    items = list_memory(user_id, "device", device_id=device_id)
    items += list_memory(user_id, "global")
    if agent_id:
        items += list_memory(user_id, "agent", agent_id=agent_id)
    if session_id:
        items += list_memory(user_id, "session", session_id)
    if not items:
        return project_prompt(max_chars)
    lines = ["## Saved memory", "Use only when relevant; do not repeat it verbatim."]
    used = 0
    for item in items[:30]:
        line = "- " + str(item["key"]) + ": " + str(item["value"]).replace("\n", " ")[:300]
        if used + len(line) > max_chars:
            break
        lines.append(line)
        used += len(line)
    block = "\n".join(lines) if len(lines) > 2 else ""
    remaining = max(0, max_chars - used)
    if remaining > 80:
        extra = project_prompt(remaining)
        if extra:
            block = (block + "\n\n" + extra) if block else extra
    return block


def recall(user_id: int, query: str, top_k: int = 3, memory_type: str | None = None) -> list[dict]:
    """Hybrid recall: FTS candidates + optional embedding rerank, with fallback."""
    query = str(query or "").strip()
    if not query and not memory_type:
        return []
    fts_scores = {}
    fts_rows = []
    try:
        from . import fts_service
        hits = fts_service.search_memory(user_id, query, top_k=max(10, top_k * 3),
                                         memory_type=memory_type) if query else []
        for rank, hit in enumerate(hits):
            mid = int(hit.get("id") or 0)
            if mid:
                fts_scores[mid] = 1.0 / (1.0 + rank)
                fts_rows.append(hit)
    except Exception as exc:
        print("[memory] fts recall failed: " + str(exc))

    vec_scores = {}
    query_vec = _embed_text(query) if query else None
    if query_vec is not None:
        try:
            import numpy as np
            from . import project_service
            sql = ("SELECT id,memory_type,content,tags,importance,embedding FROM safety_memory "
                   "WHERE user_id=? AND embedding IS NOT NULL")
            args = [user_id]
            if memory_type:
                sql += " AND memory_type=?"
                args.append(memory_type)
            sql += " ORDER BY id DESC LIMIT 1000"
            with db_cursor() as cur:
                cur.execute(sql, args)
                rows = cur.fetchall()
            for row in rows:
                emb = project_service._blob_to_embed(row["embedding"])
                sim = project_service._cosine_sim(query_vec, emb)
                if sim >= 0.28:
                    vec_scores[int(row["id"])] = float(sim)
        except Exception as exc:
            print("[memory] vector recall failed: " + str(exc))

    if vec_scores:
        all_ids = set(vec_scores) | set(fts_scores)
        out = []
        for mid in all_ids:
            v = vec_scores.get(mid, 0.0)
            f = fts_scores.get(mid, 0.0)
            score = 0.7 * v + 0.3 * f
            row = None
            for item in fts_rows:
                if int(item.get("id") or 0) == mid:
                    row = dict(item)
                    break
            if row is None:
                try:
                    with db_cursor() as cur:
                        cur.execute("SELECT id,memory_type,content,tags,importance FROM safety_memory WHERE id=? AND user_id=?",
                                    (mid, user_id))
                        rr = cur.fetchone()
                    row = dict(rr) if rr else None
                except Exception:
                    row = None
            if row:
                row["score"] = round(score, 4)
                row["vector_score"] = round(v, 4)
                out.append(row)
        out.sort(key=lambda x: x.get("score", 0), reverse=True)
        return out[:top_k]

    if fts_rows:
        return fts_rows[:top_k]

    try:
        with db_cursor() as cur:
            sql = ("SELECT id,memory_type,content,tags,importance FROM safety_memory WHERE user_id=?")
            args = [user_id]
            if memory_type:
                sql += " AND memory_type=?"
                args.append(memory_type)
            sql += " ORDER BY id DESC LIMIT ?"
            args.append(max(1, int(top_k) * 4))
            cur.execute(sql, args)
            rows = cur.fetchall()
        out = []
        needle = query.lower()
        for row in rows:
            text = str(row["content"] or "")
            score = 1.0 if needle in text.lower() else 0.2
            out.append({"id": row["id"], "memory_type": row["memory_type"],
                        "content": text, "tags": row["tags"],
                        "importance": row["importance"], "score": score})
        out.sort(key=lambda x: (x["score"], x["importance"] or 0), reverse=True)
        return out[:top_k]
    except Exception as exc:
        print("[memory] fallback recall failed: " + str(exc))
        return []


def backfill_embeddings(user_id: int | None = None, limit: int = 200) -> int:
    with db_cursor() as cur:
        if user_id is None:
            cur.execute("SELECT id,content FROM safety_memory WHERE embedding IS NULL ORDER BY id LIMIT ?", (int(limit),))
        else:
            cur.execute("SELECT id,content FROM safety_memory WHERE embedding IS NULL AND user_id=? ORDER BY id LIMIT ?", (int(user_id), int(limit)))
        rows = cur.fetchall()
    done = 0
    for row in rows:
        if _set_embedding(int(row["id"]), str(row["content"] or "")):
            done += 1
    return done


def recall_by_type(user_id: int, memory_type: str, top_k: int = 3) -> list[dict]:
    return recall(user_id, "", top_k=top_k, memory_type=memory_type)


def _embed_text(text: str):
    try:
        from . import project_service
        vec = project_service._get_embedder().get_embedding(str(text or "")[:2000])
        return vec[0] if hasattr(vec, "__len__") else vec
    except Exception:
        pass
    try:
        from . import knowledge_service
        return knowledge_service._api_embed(str(text or "")[:2000])
    except Exception:
        return None


def _set_embedding(memory_id: int, text: str) -> bool:
    try:
        from . import project_service
        vec = _embed_text(text)
        if vec is None:
            return False
        blob = project_service._embed_to_blob(vec)
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE safety_memory SET embedding=?, embedding_model=?, embedding_at=? WHERE id=?",
                        (blob, "local-or-api", _now(), int(memory_id)))
        return True
    except Exception:
        return False


def remember(user_id: int, memory_type: str, content: str, task_id=None,
             importance: float = 0.5, tags: str = "", agent_id: str = "",
             group_id: int | None = None, **kwargs) -> int:
    """Write a safety_memory row; compatible with legacy callers."""
    import json
    text = str(content or "").strip()
    if not text:
        return 0
    payload = {"task_id": task_id} if task_id else {}
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO safety_memory(memory_type,content,full_data,agent_id,user_id,"
            "group_id,importance,tags) VALUES(?,?,?,?,?,?,?,?)",
            (str(memory_type or "note"), text[:20000],
             json.dumps(payload, ensure_ascii=False), str(agent_id or ""), int(user_id),
             group_id, float(importance or 0.5), str(tags or "")),
        )
        memory_id = int(cur.lastrowid)
    _set_embedding(memory_id, text)
    return memory_id
