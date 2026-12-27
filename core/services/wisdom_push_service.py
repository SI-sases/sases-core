"""Push-wise Wisdom snapshots to registered Hive event receivers."""
from __future__ import annotations

import threading
import time

_started = False


def _ensure_schema(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS wisdom_push_peers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            owner_sases_id TEXT NOT NULL DEFAULT '',
            last_sent_revision TEXT NOT NULL DEFAULT '',
            last_push_at TEXT NOT NULL DEFAULT '',
            last_error TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            UNIQUE(url, owner_sases_id)
        )
    """)


def register_peer(url: str, owner_sases_id: str = "") -> dict:
    from core.db import db_cursor

    url = str(url or "").strip().rstrip("/")
    owner = str(owner_sases_id or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("peer url must start with http:// or https://")
    if not owner:
        raise ValueError("owner_sases_id required")
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    with db_cursor(commit=True) as cur:
        _ensure_schema(cur)
        cur.execute(
            "INSERT INTO wisdom_push_peers(url,owner_sases_id,enabled,created_at,last_push_at) "
            "VALUES(?,?,1,?,?) ON CONFLICT(url,owner_sases_id) DO UPDATE SET enabled=1,last_error=''",
            (url, owner, now, now),
        )
    start_watcher()
    return {"ok": True, "url": url, "owner_sases_id": owner}


def remove_peer(url: str, owner_sases_id: str = "") -> dict:
    from core.db import db_cursor

    url = str(url or "").strip().rstrip("/")
    owner = str(owner_sases_id or "").strip()
    with db_cursor(commit=True) as cur:
        _ensure_schema(cur)
        cur.execute(
            "DELETE FROM wisdom_push_peers WHERE url=? AND owner_sases_id=?",
            (url, owner),
        )
    return {"ok": True, "url": url, "owner_sases_id": owner}


def list_peers() -> list[dict]:
    from core.db import db_cursor

    with db_cursor() as cur:
        _ensure_schema(cur)
        rows = cur.execute(
            "SELECT url,owner_sases_id,last_sent_revision,last_push_at,last_error,enabled "
            "FROM wisdom_push_peers ORDER BY id"
        ).fetchall()
    return [dict(row) for row in rows]


def _event(owner: str, envelope: dict) -> dict:
    payload = envelope.get("snapshot") if isinstance(envelope, dict) else {}
    revision = str((payload or {}).get("revision") or "")
    event_id = "wisdom_snapshot:" + owner + ":" + revision
    return {
        "event_id": event_id,
        "idempotency_key": event_id,
        "aggregate_type": "wisdom_snapshot",
        "aggregate_id": owner,
        "sequence": int(time.time()),
        "origin_node": str(envelope.get("node_id") or ""),
        "protocol": "sases-credit-v1",
        "payload": envelope,
    }


def watch_once() -> dict:
    from core.db import db_cursor
    from . import hive_event_service, wisdom_snapshot_service

    pushed = 0
    errors = 0
    with db_cursor() as cur:
        _ensure_schema(cur)
        peers = [dict(row) for row in cur.execute(
            "SELECT * FROM wisdom_push_peers WHERE enabled=1 ORDER BY id"
        ).fetchall()]
    for peer in peers:
        owner = str(peer.get("owner_sases_id") or "")
        url = str(peer.get("url") or "")
        try:
            envelope = wisdom_snapshot_service.export_snapshot(owner)
            revision = str((envelope.get("snapshot") or {}).get("revision") or "")
            if not revision or revision == str(peer.get("last_sent_revision") or ""):
                continue
            event = _event(owner, envelope)
            try:
                hive_event_service.record_event(event)
                hive_event_service.enqueue(event)
            except Exception:
                pass
            ok = hive_event_service.deliver(url, event)
            with db_cursor(commit=True) as cur:
                if ok:
                    cur.execute(
                        "UPDATE wisdom_push_peers SET last_sent_revision=?,last_push_at=?,last_error='' "
                        "WHERE id=?",
                        (revision, time.strftime("%Y-%m-%dT%H:%M:%S"), int(peer["id"])),
                    )
                    pushed += 1
                else:
                    cur.execute(
                        "UPDATE wisdom_push_peers SET last_error=? WHERE id=?",
                        ("delivery failed", int(peer["id"])),
                    )
                    errors += 1
        except Exception as exc:
            with db_cursor(commit=True) as cur:
                cur.execute(
                    "UPDATE wisdom_push_peers SET last_error=? WHERE id=?",
                    (str(exc)[:300], int(peer["id"])),
                )
            errors += 1
    return {"peers": len(peers), "pushed": pushed, "errors": errors}


def _loop():
    while True:
        try:
            watch_once()
        except Exception:
            pass
        time.sleep(5)


def start_watcher() -> None:
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True).start()
