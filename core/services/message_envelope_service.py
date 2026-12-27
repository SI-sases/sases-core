"""Encrypted message envelope foundation.

The server stores ciphertext only. Clients sign a canonical envelope with their
device key; the server verifies the sender device against the public directory.

This is the no-leader message plane foundation. It is intentionally separate
from the credit ledger and the legacy private-message tables.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from core.db import db_cursor
from core.services import user_identity_service as identity

PROTOCOL = "sases-message-v1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS message_replica_outbox (
                message_id TEXT NOT NULL,
                peer TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                created_at TEXT NOT NULL,
                PRIMARY KEY(message_id, peer)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS message_envelopes (
                message_id TEXT PRIMARY KEY,
                sender_sases_id TEXT NOT NULL,
                sender_device_id TEXT NOT NULL,
                recipient_sases_id TEXT NOT NULL,
                ciphertext TEXT NOT NULL,
                ciphertext_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT,
                payload_signature TEXT NOT NULL,
                acked_at TEXT
            )
            """
        )
        cur.execute("PRAGMA table_info(message_envelopes)")
        _cols = {r[1] for r in cur.fetchall()}
        if "home_nodes" not in _cols:
            cur.execute("ALTER TABLE message_envelopes ADD COLUMN home_nodes TEXT")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_message_envelopes_recipient "
            "ON message_envelopes(recipient_sases_id, created_at)"
        )


def ciphertext_hash(ciphertext: str) -> str:
    return hashlib.sha256(ciphertext.encode("utf-8")).hexdigest()


def signing_payload(
    message_id: str,
    sender_sases_id: str,
    sender_device_id: str,
    recipient_sases_id: str,
    ciphertext: str,
    created_at: str,
) -> dict:
    return {
        "protocol": PROTOCOL,
        "message_id": str(message_id),
        "sender_sases_id": str(sender_sases_id),
        "sender_device_id": str(sender_device_id),
        "recipient_sases_id": str(recipient_sases_id),
        "ciphertext_sha256": ciphertext_hash(str(ciphertext)),
        "created_at": str(created_at),
    }


def sign_message(private_b64: str, **kwargs) -> str:
    return identity.sign_payload(private_b64, signing_payload(**kwargs))


def _public_key_for_sender(sases_id: str, device_id: str) -> str:
    local = identity.get_device(device_id)
    directory = identity.get_directory_device(device_id)
    if local:
        if local.get("status") != "active":
            raise ValueError("device revoked")
        if str(local.get("sases_id") or "") != sases_id and directory:
            if str(directory.get("sases_id") or "") != sases_id:
                raise ValueError("device does not belong to sender")
        return local["public_key"]
    if directory:
        if directory.get("status") != "active":
            raise ValueError("device revoked")
        if str(directory.get("sases_id") or "") != sases_id:
            raise ValueError("device does not belong to sender")
        return directory["public_key"]
    raise ValueError("device not found")


def select_home_nodes(recipient_sases_id: str) -> list[str]:
    """Deterministically pick up to two public Hive homes for a recipient."""
    try:
        from core.hive.config import HIVE_PEERS
    except Exception:
        return []
    peers = sorted({str(p).rstrip("/") for p in (HIVE_PEERS or []) if str(p).strip()})
    if not peers:
        return []
    count = min(2, len(peers))
    digest = hashlib.sha256(str(recipient_sases_id or "").encode("utf-8")).digest()
    start = int.from_bytes(digest[:4], "big") % len(peers)
    return [peers[(start + i) % len(peers)] for i in range(count)]


def _enqueue_peers(message_id: str, peers: list[str]) -> None:
    now = _now()
    with db_cursor(commit=True) as cur:
        for peer in peers:
            cur.execute(
                "INSERT OR IGNORE INTO message_replica_outbox(message_id,peer,created_at) "
                "VALUES(?,?,?)",
                (message_id, str(peer).rstrip("/"), now),
            )


def store_envelope(
    sender_sases_id: str,
    sender_device_id: str,
    recipient_sases_id: str,
    ciphertext: str,
    message_id: str,
    signature: str,
    created_at: str | None = None,
    expires_at: str | None = None,
    enqueue_replication: bool = True,
    home_nodes: list[str] | None = None,
) -> dict:
    ensure_schema()
    if not sender_sases_id or not recipient_sases_id or not message_id:
        raise ValueError("missing sender, recipient, or message_id")
    if not ciphertext:
        raise ValueError("ciphertext required")
    created_at = str(created_at or _now())
    homes = list(home_nodes) if home_nodes is not None else select_home_nodes(recipient_sases_id)
    homes = [str(h).rstrip("/") for h in homes if str(h).strip()]
    public_key = _public_key_for_sender(sender_sases_id, sender_device_id)
    payload = signing_payload(
        message_id, sender_sases_id, sender_device_id, recipient_sases_id, ciphertext, created_at
    )
    if not identity.verify_payload(public_key, payload, signature):
        raise ValueError("invalid message signature")
    digest = ciphertext_hash(ciphertext)
    with db_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM message_envelopes WHERE message_id=?", (message_id,))
        existing = cur.fetchone()
        if existing:
            if (
                existing["sender_sases_id"] == sender_sases_id
                and existing["recipient_sases_id"] == recipient_sases_id
                and existing["ciphertext_sha256"] == digest
                and existing["payload_signature"] == signature
            ):
                return {"duplicate": True, **dict(existing)}
            raise ValueError("message_id conflict")
        cur.execute(
            "INSERT INTO message_envelopes(message_id,sender_sases_id,sender_device_id,"
            "recipient_sases_id,ciphertext,ciphertext_sha256,created_at,expires_at,payload_signature,home_nodes) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                message_id,
                sender_sases_id,
                sender_device_id,
                recipient_sases_id,
                ciphertext,
                digest,
                created_at,
                expires_at,
                signature,
                json.dumps(homes, ensure_ascii=False),
            ),
        )
        cur.execute("SELECT * FROM message_envelopes WHERE message_id=?", (message_id,))
        envelope = dict(cur.fetchone())
    if enqueue_replication:
        _enqueue_peers(message_id, homes)
    return {"duplicate": False, **envelope}


def list_envelopes(recipient_sases_id: str, limit: int = 100, include_acked: bool = False) -> list[dict]:
    ensure_schema()
    limit = max(1, min(int(limit or 100), 500))
    sql = "SELECT * FROM message_envelopes WHERE recipient_sases_id=?"
    if not include_acked:
        sql += " AND acked_at IS NULL"
    sql += " ORDER BY created_at ASC LIMIT ?"
    with db_cursor() as cur:
        return [dict(row) for row in cur.execute(sql, (recipient_sases_id, limit)).fetchall()]


def ack_envelope(recipient_sases_id: str, message_id: str) -> bool:
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE message_envelopes SET acked_at=? "
            "WHERE message_id=? AND recipient_sases_id=? AND acked_at IS NULL",
            (_now(), message_id, recipient_sases_id),
        )
        return bool(cur.rowcount)


async def replicate_pending(limit: int = 100) -> int:
    """Push local envelopes to peers; retry failed peers on later passes."""
    import httpx
    from core.node.client import hive_headers

    ensure_schema()
    with db_cursor() as cur:
        rows = [
            dict(row)
            for row in cur.execute(
                "SELECT * FROM message_replica_outbox ORDER BY created_at LIMIT ?",
                (int(limit),),
            ).fetchall()
        ]
    sent = 0
    async with httpx.AsyncClient(timeout=10, trust_env=False, headers=hive_headers()) as client:
        for row in rows:
            with db_cursor() as cur:
                envelope = cur.execute(
                    "SELECT * FROM message_envelopes WHERE message_id=?",
                    (row["message_id"],),
                ).fetchone()
            if not envelope:
                with db_cursor(commit=True) as cur:
                    cur.execute(
                        "DELETE FROM message_replica_outbox WHERE message_id=? AND peer=?",
                        (row["message_id"], row["peer"]),
                    )
                continue
            try:
                home_nodes = json.loads(envelope["home_nodes"] or "[]")
            except Exception:
                home_nodes = []
            payload = {
                "sender_sases_id": envelope["sender_sases_id"],
                "sender_device_id": envelope["sender_device_id"],
                "recipient_sases_id": envelope["recipient_sases_id"],
                "ciphertext": envelope["ciphertext"],
                "message_id": envelope["message_id"],
                "signature": envelope["payload_signature"],
                "created_at": envelope["created_at"],
                "expires_at": envelope["expires_at"],
                "home_nodes": home_nodes,
            }
            try:
                r = await client.post(
                    row["peer"].rstrip("/") + "/messages/envelopes/replicate",
                    json=payload,
                )
                if 200 <= r.status_code < 300:
                    with db_cursor(commit=True) as cur:
                        cur.execute(
                            "DELETE FROM message_replica_outbox WHERE message_id=? AND peer=?",
                            (row["message_id"], row["peer"]),
                        )
                    sent += 1
                else:
                    raise RuntimeError(f"HTTP {r.status_code}")
            except Exception as exc:
                with db_cursor(commit=True) as cur:
                    cur.execute(
                        "UPDATE message_replica_outbox SET attempts=attempts+1, last_error=? "
                        "WHERE message_id=? AND peer=?",
                        (str(exc)[:300], row["message_id"], row["peer"]),
                    )
    return sent


async def periodic_message_replication(interval: int = 30) -> None:
    import asyncio

    await asyncio.sleep(15)
    while True:
        try:
            await replicate_pending()
        except Exception as exc:
            print(f"[message-replica] failed: {exc}")
        await asyncio.sleep(interval)
