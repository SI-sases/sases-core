"""Credit v2 signed-event foundation with 2/3 node quorum.

This module records signed proposals; it does not yet debit/credit the main
credit ledger. Existing credit paths remain authoritative until a later
migration wires quorum proposals into posting.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone

from core.db import db_cursor
from core import node_identity

PROTOCOL = "sases-credit-v2"
EVENT_FIELDS = (
    "business_type",
    "business_id",
    "from_account",
    "to_account",
    "amount",
    "asset_type",
    "idempotency_key",
    "detail",
    "created_at",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _node_id() -> str:
    import os

    return os.environ.get("SASES_NODE_ID") or os.environ.get("HIVE_NODE_ID") or "node-unknown"


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS credit_v2_proposals (
                proposal_id TEXT PRIMARY KEY,
                proposer_node TEXT NOT NULL,
                event_json TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                required INTEGER NOT NULL,
                status TEXT NOT NULL,
                signatures_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS credit_v2_signatures (
                proposal_id TEXT NOT NULL,
                node_id TEXT NOT NULL,
                public_key TEXT NOT NULL,
                signature TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(proposal_id, node_id)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS credit_v2_commits (
                proposal_id TEXT PRIMARY KEY,
                transaction_id TEXT NOT NULL,
                committed_at TEXT NOT NULL
            )
            """
        )


def ensure_shadow_schema_cur(cur) -> None:
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS credit_v2_shadow_outbox (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT NOT NULL UNIQUE,
            event_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            proposal_id TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            processed_at TEXT
        )
        """
    )


def enqueue_shadow_event_cur(cur, event: dict) -> None:
    ensure_shadow_schema_cur(cur)
    cur.execute(
        "INSERT OR IGNORE INTO credit_v2_shadow_outbox"
        "(idempotency_key,event_json,status,created_at) VALUES(?,?,'pending',?)",
        (str(event.get("idempotency_key") or ""), _canonical(event), _now()),
    )


async def process_pending_shadow(limit: int = 5) -> int:
    """Create shadow proposals only; never commit and never touch credit_ledger."""
    ensure_schema()
    with db_cursor(commit=True) as cur:
        ensure_shadow_schema_cur(cur)
        rows = [dict(r) for r in cur.execute(
            "SELECT id,event_json FROM credit_v2_shadow_outbox "
            "WHERE status='pending' ORDER BY id LIMIT ?", (int(limit),)
        ).fetchall()]
        for row in rows:
            cur.execute("UPDATE credit_v2_shadow_outbox SET status='processing' WHERE id=?",
                        (int(row["id"]),))
    for row in rows:
        try:
            event = json.loads(row["event_json"])
            result = await create_proposal(event)
            with db_cursor(commit=True) as cur:
                cur.execute(
                    "UPDATE credit_v2_shadow_outbox SET status=?,proposal_id=?,error=?,processed_at=? WHERE id=?",
                    (str(result.get("status") or "pending"), str(result.get("proposal_id") or ""),
                     "", _now(), int(row["id"])),
                )
        except Exception as exc:
            with db_cursor(commit=True) as cur:
                cur.execute(
                    "UPDATE credit_v2_shadow_outbox SET status='failed',error=?,processed_at=? WHERE id=?",
                    (str(exc)[:400], _now(), int(row["id"])),
                )
    return len(rows)


async def shadow_worker_loop(interval: float = 5.0) -> None:
    import asyncio
    while True:
        try:
            await process_pending_shadow()
        except Exception as exc:
            print("[credit-shadow] worker error: " + str(exc))
        await asyncio.sleep(float(interval))


def validate_event(event: dict) -> dict:
    if not isinstance(event, dict):
        raise ValueError("event must be an object")
    normalized = {k: event.get(k, "") for k in EVENT_FIELDS}
    if not normalized["from_account"] or not normalized["to_account"]:
        raise ValueError("missing accounts")
    if normalized["from_account"] == normalized["to_account"]:
        raise ValueError("from and to accounts must differ")
    amount = float(normalized["amount"] or 0)
    if amount <= 0:
        raise ValueError("amount must be positive")
    normalized["amount"] = amount
    if not normalized["idempotency_key"]:
        raise ValueError("idempotency_key required")
    if not normalized["business_type"]:
        raise ValueError("business_type required")
    normalized["asset_type"] = normalized["asset_type"] or "credits"
    normalized["created_at"] = str(normalized["created_at"] or _now())
    normalized["from_account"] = str(normalized["from_account"])
    normalized["to_account"] = str(normalized["to_account"])
    return normalized


def signing_payload(proposal_id: str, proposer_node: str, event: dict) -> dict:
    return {
        "protocol": PROTOCOL,
        "proposal_id": proposal_id,
        "proposer_node": proposer_node,
        "event": event,
    }


def _peer_total() -> int:
    try:
        from core.hive.config import HIVE_PEERS
    except Exception:
        HIVE_PEERS = []
    return 1 + len([p for p in (HIVE_PEERS or []) if str(p).strip()])


def required_signatures() -> int:
    total = _peer_total()
    return max(1, (2 * total + 2) // 3)


async def create_proposal(event: dict) -> dict:
    ensure_schema()
    event = validate_event(event)
    proposer = _node_id()
    seed = _canonical({"proposer": proposer, "event": event})
    proposal_id = "cv2_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]
    payload = signing_payload(proposal_id, proposer, event)
    payload_hash = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    required = required_signatures()

    with db_cursor() as cur:
        existing = cur.execute(
            "SELECT * FROM credit_v2_proposals WHERE proposal_id=?", (proposal_id,)
        ).fetchone()
        if existing:
            return _row_dict(existing)

    signatures = {
        proposer: {
            "node_id": proposer,
            "public_key": node_identity.issuer_public_key(),
            "signature": node_identity.sign_node_payload(payload),
        }
    }
    try:
        from core.hive.config import HIVE_PEERS
        from core.node.client import hive_headers
        import httpx
    except Exception:
        HIVE_PEERS = []
        hive_headers = lambda: {}
        httpx = None
    if HIVE_PEERS and httpx is not None:
        async with httpx.AsyncClient(timeout=8, trust_env=False, headers=hive_headers()) as client:
            for peer in HIVE_PEERS:
                try:
                    r = await client.post(
                        str(peer).rstrip("/") + "/hive/credit-v2/sign",
                        json={
                            "proposal_id": proposal_id,
                            "proposer_node": proposer,
                            "event": event,
                        },
                    )
                    if r.status_code != 200:
                        continue
                    data = r.json()
                    pub = str(data.get("public_key") or "")
                    sig = str(data.get("signature") or "")
                    nid = str(data.get("node_id") or "")
                    if not nid or not pub or not sig:
                        continue
                    if not node_identity.verify_node_payload(pub, payload, sig):
                        continue
                    signatures[nid] = {"node_id": nid, "public_key": pub, "signature": sig}
                except Exception:
                    continue
    status = "quorum" if len(signatures) >= required else "pending"
    now = _now()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO credit_v2_proposals(proposal_id,proposer_node,event_json,payload_hash,required,status,signatures_json,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (proposal_id, proposer, _canonical(event), payload_hash, required, status, _canonical(signatures), now),
        )
        for nid, entry in signatures.items():
            cur.execute(
                "INSERT OR IGNORE INTO credit_v2_signatures(proposal_id,node_id,public_key,signature,created_at) VALUES(?,?,?,?,?)",
                (proposal_id, nid, entry["public_key"], entry["signature"], now),
            )
    return {
        "proposal_id": proposal_id,
        "proposer_node": proposer,
        "event": event,
        "payload_hash": payload_hash,
        "required": required,
        "status": status,
        "signatures": signatures,
        "created_at": now,
    }


def sign_peer_proposal(proposal_id: str, proposer_node: str, event: dict) -> dict:
    ensure_schema()
    event = validate_event(event)
    payload = signing_payload(proposal_id, proposer_node, event)
    node_id = _node_id()
    signature = node_identity.sign_node_payload(payload)
    public_key = node_identity.issuer_public_key()
    now = _now()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT OR IGNORE INTO credit_v2_signatures(proposal_id,node_id,public_key,signature,created_at) VALUES(?,?,?,?,?)",
            (proposal_id, node_id, public_key, signature, now),
        )
    return {"node_id": node_id, "public_key": public_key, "signature": signature, "proposal_id": proposal_id}


def get_proposal(proposal_id: str) -> dict | None:
    ensure_schema()
    with db_cursor() as cur:
        row = cur.execute(
            "SELECT * FROM credit_v2_proposals WHERE proposal_id=?", (proposal_id,)
        ).fetchone()
    return _row_dict(row) if row else None


def commit_proposal(proposal_id: str) -> dict:
    """Explicitly post a quorum proposal to the credit ledger on the master."""
    from core.hive.config import HIVE_ROLE
    from core.config import HIVE_NODE_ID
    from core.hive import fencing
    from core.services import credit_ledger_service
    import os as _os

    if _os.environ.get("SASES_CREDIT_V2_COMMIT", "0") != "1":
        raise ValueError("credit v2 commit disabled")

    if HIVE_ROLE != "master":
        raise ValueError("credit v2 commit must run on the current master")
    fence = fencing.state()
    if not fence.get("active") or str(fence.get("leader_id") or "") != str(HIVE_NODE_ID):
        raise ValueError("credit v2 commit requires active leader lease")
    ensure_schema()
    with db_cursor(commit=True) as cur:
        row = cur.execute(
            "SELECT * FROM credit_v2_proposals WHERE proposal_id=?", (proposal_id,)
        ).fetchone()
        if not row:
            raise ValueError("proposal not found")
        proposal = _row_dict(row)
        if proposal.get("status") != "quorum":
            raise ValueError("proposal has no quorum")
        payload = signing_payload(
            proposal_id, proposal["proposer_node"], proposal["event"]
        )
        valid = 0
        for entry in proposal.get("signatures", {}).values():
            if node_identity.verify_node_payload(
                entry.get("public_key", ""), payload, entry.get("signature", "")
            ):
                valid += 1
        if valid < int(proposal.get("required") or 1):
            raise ValueError("proposal signatures invalid")
        committed = cur.execute(
            "SELECT * FROM credit_v2_commits WHERE proposal_id=?", (proposal_id,)
        ).fetchone()
        if committed:
            return {"duplicate": True, **dict(committed)}
        event = proposal["event"]
        allowed_accounts = {x.strip() for x in _os.environ.get("SASES_CREDIT_V2_COMMIT_ACCOUNTS", "").split(",") if x.strip()}
        if allowed_accounts:
            event_accounts = {str(event.get("from_account") or ""), str(event.get("to_account") or "")}
            if not event_accounts.issubset(allowed_accounts):
                raise ValueError("credit v2 commit account not allowed")
        result = credit_ledger_service.post_transfer_cur(
            cur,
            str(event["from_account"]),
            str(event["to_account"]),
            float(event["amount"]),
            str(event["business_type"]),
            str(event.get("business_id") or ""),
            str(event["idempotency_key"]),
            str(event.get("asset_type") or "credits"),
            str(event.get("detail") or ""),
            _shadow=False,
        )
        for _acct in (str(event.get("from_account") or ""), str(event.get("to_account") or "")):
            if _acct.startswith("user:"):
                try:
                    credit_ledger_service.sync_user_projection_cur(cur, int(_acct.split(":", 1)[1]))
                except (ValueError, TypeError):
                    pass
            elif _acct.startswith("group:"):
                try:
                    credit_ledger_service.sync_group_projection_cur(cur, int(_acct.split(":", 1)[1]))
                except (ValueError, TypeError):
                    pass
        now = _now()
        cur.execute(
            "INSERT INTO credit_v2_commits(proposal_id,transaction_id,committed_at) VALUES(?,?,?)",
            (proposal_id, result["transaction_id"], now),
        )
    return {"duplicate": False, "proposal_id": proposal_id, "transaction_id": result["transaction_id"], "committed_at": now}


def _row_dict(row) -> dict:
    data = dict(row)
    try:
        data["signatures"] = json.loads(data.pop("signatures_json") or "{}")
    except Exception:
        data["signatures"] = {}
    try:
        data["event"] = json.loads(data.pop("event_json") or "{}")
    except Exception:
        data["event"] = {}
    return data
