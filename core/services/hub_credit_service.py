"""Read the account's canonical HZ credit balance from a local node.

HZ is the account authority. Local `users.credits` remains a local/legacy
projection for offline work; the product-visible balance for a HZ-linked
account is always HZ's value, never a stale local or desktop snapshot.
"""
from __future__ import annotations

import json
import time

import httpx

from core.db import db_cursor
from . import hub_sync_service


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _ensure(cur) -> None:
    cur.execute(
        "CREATE TABLE IF NOT EXISTS hub_credit_cache ("
        "local_user_id INTEGER PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT NOT NULL,"
        "last_error TEXT NOT NULL DEFAULT '')"
    )


def _cached(local_user_id: int) -> dict | None:
    try:
        with db_cursor(commit=True) as cur:
            _ensure(cur)
            row = cur.execute(
                "SELECT payload,updated_at,last_error FROM hub_credit_cache WHERE local_user_id=?",
                (int(local_user_id),),
            ).fetchone()
    except Exception:
        return None
    if not row:
        return None
    try:
        payload = json.loads(row["payload"] or "{}")
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    payload = dict(payload)
    payload["source"] = "hz_cached"
    payload["read_only"] = True
    payload["as_of"] = row["updated_at"]
    return payload


def get_balance(local_user_id: int, max_age: float = 8.0) -> dict | None:
    """Return HZ's account balance for a linked local user, else None."""
    session = hub_sync_service.get_hub_session(int(local_user_id))
    if not session:
        return None
    cached = _cached(int(local_user_id))
    if cached and max_age > 0:
        try:
            age = time.time() - time.mktime(time.strptime(cached["as_of"], "%Y-%m-%dT%H:%M:%S"))
            if age <= max_age:
                return cached
        except Exception:
            pass
    try:
        response = httpx.get(
            str(session["base"]).rstrip("/") + "/credits/balance",
            headers={"Authorization": "Bearer " + str(session["token"])},
            trust_env=False, timeout=8,
        )
        if response.status_code != 200:
            raise RuntimeError("HZ credits -> " + str(response.status_code))
        data = response.json()
        if not isinstance(data, dict):
            raise RuntimeError("HZ credits returned invalid payload")
        data = dict(data)
        data["source"] = "hz_readonly"
        data["read_only"] = True
        data["as_of"] = _now()
        with db_cursor(commit=True) as cur:
            _ensure(cur)
            cur.execute(
                "INSERT INTO hub_credit_cache(local_user_id,payload,updated_at,last_error) VALUES(?,?,?,?) "
                "ON CONFLICT(local_user_id) DO UPDATE SET payload=excluded.payload,"
                "updated_at=excluded.updated_at,last_error=''",
                (int(local_user_id), json.dumps(data, ensure_ascii=False), data["as_of"], ""),
            )
        return data
    except Exception as exc:
        print("[hub-credit] read failed: " + (str(exc) or type(exc).__name__)[:300])
        try:
            with db_cursor(commit=True) as cur:
                _ensure(cur)
                cur.execute("UPDATE hub_credit_cache SET last_error=? WHERE local_user_id=?",
                            (str(exc)[:300], int(local_user_id)))
        except Exception:
            pass
        return cached
