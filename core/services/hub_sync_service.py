"""Push a local node's base configuration to the HZ account sync plane.

The HZ login proves the account. This module reuses that proof token and the
local session to register the node as a device and push only base
configuration: profile, personality, model metadata, agents and devices. It
never sends model weights, API keys, conversations or files.

The optional watcher runs only while the local process is alive. The HZ bearer
token is encrypted with the local instance secret before it is stored in the
local `hub_sessions` table; no browser or API returns it. It is restored on
startup so a local 8001 restart does not force another HZ login.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import threading
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from core.security import SECRET_KEY, create_access_token

SECRET_KEYS = {
    "api_key", "api_key_encrypted", "password", "password_hash", "secret",
    "token", "access_token", "refresh_token", "private_key", "jwt_secret",
    "credits", "email",
}
DEVICE_VOLATILE_KEYS = {"online", "last_seen"}

_watchers: dict[int, dict] = {}
_watchers_lock = threading.Lock()


def _session_cipher():
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(hashlib.sha256(str(SECRET_KEY).encode("utf-8")).digest())
    return Fernet(key)


def _ensure_hub_sessions(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS hub_sessions("
        "local_user_id INTEGER PRIMARY KEY, hub_base TEXT NOT NULL, "
        "token_encrypted TEXT NOT NULL, device_id TEXT DEFAULT '', updated_at TEXT)"
    )


def save_hub_session(local_user_id: int, hub_token: str, hub_base: str, device_id: str = "") -> None:
    if not hub_token or not hub_base:
        return
    from core.db import db_cursor
    encrypted = _session_cipher().encrypt(str(hub_token).encode("utf-8")).decode("ascii")
    with db_cursor(commit=True) as cur:
        _ensure_hub_sessions(cur)
        cur.execute(
            "INSERT INTO hub_sessions(local_user_id,hub_base,token_encrypted,device_id,updated_at) "
            "VALUES(?,?,?,?,?) ON CONFLICT(local_user_id) DO UPDATE SET "
            "hub_base=excluded.hub_base, token_encrypted=excluded.token_encrypted, "
            "device_id=excluded.device_id, updated_at=excluded.updated_at",
            (int(local_user_id), str(hub_base).rstrip("/"), encrypted,
             str(device_id or ""), datetime.now(timezone.utc).isoformat()),
        )


def load_hub_sessions() -> list[dict]:
    from core.db import db_cursor
    rows = []
    try:
        with db_cursor() as cur:
            _ensure_hub_sessions(cur)
            rows = cur.execute(
                "SELECT local_user_id,hub_base,token_encrypted,device_id,updated_at "
                "FROM hub_sessions ORDER BY local_user_id"
            ).fetchall()
    except Exception:
        return []
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["hub_token"] = _session_cipher().decrypt(
                str(item.pop("token_encrypted")).encode("ascii")
            ).decode("utf-8")
        except Exception:
            continue
        out.append(item)
    return out


def restore_sessions() -> int:
    """Restore HZ watchers/pollers after a local runtime restart."""
    restored = 0
    for item in load_hub_sessions():
        try:
            start_watcher(
                int(item["local_user_id"]), str(item["hub_token"]), str(item["hub_base"]),
                device_id=str(item.get("device_id") or ""),
            )
            if item.get("device_id"):
                from . import remote_device_command_service
                remote_device_command_service.start_poller(
                    int(item["local_user_id"]), str(item["hub_token"]),
                    str(item["hub_base"]), str(item["device_id"]),
                )
            restored += 1
        except Exception:
            pass
    return restored


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if str(k).lower() not in SECRET_KEYS}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _local_base() -> str:
    return (os.environ.get("SASES_LOCAL_BASE") or "http://127.0.0.1:8001").rstrip("/")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get(base: str, token: str, path: str, timeout: float = 15) -> Any:
    response = httpx.get(base + path, headers={"Authorization": "Bearer " + token},
                         trust_env=False, timeout=timeout)
    if response.status_code != 200:
        raise RuntimeError(f"local {path} -> {response.status_code}")
    return response.json()


def _collect(local_user_id: int, local_base: str) -> tuple[str, list[dict]]:
    local_token = create_access_token(int(local_user_id))
    identity = _get(local_base, local_token, "/devices/identity")
    device_id = str(identity.get("node_id") or "").strip()
    if not device_id:
        raise RuntimeError("local node identity missing")
    profile = _clean(_get(local_base, local_token, "/user/profile") or {})
    personality = _clean(_get(local_base, local_token, "/user/personality") or {})
    models = (_get(local_base, local_token, "/models/list") or {}).get("models") or []
    agents = (_get(local_base, local_token, "/agents/list") or {}).get("agents") or []
    primary = _get(local_base, local_token, "/agents/primary") or {}
    devices = (_get(local_base, local_token, "/devices") or {}).get("devices") or []
    changes: list[dict] = [
        {"collection": "profile", "entity_id": "profile", "op": "upsert", "payload": profile},
        {"collection": "settings", "entity_id": "personality", "op": "upsert", "payload": personality},
    ]
    for model in models:
        if model.get("id"):
            changes.append({"collection": "models", "entity_id": f"{device_id}:model:{model['id']}",
                            "op": "upsert", "payload": _clean(model)})
    for agent in agents:
        if agent.get("agent_id"):
            changes.append({"collection": "agents", "entity_id": f"{device_id}:agent:{agent['agent_id']}",
                            "op": "upsert", "payload": _clean(agent)})
    if primary:
        changes.append({"collection": "agents", "entity_id": f"{device_id}:primary",
                        "op": "upsert", "payload": _clean(primary)})
    for device in devices:
        if device.get("device_id"):
            payload = {k: v for k, v in _clean(device).items() if k not in DEVICE_VOLATILE_KEYS}
            changes.append({"collection": "devices", "entity_id": f"{device_id}:device:{device['device_id']}",
                            "op": "upsert", "payload": payload})
    return device_id, changes


def _fingerprint(changes: list[dict]) -> str:
    raw = json.dumps(changes, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _heartbeat(hub_base: str, hub_token: str, device_id: str) -> None:
    response = httpx.post(
        hub_base.rstrip("/") + "/devices/heartbeat",
        headers={"Authorization": "Bearer " + hub_token},
        json={"device_id": device_id},
        trust_env=False, timeout=15,
    )
    if response.status_code != 200:
        raise RuntimeError(f"hub heartbeat -> {response.status_code}")


def _collection_counts(changes: list[dict]) -> dict:
    return {c: sum(1 for x in changes if x["collection"] == c) for c in
            ("profile", "settings", "models", "agents", "devices")}


def sync_local_base(local_user_id: int, hub_token: str, hub_base: str,
                    local_base: str = "", previous_fingerprint: str | None = None) -> dict:
    local_base = (local_base or _local_base()).rstrip("/")
    device_id, changes = _collect(local_user_id, local_base)
    fingerprint = _fingerprint(changes)
    account_models = {"pushed": 0, "pulled": 0, "ok": False}
    try:
        from . import account_model_sync
        account_models = account_model_sync.sync_account_models(local_user_id, hub_token, hub_base)
    except Exception as exc:
        account_models["error"] = (str(exc) or type(exc).__name__)[:300]
    if previous_fingerprint and fingerprint == previous_fingerprint:
        _heartbeat(hub_base, hub_token, device_id)
        return {"device_id": device_id, "applied": 0, "revision": None, "skipped": True,
                "skipped_count": len(changes), "fingerprint": fingerprint,
                "collections": _collection_counts(changes),
                "account_models": account_models}

    name = socket.gethostname() or "desktop"
    hub_headers = {"Authorization": "Bearer " + hub_token}
    registered = httpx.post(
        hub_base.rstrip("/") + "/devices/register",
        headers=hub_headers,
        json={"device_id": device_id, "name": name, "device_type": "desktop"},
        trust_env=False, timeout=15,
    )
    if registered.status_code not in (200, 409):
        raise RuntimeError(f"hub device register -> {registered.status_code}")
    _heartbeat(hub_base, hub_token, device_id)

    pushed = httpx.post(
        hub_base.rstrip("/") + "/sync/push",
        headers=hub_headers,
        json={"device_id": device_id, "changes": changes},
        trust_env=False, timeout=30,
    )
    if pushed.status_code != 200:
        raise RuntimeError(f"hub sync push -> {pushed.status_code}: {pushed.text[:200]}")
    result = pushed.json()
    applied = int(result.get("applied") or 0)
    skipped_count = int(result.get("skipped") or 0)
    return {"device_id": device_id, "applied": applied, "revision": result.get("revision"),
            "skipped": bool(skipped_count and applied == 0), "skipped_count": skipped_count,
            "fingerprint": fingerprint, "collections": _collection_counts(changes),
            "account_models": account_models}


def _status_locked(state: dict | None) -> dict:
    if not state:
        return {"active": False, "runs": 0, "last_sync_at": "", "last_error": "",
                "fingerprint": "", "interval": 0, "last_result": None}
    thread = state.get("_thread")
    return {
        "active": bool(state.get("active") and thread and thread.is_alive()),
        "runs": int(state.get("runs") or 0),
        "last_sync_at": str(state.get("last_sync_at") or ""),
        "last_error": str(state.get("last_error") or ""),
        "fingerprint": str(state.get("fingerprint") or ""),
        "interval": int(state.get("interval") or 0),
        "last_result": state.get("last_result"),
    }


def watcher_status(local_user_id: int) -> dict:
    with _watchers_lock:
        return _status_locked(_watchers.get(int(local_user_id)))


def get_hub_session(local_user_id: int) -> dict | None:
    """Return the in-memory HZ bearer session for trusted local proxying.

    The token is never returned to a browser/API client; callers are local
    server adapters that relay /devices and /transfer to the same HZ account.
    """
    with _watchers_lock:
        state = _watchers.get(int(local_user_id))
        if not state or not state.get("active"):
            return None
        token = str(state.get("hub_token") or "")
        base = str(state.get("hub_base") or "").rstrip("/")
        if not token or not base:
            return None
        return {"base": base, "token": token}


def _watch_loop(local_user_id: int, state: dict) -> None:
    while True:
        time.sleep(float(state.get("interval") or 60))
        with _watchers_lock:
            token = str(state.get("hub_token") or "")
            hub = str(state.get("hub_base") or "").rstrip("/")
            local = str(state.get("local_base") or "").rstrip("/")
            previous = state.get("fingerprint") or None
        try:
            result = sync_local_base(local_user_id, token, hub, local, previous_fingerprint=previous)
            with _watchers_lock:
                state["runs"] = int(state.get("runs") or 0) + 1
                state["last_sync_at"] = _now()
                state["last_error"] = ""
                state["last_result"] = {k: result.get(k) for k in
                                        ("device_id", "applied", "revision", "skipped", "fingerprint",
                                         "account_models")}
                state["fingerprint"] = result.get("fingerprint") or previous or ""
        except Exception as exc:  # keep the watcher alive unless the token is dead
            text = str(exc)
            with _watchers_lock:
                state["runs"] = int(state.get("runs") or 0) + 1
                state["last_sync_at"] = _now()
                state["last_error"] = text[:300]
                if "-> 401" in text or "-> 403" in text:
                    state["active"] = False
                    break


def start_watcher(local_user_id: int, hub_token: str, hub_base: str,
                  local_base: str = "", previous_fingerprint: str | None = None,
                  interval: int | None = None, device_id: str = "") -> dict:
    if os.environ.get("SASES_HUB_AUTO_BASE_SYNC", "1") == "0" or \
            os.environ.get("SASES_HUB_AUTO_BASE_SYNC_LOOP", "1") == "0":
        return watcher_status(local_user_id)
    local_user_id = int(local_user_id)
    interval = int(interval or os.environ.get("SASES_HUB_SYNC_INTERVAL", "60"))
    interval = max(1, interval)
    with _watchers_lock:
        existing = _watchers.get(local_user_id)
        if existing and existing.get("_thread") and existing["_thread"].is_alive():
            existing["hub_token"] = hub_token
            existing["hub_base"] = hub_base.rstrip("/")
            existing["local_base"] = (local_base or _local_base()).rstrip("/")
            existing["interval"] = interval
            if previous_fingerprint:
                existing["fingerprint"] = previous_fingerprint
            if device_id:
                existing["device_id"] = device_id
            status = _status_locked(existing)
            saved_device = str(existing.get("device_id") or "")
        else:
            state = {
                "hub_token": hub_token,
                "hub_base": hub_base.rstrip("/"),
                "local_base": (local_base or _local_base()).rstrip("/"),
                "interval": interval,
                "fingerprint": previous_fingerprint or "",
                "active": True,
                "runs": 0,
                "last_sync_at": "",
                "last_error": "",
                "last_result": None,
                "device_id": device_id,
            }
            thread = threading.Thread(target=_watch_loop, args=(local_user_id, state),
                                      name=f"hub-sync-{local_user_id}", daemon=True)
            state["_thread"] = thread
            _watchers[local_user_id] = state
            thread.start()
            status = _status_locked(state)
            saved_device = str(state.get("device_id") or "")
    try:
        save_hub_session(local_user_id, hub_token, hub_base, saved_device)
    except Exception:
        pass
    return status
