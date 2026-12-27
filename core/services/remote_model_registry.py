"""Projection of device-scoped remote models into HZ model_configs.

HZ stores only a virtual model row. The actual model name/device is encoded in
the row and the model remains on the target device.
"""
from __future__ import annotations

import hashlib

from core.db import db_cursor

from . import sync_service

HZ_REMOTE_BASE = "http://127.0.0.1:8001/remote-models"


def project_account(account_id: int) -> int:
    effective = sync_service.effective(int(account_id)) or {}
    count = 0
    with db_cursor(commit=True) as cur:
        for item in effective.get("items", []):
            if item.get("collection") != "models":
                continue
            payload = item.get("payload") or {}
            if payload.get("model_type") != "local" or not payload.get("model_name"):
                continue
            device_id = str(item.get("device_id") or "")
            model_name = str(payload.get("model_name"))
            source = str(item.get("entity_id") or payload.get("id") or (device_id + ":" + model_name))
            digest = hashlib.sha1((device_id + ":" + source).encode("utf-8")).hexdigest()[:20]
            model_id = "sases_remote_" + digest
            display = str(payload.get("name") or model_name) + " (远程)"
            remote_model = f"remote:{int(account_id)}:{device_id}:{model_name}"
            exists = cur.execute("SELECT id FROM model_configs WHERE id=?", (model_id,)).fetchone()
            if exists:
                cur.execute(
                    "UPDATE model_configs SET user_id=?,model_type='local',name=?,provider='remote',"
                    "node_url=?,model_name=?,capabilities=?,is_shared=0,visibility='private' WHERE id=?",
                    (int(account_id), display, HZ_REMOTE_BASE, remote_model,
                     payload.get("capabilities"), model_id),
                )
            else:
                cur.execute(
                    "INSERT INTO model_configs(id,user_id,model_type,name,provider,node_url,model_name,capabilities,is_shared,visibility) "
                    "VALUES(?,?,'local',?,'remote',?,?,?,0,'private')",
                    (model_id, int(account_id), display, HZ_REMOTE_BASE, remote_model,
                     payload.get("capabilities")),
                )
            count += 1
    return count
