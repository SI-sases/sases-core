"""Account-scoped multi-device sync control plane.

The service stores opaque collection entities and an append-only change log.
It deliberately does not project into business tables yet; clients and later
phases consume /sync/bootstrap and /sync/changes.
"""
from __future__ import annotations

import json
import time
from typing import Any

from core.db import db_cursor

ALLOWED_COLLECTIONS = {
    "profile", "settings", "models", "agents", "devices", "friends",
    "groups", "conversations", "messages", "memory", "schedules",
    "node_graphs", "files",
}
SECRET_KEYS = {
    "api_key", "api_key_encrypted", "password", "password_hash", "secret",
    "token", "access_token", "refresh_token", "private_key", "ed25519_private_key",
    "jwt_secret",
}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sync_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                collection TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                device_id TEXT NOT NULL,
                op TEXT NOT NULL,
                payload TEXT,
                revision INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_sync_changes_account ON sync_changes(account_id, id)")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sync_entities (
                account_id INTEGER NOT NULL,
                collection TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                device_id TEXT,
                revision INTEGER NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0,
                payload TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(account_id, collection, entity_id)
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sync_cursors (
                account_id INTEGER NOT NULL,
                device_id TEXT NOT NULL,
                last_revision INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(account_id, device_id)
            )
        """)


def _has_secret(value: Any, path: str = "") -> str | None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_l = str(key).lower()
            if key_l in SECRET_KEYS or "private_key" in key_l or key_l.endswith("_secret"):
                return path + "." + str(key) if path else str(key)
            found = _has_secret(item, (path + "." + str(key)).strip("."))
            if found:
                return found
    elif isinstance(value, list):
        for i, item in enumerate(value):
            found = _has_secret(item, f"{path}[{i}]")
            if found:
                return found
    return None


def _validate_change(change: dict, device_id: str) -> tuple[str, str, str, dict]:
    if not device_id:
        raise ValueError("device_id required")
    if not isinstance(change, dict):
        raise ValueError("invalid change")
    collection = str(change.get("collection") or "").strip()
    entity_id = str(change.get("entity_id") or "").strip()
    op = str(change.get("op") or "upsert").lower()
    if collection not in ALLOWED_COLLECTIONS:
        raise ValueError("collection not allowed: " + collection)
    if not entity_id:
        raise ValueError("entity_id required")
    if op not in ("upsert", "delete"):
        raise ValueError("op must be upsert or delete")
    payload = change.get("payload") or {}
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    secret = _has_secret(payload)
    if secret:
        raise ValueError("secret field must not be synced: " + secret)
    if op == "delete":
        payload = {}
    return collection, entity_id, op, payload


def push(account_id: int, device_id: str, changes: list[dict]) -> dict:
    ensure_schema()
    if not isinstance(changes, list) or len(changes) > 200:
        raise ValueError("changes must be a list of at most 200 items")
    if not device_id:
        raise ValueError("device_id required")
    applied = 0
    skipped = 0
    max_revision = 0
    with db_cursor(commit=True) as cur:
        row = cur.execute("SELECT COALESCE(MAX(id),0) AS rev FROM sync_changes WHERE account_id=?",
                          (account_id,)).fetchone()
        max_revision = int(row["rev"] if row else 0)
        for raw in changes:
            collection, entity_id, op, payload = _validate_change(raw, device_id)
            existing = cur.execute(
                "SELECT device_id,deleted,payload FROM sync_entities "
                "WHERE account_id=? AND collection=? AND entity_id=?",
                (account_id, collection, entity_id),
            ).fetchone()
            if existing:
                try:
                    old_payload = json.loads(existing["payload"] or "{}")
                except (TypeError, ValueError):
                    old_payload = {}
                same_payload = old_payload == payload
                if (op == "upsert" and not existing["deleted"] and existing["device_id"] == device_id
                        and same_payload):
                    skipped += 1
                    continue
                if op == "delete" and existing["deleted"]:
                    skipped += 1
                    continue
            cur.execute(
                "INSERT INTO sync_changes(account_id,collection,entity_id,device_id,op,payload,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (account_id, collection, entity_id, device_id, op,
                 json.dumps(payload, ensure_ascii=False), _now()),
            )
            revision = int(cur.lastrowid)
            cur.execute("UPDATE sync_changes SET revision=? WHERE id=?", (revision, revision))
            cur.execute(
                "INSERT INTO sync_entities(account_id,collection,entity_id,device_id,revision,deleted,payload,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(account_id,collection,entity_id) DO UPDATE SET "
                "device_id=excluded.device_id,revision=excluded.revision,deleted=excluded.deleted,"
                "payload=excluded.payload,updated_at=excluded.updated_at",
                (account_id, collection, entity_id, device_id, revision, 1 if op == "delete" else 0,
                 json.dumps(payload, ensure_ascii=False), _now()),
            )
            cur.execute(
                "INSERT INTO sync_cursors(account_id,device_id,last_revision,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(account_id,device_id) DO UPDATE SET last_revision=excluded.last_revision,updated_at=excluded.updated_at",
                (account_id, device_id, revision, _now()),
            )
            applied += 1
            max_revision = revision
    return {"account_id": account_id, "revision": max_revision, "applied": applied, "skipped": skipped}


def changes(account_id: int, since: int = 0, limit: int = 100) -> list[dict]:
    ensure_schema()
    limit = max(1, min(int(limit or 100), 200))
    with db_cursor() as cur:
        cur.execute(
            "SELECT id,collection,entity_id,device_id,op,payload,revision,created_at "
            "FROM sync_changes WHERE account_id=? AND id>? ORDER BY id LIMIT ?",
            (int(account_id), max(0, int(since or 0)), limit),
        )
        rows = cur.fetchall()
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["payload"] = json.loads(item.get("payload") or "{}")
        except (TypeError, ValueError):
            item["payload"] = {}
        out.append(item)
    return out


def snapshot(account_id: int, collections: list[str] | None = None) -> list[dict]:
    ensure_schema()
    clauses = ["account_id=?", "deleted=0"]
    args: list[Any] = [int(account_id)]
    if collections:
        clean = [str(c) for c in collections if str(c) in ALLOWED_COLLECTIONS]
        if not clean:
            return []
        clauses.append("collection IN (" + ",".join("?" for _ in clean) + ")")
        args.extend(clean)
    with db_cursor() as cur:
        cur.execute(
            "SELECT collection,entity_id,device_id,revision,payload,updated_at FROM sync_entities "
            "WHERE " + " AND ".join(clauses) + " ORDER BY collection,entity_id",
            args,
        )
        rows = cur.fetchall()
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["payload"] = json.loads(item.get("payload") or "{}")
        except (TypeError, ValueError):
            item["payload"] = {}
        out.append(item)
    return out


def bootstrap(account_id: int) -> dict:
    ensure_schema()
    with db_cursor() as cur:
        row = cur.execute("SELECT COALESCE(MAX(id),0) AS rev FROM sync_changes WHERE account_id=?",
                          (int(account_id),)).fetchone()
        latest = int(row["rev"] if row else 0)
    items = snapshot(account_id)
    grouped: dict[str, list] = {}
    for item in items:
        grouped.setdefault(item["collection"], []).append(item)
    return {"account_id": int(account_id), "revision": latest, "collections": grouped}


def _effective_key(item: dict) -> str:
    collection = str(item.get("collection") or "")
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    entity_id = str(item.get("entity_id") or "")
    if collection == "profile":
        return "profile"
    if collection == "settings":
        return entity_id.split(":")[-1] or "settings"
    if collection == "models":
        return str(payload.get("id") or entity_id)
    if collection == "agents":
        if "primary_agent_id" in payload:
            return "primary"
        return str(payload.get("agent_id") or entity_id)
    if collection == "devices":
        return str(payload.get("device_id") or entity_id)
    return entity_id


def effective(account_id: int) -> dict:
    """Collapse per-device duplicates for base-config consumers.

    The raw log/entities remain untouched. Consumers get the newest variant per
    logical collection key plus the source entity/device so conflicts stay
    auditable.
    """
    items = snapshot(account_id)
    chosen: dict[tuple[str, str], dict] = {}
    variants: dict[tuple[str, str], int] = {}
    for item in items:
        key = _effective_key(item)
        bucket = (str(item.get("collection") or ""), key)
        variants[bucket] = variants.get(bucket, 0) + 1
        current = chosen.get(bucket)
        if current is None or (int(item.get("revision") or 0), str(item.get("updated_at") or "")) > (
            int(current.get("revision") or 0), str(current.get("updated_at") or "")
        ):
            chosen[bucket] = item
    out = []
    for (collection, key), item in sorted(chosen.items()):
        out.append({
            "collection": collection,
            "key": key,
            "entity_id": item.get("entity_id"),
            "device_id": item.get("device_id"),
            "revision": item.get("revision"),
            "updated_at": item.get("updated_at"),
            "payload": item.get("payload"),
            "variants": variants.get((collection, key), 1),
        })
    return {"account_id": int(account_id), "items": out}


def status(account_id: int, device_id: str = "") -> dict:
    ensure_schema()
    with db_cursor() as cur:
        row = cur.execute("SELECT COALESCE(MAX(id),0) AS rev, COUNT(*) AS n FROM sync_changes WHERE account_id=?",
                          (int(account_id),)).fetchone()
        cursor_row = None
        if device_id:
            cursor_row = cur.execute(
                "SELECT last_revision,updated_at FROM sync_cursors WHERE account_id=? AND device_id=?",
                (int(account_id), device_id),
            ).fetchone()
        counts = cur.execute(
            "SELECT collection,COUNT(*) AS n FROM sync_entities WHERE account_id=? AND deleted=0 GROUP BY collection",
            (int(account_id),),
        ).fetchall()
    return {
        "account_id": int(account_id),
        "latest_revision": int(row["rev"] if row else 0),
        "change_count": int(row["n"] if row else 0),
        "device_cursor": dict(cursor_row) if cursor_row else None,
        "collections": {r["collection"]: int(r["n"]) for r in counts},
    }


def set_cursor(account_id: int, device_id: str, revision: int) -> dict:
    ensure_schema()
    if not device_id:
        raise ValueError("device_id required")
    with db_cursor(commit=True) as cur:
        latest = cur.execute("SELECT COALESCE(MAX(id),0) AS rev FROM sync_changes WHERE account_id=?",
                             (int(account_id),)).fetchone()
        value = max(0, min(int(revision or 0), int(latest["rev"] if latest else 0)))
        cur.execute(
            "INSERT INTO sync_cursors(account_id,device_id,last_revision,updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(account_id,device_id) DO UPDATE SET last_revision=excluded.last_revision,updated_at=excluded.updated_at",
            (int(account_id), device_id, value, _now()),
        )
    return {"account_id": int(account_id), "device_id": device_id, "last_revision": value}
