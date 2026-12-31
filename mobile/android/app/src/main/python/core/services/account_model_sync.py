"""Account-level API model sync for HZ-linked local nodes.

HZ owns the account and its API model configurations. A local node still owns
its model calls and local encrypted storage; HZ is only the account sync point.
Local-only models (model_type='local') stay device-scoped.
"""
from __future__ import annotations

from typing import Any

import httpx

from core.db import db_cursor
from core.security import decrypt_api_key, encrypt_api_key

_ENV_MODEL_NAME = "启动器配置"


def _local_api_models(user_id: int) -> list[dict]:
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT id,name,provider,api_key_encrypted,node_url,model_name,capabilities "
            "FROM model_configs WHERE user_id=? AND model_type='api' ORDER BY created_at,id",
            (int(user_id),),
        ).fetchall()
    out: list[dict] = []
    for row in rows:
        if str(row["name"] or "") == _ENV_MODEL_NAME:
            continue
        try:
            key = decrypt_api_key(str(row["api_key_encrypted"] or ""))
        except Exception:
            key = ""
        out.append({
            "id": row["id"], "name": row["name"], "provider": row["provider"],
            "api_key": key, "model_name": row["model_name"], "base_url": row["node_url"],
            "capabilities": row["capabilities"], "model_type": "api",
        })
    return out


def _push_models(user_id: int, hub_token: str, hub_base: str) -> tuple[int, int]:
    from core.services import model_service

    models = _local_api_models(user_id)
    deleted = [row["model_id"] for row in model_service.list_account_deletions(user_id)]
    if not models and not deleted:
        return 0, 0
    response = httpx.post(
        hub_base.rstrip("/") + "/models/account/import",
        headers={"Authorization": "Bearer " + hub_token},
        json={"models": models, "deleted": deleted}, trust_env=False, timeout=20,
    )
    if response.status_code != 200:
        raise RuntimeError("HZ model import -> " + str(response.status_code))
    return int(response.json().get("imported") or 0), len(deleted)


def _pull_models(user_id: int, hub_token: str, hub_base: str) -> tuple[int, int]:
    from core.services import model_service

    response = httpx.get(
        hub_base.rstrip("/") + "/models/account/export",
        headers={"Authorization": "Bearer " + hub_token},
        trust_env=False, timeout=20,
    )
    if response.status_code != 200:
        raise RuntimeError("HZ model export -> " + str(response.status_code))
    payload = response.json()
    models = payload.get("models") or []
    deleted = payload.get("deleted") or []
    deleted_applied = 0
    for item in deleted:
        mid = str(item.get("model_id") if isinstance(item, dict) else item or "").strip()
        if not mid:
            continue
        if model_service.delete_model(int(user_id), mid).get("deleted"):
            deleted_applied += 1
    imported = 0
    with db_cursor(commit=True) as cur:
        for raw in models:
            if not isinstance(raw, dict):
                continue
            mid = str(raw.get("id") or "").strip()
            name = str(raw.get("name") or "").strip()
            if not mid or not name or name == _ENV_MODEL_NAME:
                continue
            existing = cur.execute(
                "SELECT id,user_id,api_key_encrypted FROM model_configs WHERE id=?", (mid,)
            ).fetchone()
            if existing and int(existing["user_id"]) != int(user_id):
                continue
            encrypted = ""
            if raw.get("api_key"):
                encrypted = encrypt_api_key(str(raw.get("api_key")))
            provider = raw.get("provider")
            model_name = raw.get("model_name")
            node_url = raw.get("base_url") or raw.get("node_url")
            caps = raw.get("capabilities")
            if isinstance(caps, (dict, list)):
                import json as _json
                caps = _json.dumps(caps, ensure_ascii=False)
            if existing:
                fields = ["name=?", "provider=?", "node_url=?", "model_name=?", "capabilities=?"]
                params = [name, provider, node_url, model_name, caps]
                if encrypted:
                    fields.append("api_key_encrypted=?")
                    params.append(encrypted)
                params.extend([mid, int(user_id)])
                cur.execute("UPDATE model_configs SET " + ",".join(fields) +
                            " WHERE id=? AND user_id=?", tuple(params))
            else:
                cur.execute(
                    "INSERT INTO model_configs(id,user_id,model_type,name,provider,api_key_encrypted,"
                    "node_url,model_name,capabilities) VALUES(?,?, 'api', ?, ?, ?, ?, ?, ?)",
                    (mid, int(user_id), name, provider, encrypted, node_url, model_name, caps),
                )
            imported += 1
    return imported, deleted_applied


def sync_account_models(local_user_id: int, hub_token: str, hub_base: str) -> dict:
    """Push local API models and deletions, then pull HZ's account state."""
    result: dict[str, Any] = {"pushed": 0, "pulled": 0, "deleted_pushed": 0,
                              "deleted_pulled": 0, "ok": False}
    try:
        result["pushed"], result["deleted_pushed"] = _push_models(
            int(local_user_id), hub_token, hub_base)
        result["pulled"], result["deleted_pulled"] = _pull_models(
            int(local_user_id), hub_token, hub_base)
        result["ok"] = True
    except Exception as exc:
        result["error"] = (str(exc) or type(exc).__name__)[:300]
    return result
