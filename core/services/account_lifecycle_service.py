"""Administrative lifecycle helpers for unused/empty test accounts.

Full account deletion must also handle conversations, files, audit/credit ledger
and retention policy. This module intentionally deletes only accounts with no
business data; it refuses anything that still has user content.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone

import httpx

from core.db import db_cursor

_retry_started = False
_retry_lock = threading.Lock()

PROTECTED_TABLES = (
    "source_credit_ledger", "source_credit_state", "source_credit_vesting",
    "group_credit_log", "group_stakes", "group_red_packet_claims", "market_orders",
    "user_compute_balance", "compute_transactions", "credit_risk_events",
    "contribution_log", "yunchong_refresh_log", "yunchong_official_agent_usage",
    "yunchong_radar", "group_members", "group_resource_usage", "api_keys",
    "exec_audit", "identity_audit", "llm_usage", "tool_usage_daily",
)

BUSINESS_TABLES = (
    ("conversations", "user_id"),
    ("node_graphs", "owner_sases_id"),
    ("model_configs", "user_id"),
    ("memory_entries", "user_id"),
    ("safety_memory", "user_id"),
    ("scheduled_tasks", "user_id"),
    ("attachments", "user_id"),
    ("groups", "owner_user_id"),
)


def _has_column(cur, table: str, column: str) -> bool:
    try:
        columns = [r[1] for r in cur.execute(f"PRAGMA table_info({table})")]
    except Exception:
        return False
    return column in columns


def _business_count(cur, table: str, column: str, user_id: int, sases_id: str) -> int:
    if not _has_column(cur, table, column):
        return 0
    value = sases_id if column in ("owner_sases_id",) else user_id
    return int(cur.execute(f"SELECT COUNT(*) FROM {table} WHERE {column}=?", (value,)).fetchone()[0])


def delete_empty_account_by_user_id(user_id: int) -> dict:
    user_id = int(user_id)
    with db_cursor(commit=True) as cur:
        user = cur.execute("SELECT id,username,sases_id FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            return {"ok": True, "not_found": True, "user_id": user_id}
        sases_id = str(user["sases_id"] or "")
        for table, column in BUSINESS_TABLES:
            n = _business_count(cur, table, column, user_id, sases_id)
            if n:
                raise ValueError(f"account has business data in {table}; full deletion not implemented")

        # Account-scoped store, devices, and auth state. Business tables are
        # guaranteed empty above; these are cleanup-only records.
        for table, column in (
            ("sync_changes", "account_id"),
            ("sync_entities", "account_id"),
            ("sync_cursors", "account_id"),
            ("user_devices", "user_id"),
            ("device_commands", "user_id"),
            ("identity_user_devices", "user_id"),
            ("device_bindings", "user_id"),
            ("device_grants", "owner_user_id"),
            ("device_grants", "grantee_user_id"),
            ("remote_links", "owner_user_id"),
            ("user_settings", "user_id"),
            ("feature_flags", "user_id"),
        ):
            if _has_column(cur, table, column):
                cur.execute(f"DELETE FROM {table} WHERE {column}=?", (user_id,))
        cur.execute("DELETE FROM users WHERE id=?", (user_id,))
    return {"ok": True, "deleted": True, "user_id": user_id,
            "username": str(user["username"]), "sases_id": sases_id}


def delete_account_by_user_id(user_id: int) -> dict:
    """Delete personal content but preserve financial/audit/shared data.

    If any protected financial, audit, group or usage data exists, deletion is
    refused so an operator can apply a documented retention policy.
    """
    user_id = int(user_id)
    with db_cursor(commit=True) as cur:
        user = cur.execute("SELECT id,username,sases_id FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            return {"ok": True, "not_found": True, "user_id": user_id}
        sases_id = str(user["sases_id"] or "")
        credits = 0
        if _has_column(cur, "users", "credits"):
            credit_row = cur.execute("SELECT credits FROM users WHERE id=?", (user_id,)).fetchone()
            credits = int((credit_row["credits"] if credit_row and credit_row["credits"] else 0))
        protected_reason = "credits" if credits != 0 else ""
        if not protected_reason:
            for table in PROTECTED_TABLES:
                if not _has_column(cur, table, "user_id"):
                    continue
                n = int(cur.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id=?", (user_id,)).fetchone()[0])
                if n:
                    protected_reason = table
                    break
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        attachment_paths = []
        if _has_column(cur, "attachments", "user_id"):
            attachment_paths = [str(r[0]) for r in cur.execute(
                "SELECT stored_path FROM attachments WHERE user_id=?", (user_id,)).fetchall()]
        conv_ids = [int(r[0]) for r in cur.execute("SELECT id FROM conversations WHERE user_id=?", (user_id,)).fetchall()]
        for table in tables:
            if table in ("users", "conversations") or table in PROTECTED_TABLES:
                continue
            if _has_column(cur, table, "conversation_id") and conv_ids:
                cur.execute(
                    f"DELETE FROM {table} WHERE conversation_id IN ({','.join('?' * len(conv_ids))})",
                    conv_ids,
                )
            if _has_column(cur, table, "owner_sases_id") and sases_id:
                cur.execute(f"DELETE FROM {table} WHERE owner_sases_id=?", (sases_id,))
            if _has_column(cur, table, "owner_user_id"):
                cur.execute(f"DELETE FROM {table} WHERE owner_user_id=?", (user_id,))
            if _has_column(cur, table, "account_id"):
                cur.execute(f"DELETE FROM {table} WHERE account_id=?", (user_id,))
            if _has_column(cur, table, "user_id"):
                cur.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
        cur.execute("DELETE FROM conversations WHERE user_id=?", (user_id,))
        retained = bool(protected_reason)
        deleted_at = None
        if retained:
            if not _has_column(cur, "users", "deleted_at"):
                cur.execute("ALTER TABLE users ADD COLUMN deleted_at TEXT")
            deleted_at = _now()
            fields = {"username": f"deleted_{user_id}", "deleted_at": deleted_at}
            if _has_column(cur, "users", "password_hash"):
                fields["password_hash"] = "!"
            for column in ("sases_id", "email", "handle", "signature", "gender", "region",
                           "personality", "personality_custom", "personality_avatar"):
                if _has_column(cur, "users", column):
                    fields[column] = None
            if _has_column(cur, "users", "display_name"):
                fields["display_name"] = "已注销用户"
            if _has_column(cur, "users", "is_admin"):
                fields["is_admin"] = 0
            if _has_column(cur, "users", "auto_pollinate_enabled"):
                fields["auto_pollinate_enabled"] = 0
            assignments = ", ".join(f"{k}=?" for k in fields)
            cur.execute(f"UPDATE users SET {assignments} WHERE id=?",
                        list(fields.values()) + [user_id])
        else:
            cur.execute("DELETE FROM users WHERE id=?", (user_id,))
    files = delete_owned_attachment_files(attachment_paths)
    return {"ok": True, "deleted": True, "full": True, "retained": retained,
            "retention_reason": protected_reason, "deleted_at": deleted_at,
            "user_id": user_id, "username": str(user["username"]),
            "sases_id": sases_id, "removed_files": len(files["removed"]),
            "file_errors": files["errors"]}


def delete_empty_account_by_sases_id(sases_id: str) -> dict:
    sases_id = str(sases_id or "").strip()
    if not sases_id:
        raise ValueError("sases_id required")
    with db_cursor() as cur:
        row = cur.execute("SELECT id FROM users WHERE sases_id=?", (sases_id,)).fetchone()
    if not row:
        return {"ok": True, "not_found": True, "sases_id": sases_id}
    return delete_empty_account_by_user_id(int(row["id"]))


def delete_owned_attachment_files(stored_paths: list[str], upload_dir: str | None = None) -> dict:
    root = os.path.abspath(upload_dir or os.environ.get("SASES_UPLOAD_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "uploads"))
    removed, errors = [], []
    for stored in stored_paths or []:
        name = os.path.basename(str(stored or ""))
        if not name or name != str(stored or ""):
            errors.append(str(stored))
            continue
        path = os.path.abspath(os.path.join(root, name))
        if path != root and not path.startswith(root + os.sep):
            errors.append(name)
            continue
        try:
            if os.path.isfile(path):
                os.remove(path)
                removed.append(name)
        except Exception as exc:
            errors.append(name + ":" + type(exc).__name__)
    return {"removed": removed, "errors": errors}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_outbox(cur) -> None:
    cur.execute("""
        CREATE TABLE IF NOT EXISTS account_delete_outbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sases_id TEXT NOT NULL,
            peer TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(sases_id, peer)
        )
    """)


def record_pending_deletes(sases_id: str, peer_results: list[dict]) -> int:
    pending = [p for p in (peer_results or []) if not p.get("ok")]
    if not pending:
        return 0
    with db_cursor(commit=True) as cur:
        _ensure_outbox(cur)
        for item in pending:
            peer = str(item.get("peer") or "").rstrip("/")
            if not peer:
                continue
            cur.execute(
                "INSERT INTO account_delete_outbox(sases_id,peer,status,attempts,last_error,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(sases_id,peer) DO UPDATE SET attempts=attempts+1,last_error=excluded.last_error,"
                "updated_at=excluded.updated_at,status='pending'",
                (str(sases_id), peer, "pending", 1,
                 f"{item.get('status')} {str(item.get('detail') or '')[:200]}", _now(), _now()),
            )
    return len(pending)


def retry_pending_deletes(limit: int = 100) -> dict:
    token = os.environ.get("HIVE_TOKEN", "")
    with db_cursor() as cur:
        _ensure_outbox(cur)
        rows = [dict(r) for r in cur.execute(
            "SELECT id,sases_id,peer,attempts FROM account_delete_outbox WHERE status='pending' "
            "ORDER BY id LIMIT ?", (max(1, min(int(limit), 500)),)
        ).fetchall()]
    results = []
    for row in rows:
        peer = str(row["peer"]).rstrip("/")
        try:
            response = httpx.post(
                peer + "/hive/account/delete",
                headers={"X-SASES-Hive-Token": token},
                json={"sases_id": row["sases_id"]},
                trust_env=False, timeout=15,
            )
            ok = response.status_code == 200
            detail = response.text[:300]
            status = response.status_code
        except Exception as exc:
            ok = False
            status = 0
            detail = type(exc).__name__
        with db_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE account_delete_outbox SET attempts=attempts+1,status=?,last_error=?,updated_at=? WHERE id=?",
                ("deleted" if ok else "pending", detail, _now(), int(row["id"])),
            )
        results.append({"sases_id": row["sases_id"], "peer": peer, "status": status, "ok": ok})
    return {"attempted": len(rows), "deleted": sum(1 for x in results if x["ok"]),
            "pending": sum(1 for x in results if not x["ok"]), "results": results}


def _retry_loop(interval: int) -> None:
    while True:
        time.sleep(float(interval))
        try:
            retry_pending_deletes()
        except Exception:
            pass


def start_retry_worker(interval: int | None = None) -> bool:
    """Best-effort peer-deletion retry loop. Only the HZ node has an outbox."""
    global _retry_started
    if os.environ.get("SASES_ACCOUNT_DELETE_RETRY", "1") == "0":
        return False
    with _retry_lock:
        if _retry_started:
            return False
        _retry_started = True
    seconds = int(interval or os.environ.get("SASES_ACCOUNT_DELETE_RETRY_INTERVAL", "300"))
    threading.Thread(target=_retry_loop, args=(max(30, seconds),),
                     name="account-delete-retry", daemon=True).start()
    return True
