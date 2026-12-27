"""User/device identity foundation.

This module only manages public device keys. Private keys are generated and
kept on the client and must never be sent to the server.

Protocol version: sases-identity-v1 (foundation, not yet used for login).
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives import serialization

from core.db import db_cursor

PROTOCOL = "sases-identity-v1"
CHALLENGE_TTL_SECONDS = 120


def challenge_payload(challenge: str) -> str:
    return f"{PROTOCOL}:{challenge}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def generate_user_keypair() -> tuple[str, str]:
    """Return (private_key_b64, public_key_b64); private key is client-only."""
    private = Ed25519PrivateKey.generate()
    private_raw = private.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_raw = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return _b64e(private_raw), _b64e(public_raw)


def public_key_from_private(private_b64: str) -> str:
    private = Ed25519PrivateKey.from_private_bytes(_b64d(private_b64))
    public_raw = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return _b64e(public_raw)


def canonical_payload(payload) -> bytes:
    if isinstance(payload, bytes):
        return payload
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def sign_payload(private_b64: str, payload) -> str:
    private = Ed25519PrivateKey.from_private_bytes(_b64d(private_b64))
    return _b64e(private.sign(canonical_payload(payload)))


def verify_payload(public_b64: str, payload, signature_b64: str) -> bool:
    try:
        public = Ed25519PublicKey.from_public_bytes(_b64d(public_b64))
        public.verify(_b64d(signature_b64), canonical_payload(payload))
        return True
    except Exception:
        return False


def fingerprint(public_b64: str) -> str:
    return hashlib.sha256(public_b64.encode("utf-8")).hexdigest()[:16]


def _validate_public_key(public_b64: str) -> None:
    try:
        Ed25519PublicKey.from_public_bytes(_b64d(public_b64))
    except Exception as exc:
        raise ValueError("invalid Ed25519 public key") from exc


def ensure_schema() -> None:
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS identity_user_devices (
                device_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                sases_id TEXT,
                public_key TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                last_seen TEXT,
                revoked_at TEXT,
                UNIQUE(user_id, public_key)
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_identity_user_devices_user ON identity_user_devices(user_id, status)"
        )
        cur.execute("PRAGMA table_info(identity_user_devices)")
        _cols = {r[1] for r in cur.fetchall()}
        if "sases_id" not in _cols:
            cur.execute("ALTER TABLE identity_user_devices ADD COLUMN sases_id TEXT")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS user_device_directory (
                sases_id TEXT NOT NULL,
                device_id TEXT PRIMARY KEY,
                public_key TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                revoked_at TEXT
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_device_directory_user "
            "ON user_device_directory(sases_id, status)"
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS user_profile_directory (
                sases_id TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                display_name TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS identity_challenges (
                challenge_hash TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                sases_id TEXT,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT
            )
            """
        )
        cur.execute("PRAGMA table_info(identity_challenges)")
        _challenge_cols = {r[1] for r in cur.fetchall()}
        if "sases_id" not in _challenge_cols:
            cur.execute("ALTER TABLE identity_challenges ADD COLUMN sases_id TEXT")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_identity_challenges_device ON identity_challenges(device_id)"
        )


def _device_dict(row) -> dict:
    return dict(row) if row else {}


def _upsert_profile(cur, sases_id: str, username: str, now: str) -> None:
    if not sases_id:
        return
    cur.execute(
        "INSERT INTO user_profile_directory(sases_id,username,display_name,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?) ON CONFLICT(sases_id) DO UPDATE SET "
        "username=excluded.username, status='active', updated_at=excluded.updated_at",
        (sases_id, username or "", username or "", "active", now, now),
    )


def register_device(
    user_id: int,
    public_key: str,
    device_id: str | None = None,
    label: str = "",
) -> dict:
    """Register a public device key for an existing user.

    Re-registering the same public key returns the existing active record.
    A device_id must never silently change its public key.
    """
    public_key = str(public_key or "").strip()
    _validate_public_key(public_key)
    device_id = str(device_id or ("dev_" + secrets.token_hex(8))).strip()
    if not device_id:
        raise ValueError("device_id required")
    ensure_schema()
    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id, username, sases_id FROM users WHERE id=?", (int(user_id),))
        user_row = cur.fetchone()
        if not user_row:
            raise ValueError("user not found")
        sases_id = str(user_row["sases_id"] or "")
        now = _now()
        if sases_id:
            _upsert_profile(cur, sases_id, str(user_row["username"] or ""), now)
        cur.execute("SELECT * FROM identity_user_devices WHERE device_id=?", (device_id,))
        existing = cur.fetchone()
        if existing:
            if int(existing["user_id"]) != int(user_id) or existing["public_key"] != public_key:
                raise ValueError("device already exists with a different identity")
            if existing["status"] != "active":
                raise ValueError("device is revoked")
            if sases_id:
                cur.execute(
                    "UPDATE identity_user_devices SET sases_id=? WHERE device_id=? AND (sases_id IS NULL OR sases_id='')",
                    (sases_id, device_id),
                )
                cur.execute(
                    "INSERT INTO user_device_directory(sases_id,device_id,public_key,status,created_at) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET "
                    "sases_id=excluded.sases_id, public_key=excluded.public_key, status='active', revoked_at=NULL",
                    (sases_id, device_id, public_key, "active", existing["created_at"] or now),
                )
            return _device_dict(existing)
        cur.execute(
            "INSERT INTO identity_user_devices(device_id,user_id,sases_id,public_key,label,status,created_at) "
            "VALUES(?,?,?,?,?, 'active', ?)",
            (device_id, int(user_id), sases_id or None, public_key, str(label or ""), now),
        )
        if sases_id:
            cur.execute(
                "INSERT INTO user_device_directory(sases_id,device_id,public_key,status,created_at) "
                "VALUES(?,?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET "
                "sases_id=excluded.sases_id, public_key=excluded.public_key, status='active', revoked_at=NULL",
                (sases_id, device_id, public_key, "active", now),
            )
        cur.execute("SELECT * FROM identity_user_devices WHERE device_id=?", (device_id,))
        return _device_dict(cur.fetchone())


def get_device(device_id: str) -> dict:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute("SELECT * FROM identity_user_devices WHERE device_id=?", (device_id,))
        return _device_dict(cur.fetchone())


def list_devices(user_id: int, include_revoked: bool = False) -> list[dict]:
    ensure_schema()
    sql = "SELECT * FROM identity_user_devices WHERE user_id=?"
    if not include_revoked:
        sql += " AND status='active'"
    sql += " ORDER BY created_at ASC"
    with db_cursor() as cur:
        return [dict(row) for row in cur.execute(sql, (int(user_id),)).fetchall()]


def revoke_device(user_id: int, device_id: str) -> bool:
    ensure_schema()
    now = _now()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE identity_user_devices SET status='revoked', revoked_at=? "
            "WHERE user_id=? AND device_id=? AND status='active'",
            (now, int(user_id), device_id),
        )
        changed = bool(cur.rowcount)
        if changed:
            cur.execute(
                "UPDATE user_device_directory SET status='revoked', revoked_at=? "
                "WHERE device_id=?",
                (now, device_id),
            )
        return changed


def get_directory_device(device_id: str) -> dict:
    ensure_schema()
    with db_cursor() as cur:
        cur.execute(
            "SELECT * FROM user_device_directory WHERE device_id=?", (device_id,)
        )
        return _device_dict(cur.fetchone())


def list_directory_devices(sases_id: str) -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        return [
            dict(row)
            for row in cur.execute(
                "SELECT * FROM user_device_directory WHERE sases_id=? ORDER BY created_at",
                (sases_id,),
            ).fetchall()
        ]


def get_user_profile(sases_id: str) -> dict:
    ensure_schema()
    with db_cursor() as cur:
        return _device_dict(
            cur.execute(
                "SELECT * FROM user_profile_directory WHERE sases_id=?", (sases_id,)
            ).fetchone()
        )


def list_user_profiles() -> list[dict]:
    ensure_schema()
    with db_cursor() as cur:
        return [
            dict(row)
            for row in cur.execute(
                "SELECT * FROM user_profile_directory ORDER BY created_at"
            ).fetchall()
        ]


def verify_device_signature(device_id: str, payload, signature_b64: str) -> bool:
    device = get_device(device_id)
    if not device or device.get("status") != "active":
        return False
    return verify_payload(device["public_key"], payload, signature_b64)


def create_challenge(device_id: str) -> dict:
    """Create a one-time login challenge for an active local or replicated device."""
    local = get_device(device_id)
    directory = get_directory_device(device_id)
    if local:
        if local.get("status") != "active":
            raise ValueError("device not found or revoked")
        user_id = int(local["user_id"])
        sases_id = str(local.get("sases_id") or "")
    elif directory:
        if directory.get("status") != "active":
            raise ValueError("device not found or revoked")
        user_id = 0
        sases_id = str(directory["sases_id"])
    else:
        raise ValueError("device not found or revoked")
    if not sases_id and directory:
        sases_id = str(directory["sases_id"])
    challenge = secrets.token_urlsafe(32)
    digest = hashlib.sha256(challenge.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(seconds=CHALLENGE_TTL_SECONDS)).isoformat()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO identity_challenges(challenge_hash,device_id,user_id,sases_id,created_at,expires_at) "
            "VALUES(?,?,?,?,?,?)",
            (digest, device_id, user_id, sases_id or None, now.isoformat(), expires),
        )
    return {
        "protocol": PROTOCOL,
        "device_id": device_id,
        "sases_id": sases_id,
        "challenge": challenge,
        "expires_at": expires,
    }


def consume_challenge(device_id: str, challenge: str, signature_b64: str) -> dict:
    """Verify a device signature over a one-time challenge and consume it."""
    ensure_schema()
    challenge = str(challenge or "")
    if not challenge:
        raise ValueError("challenge required")
    digest = hashlib.sha256(challenge.encode("utf-8")).hexdigest()
    with db_cursor(commit=True) as cur:
        cur.execute(
            "SELECT * FROM identity_challenges WHERE challenge_hash=? AND device_id=?",
            (digest, device_id),
        )
        row = cur.fetchone()
        if not row or row["used_at"]:
            raise ValueError("challenge not found or already used")
        if datetime.fromisoformat(row["expires_at"]) < datetime.now(timezone.utc):
            raise ValueError("challenge expired")
        cur.execute(
            "SELECT * FROM identity_user_devices WHERE device_id=? AND status='active'",
            (device_id,),
        )
        device = cur.fetchone()
        if device:
            public_key = device["public_key"]
            user_id = int(device["user_id"])
            sases_id = str(device["sases_id"] or row["sases_id"] or "")
        else:
            cur.execute(
                "SELECT * FROM user_device_directory WHERE device_id=? AND status='active'",
                (device_id,),
            )
            directory = cur.fetchone()
            if not directory:
                raise ValueError("device not found or revoked")
            public_key = directory["public_key"]
            user_id = 0
            sases_id = str(directory["sases_id"])
        if not verify_payload(public_key, challenge_payload(challenge), signature_b64):
            raise ValueError("invalid signature")
        cur.execute(
            "UPDATE identity_challenges SET used_at=? WHERE challenge_hash=? AND used_at IS NULL",
            (datetime.now(timezone.utc).isoformat(), digest),
        )
        if cur.rowcount != 1:
            raise ValueError("challenge already used")
        return {"device_id": device_id, "user_id": user_id, "sases_id": sases_id}
