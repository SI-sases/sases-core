"""Login a desktop node with a HZ account.

The hub is the account authority. The local database only stores the mapping
needed to issue local sessions; it never stores the hub password.
"""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

import httpx

from core.db import db_cursor
from core.security import create_access_token, hash_password


class HubLoginError(Exception):
    def __init__(self, detail: str, status_code: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _root() -> Path:
    return Path(__file__).resolve().parents[2]


def hub_url() -> str:
    """Resolve the configured HZ account server, never a per-request URL."""
    env = (os.environ.get("SASES_HUB_URL") or "").strip()
    if env:
        return env.rstrip("/")
    try:
        from core.config import HIVE_PEERS
        if HIVE_PEERS:
            return str(HIVE_PEERS[0]).rstrip("/")
    except Exception:
        pass
    try:
        cfg = json.loads((_root() / "client_config.json").read_text(encoding="utf-8-sig"))
        value = str(cfg.get("hub_url") or "").strip()
        if value:
            return value.rstrip("/")
    except Exception:
        pass
    raise HubLoginError("HZ hub URL is not configured", 503)


def _hub_identity(username: str, password: str) -> dict:
    base = hub_url()
    try:
        resp = httpx.post(base + "/token", data={"username": username, "password": password},
                          trust_env=False, timeout=15)
    except httpx.HTTPError as exc:
        raise HubLoginError("HZ login unavailable: " + str(exc)[:120], 502) from exc
    if resp.status_code != 200:
        raise HubLoginError("HZ username or password rejected", 401)
    token = str(resp.json().get("access_token") or "")
    if not token:
        raise HubLoginError("HZ login returned no token", 502)
    try:
        me = httpx.get(base + "/auth/me", headers={"Authorization": "Bearer " + token},
                       trust_env=False, timeout=15)
    except httpx.HTTPError as exc:
        raise HubLoginError("HZ identity unavailable: " + str(exc)[:120], 502) from exc
    if me.status_code != 200:
        raise HubLoginError("HZ identity rejected", 502)
    user = me.json()
    if not user.get("sases_id") or not user.get("username"):
        raise HubLoginError("HZ identity incomplete", 502)
    return {"user_id": user.get("user_id"), "username": str(user["username"]),
            "sases_id": str(user["sases_id"]), "token": token}


def _local_user_for_hub(identity: dict) -> tuple[int, bool]:
    username = identity["username"]
    sases_id = identity["sases_id"]
    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id,sases_id FROM users WHERE sases_id=?", (sases_id,))
        row = cur.fetchone()
        if row:
            return int(row["id"]), False
        cur.execute("SELECT id,sases_id FROM users WHERE username=?", (username,))
        existing = cur.fetchone()
        if existing:
            raise HubLoginError(
                "local username already belongs to another account; link it explicitly first",
                409,
            )
        # A random local password is intentional: the hub password is never
        # persisted and this local account is entered through /auth/hz-login.
        cur.execute(
            "INSERT INTO users (username,password_hash,sases_id) VALUES (?,?,?)",
            (username, hash_password(secrets.token_urlsafe(32)), sases_id),
        )
        return int(cur.lastrowid), True


def _hub_error_detail(resp, fallback: str) -> str:
    try:
        data = resp.json()
        detail = data.get("detail") or data.get("error") or data.get("message")
        if isinstance(detail, list):
            detail = detail[0].get("msg") if detail and isinstance(detail[0], dict) else detail
        return str(detail or fallback)[:180]
    except Exception:
        return fallback


def register_with_hub(username: str, password: str, email: str = "",
                      on_identity=None) -> dict:
    username = (username or "").strip()
    password = password or ""
    email = (email or "").strip() or None
    if not username or not password:
        raise HubLoginError("username and password required", 400)
    base = hub_url()
    try:
        resp = httpx.post(base + "/auth/register",
                          json={"username": username, "password": password, "email": email},
                          trust_env=False, timeout=20)
    except httpx.HTTPError as exc:
        raise HubLoginError("HZ registration unavailable: " + str(exc)[:120], 502) from exc
    if resp.status_code != 200:
        raise HubLoginError(_hub_error_detail(resp, "HZ registration rejected"), resp.status_code)
    # HZ is the account authority; now create the local mapping/session.
    return login_with_hub(username, password, on_identity=on_identity)


def reset_password_with_hub(username: str, email: str, new_password: str) -> dict:
    username = (username or "").strip()
    email = (email or "").strip()
    new_password = new_password or ""
    if not username or not email or not new_password:
        raise HubLoginError("username, email and new password required", 400)
    base = hub_url()
    try:
        resp = httpx.post(base + "/auth/reset-password",
                          json={"username": username, "email": email,
                                "new_password": new_password},
                          trust_env=False, timeout=20)
    except httpx.HTTPError as exc:
        raise HubLoginError("HZ password reset unavailable: " + str(exc)[:120], 502) from exc
    if resp.status_code != 200:
        raise HubLoginError(_hub_error_detail(resp, "HZ password reset failed"), resp.status_code)
    try:
        return resp.json()
    except Exception:
        return {"status": "ok", "message": "密码已重置，请用新密码登录"}


def login_with_hub(username: str, password: str, on_identity=None) -> dict:
    username = (username or "").strip()
    if not username or not password:
        raise HubLoginError("username and password required", 400)
    identity = _hub_identity(username, password)
    local_id, created = _local_user_for_hub(identity)
    with db_cursor() as cur:
        cur.execute("SELECT id,username,sases_id FROM users WHERE id=?", (local_id,))
        row = cur.fetchone()
    if not row:
        raise HubLoginError("local account could not be created", 500)
    if on_identity is not None:
        try:
            on_identity(hub_url(), identity['token'])
        except Exception:
            pass

    base_sync = None
    watcher = None
    if os.environ.get("SASES_HUB_AUTO_BASE_SYNC", "1") != "0":
        try:
            from . import hub_sync_service
            base_sync = hub_sync_service.sync_local_base(local_id, identity["token"], hub_url())
            watcher = hub_sync_service.start_watcher(
                local_id, identity["token"], hub_url(),
                previous_fingerprint=(base_sync or {}).get("fingerprint") if isinstance(base_sync, dict) else None,
                device_id=str((base_sync or {}).get("device_id") or "") if isinstance(base_sync, dict) else "",
            )
            if isinstance(base_sync, dict) and base_sync.get("device_id"):
                from . import remote_device_command_service
                remote_device_command_service.start_poller(
                    local_id, identity["token"], hub_url(), str(base_sync["device_id"]),
                )
        except Exception as exc:  # login must not fail because a background sync failed
            if base_sync is None:
                base_sync = {"ok": False, "error": type(exc).__name__}

    return {
        "access_token": create_access_token(local_id),
        "token_type": "bearer",
        "user_id": local_id,
        "username": row["username"],
        "sases_id": row["sases_id"],
        "hub_user_id": identity["user_id"],
        "created": created,
        "base_sync": base_sync,
        "sync_watcher": watcher,
    }
