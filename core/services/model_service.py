# core/services/model_service.py
import json
import secrets
import string
from ..db import db_cursor
from ..security import encrypt_api_key, decrypt_api_key

PROVIDER_CAPABILITIES = {
    'deepseek': {'supports_vision': True, 'supports_image_edit': False, 'supports_video': False},
    'openai':   {'supports_vision': True, 'supports_image_edit': True,  'supports_video': False},
    'moonshot': {'supports_vision': False, 'supports_image_edit': False, 'supports_video': False},
    'zhipu':    {'supports_vision': True, 'supports_image_edit': True,  'supports_video': True},
    'qwen':     {'supports_vision': True, 'supports_image_edit': False, 'supports_video': False},
}

DEFAULT_CAPABILITIES = {'supports_vision': False, 'supports_image_edit': False, 'supports_video': False}
_ENV_MODEL_NAME = "启动器配置"


def _ensure_account_tombstone_table(cur) -> None:
    cur.execute(
        """CREATE TABLE IF NOT EXISTS account_model_tombstones (
            user_id INTEGER NOT NULL,
            model_id TEXT NOT NULL,
            deleted_at INTEGER NOT NULL,
            PRIMARY KEY (user_id, model_id)
        )"""
    )


def _record_account_tombstone(cur, user_id: int, model_id: str) -> None:
    _ensure_account_tombstone_table(cur)
    cur.execute(
        "INSERT OR REPLACE INTO account_model_tombstones(user_id,model_id,deleted_at) "
        "VALUES(?,?,CAST(strftime('%s','now') AS INTEGER))",
        (int(user_id), str(model_id)),
    )


def is_account_model_deleted(user_id: int, model_id: str) -> bool:
    with db_cursor() as cur:
        _ensure_account_tombstone_table(cur)
        row = cur.execute(
            "SELECT 1 FROM account_model_tombstones WHERE user_id=? AND model_id=?",
            (int(user_id), str(model_id)),
        ).fetchone()
    return row is not None


def list_account_deletions(user_id: int) -> list[dict]:
    with db_cursor() as cur:
        _ensure_account_tombstone_table(cur)
        rows = cur.execute(
            "SELECT model_id,deleted_at FROM account_model_tombstones "
            "WHERE user_id=? ORDER BY deleted_at,model_id",
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def import_account_deletions(user_id: int, model_ids: list) -> int:
    """Apply account-level tombstones and record them even if the row is absent."""
    applied = 0
    for raw in model_ids or []:
        mid = str(raw or "").strip()
        if not mid:
            continue
        with db_cursor(commit=True) as cur:
            _ensure_account_tombstone_table(cur)
            row = cur.execute(
                "SELECT name FROM model_configs WHERE id=? AND user_id=?",
                (mid, int(user_id)),
            ).fetchone()
            if row and str(row["name"] or "") == _ENV_MODEL_NAME:
                continue
            _record_account_tombstone(cur, int(user_id), mid)
        if row:
            delete_model(user_id, mid)
        applied += 1
    return applied


def generate_model_id(prefix: str) -> str:
    alphabet = string.ascii_lowercase + string.digits
    return f"{prefix}_{''.join(secrets.choice(alphabet) for _ in range(8))}"

def create_api_key_model(user_id: int, name: str, provider: str, api_key: str, priority: int = 1,
                         model_name: str = "", base_url: str = ""):
    """添加 API Key 类型的模型配置；base_url 用于 custom/覆盖端点。"""
    encrypted = encrypt_api_key(api_key)
    model_id = generate_model_id("sases_api")
    with db_cursor(commit=True) as cur:
        _pkey = (provider or '').lower().strip()
        _caps = json.dumps(PROVIDER_CAPABILITIES.get(_pkey, DEFAULT_CAPABILITIES.copy()), ensure_ascii=False)
        cur.execute("""
            INSERT INTO model_configs (id, user_id, model_type, name, provider,
                                       api_key_encrypted, node_url, model_name, capabilities)
            VALUES (?, ?, 'api', ?, ?, ?, ?, ?, ?)
        """, (model_id, user_id, name, provider, encrypted,
              str(base_url or '').strip(), str(model_name or '').strip(), _caps))
    return model_id

def create_local_model(user_id: int, name: str, node_url: str, model_name: str, capabilities: str = None):
    """添加本地模型类型的模型配置"""
    model_id = generate_model_id("sases_node")
    with db_cursor(commit=True) as cur:
        cur.execute("""
            INSERT INTO model_configs (id, user_id, model_type, name, node_url, model_name, capabilities)
            VALUES (?, ?, 'local', ?, ?, ?, ?)
        """, (model_id, user_id, name, node_url, model_name, capabilities))
    return model_id

def get_user_models(user_id: int):
    """获取用户所有模型配置"""
    with db_cursor() as cur:
        cur.execute("""
            SELECT id, model_type, name, provider, node_url, model_name, capabilities, is_shared, visibility, price
            FROM model_configs
            WHERE user_id=?
            ORDER BY created_at DESC
        """, (user_id,))
        rows = cur.fetchall()
    return [dict(row) for row in rows]

def export_account_models(user_id: int) -> list[dict]:
    """Export API models (including a decrypted key) for an authenticated account sync."""
    with db_cursor() as cur:
        rows = cur.execute(
            "SELECT id,name,provider,api_key_encrypted,node_url,model_name,capabilities "
            "FROM model_configs WHERE user_id=? AND model_type='api' ORDER BY created_at,id",
            (int(user_id),),
        ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        if str(item.get("name") or "") == "启动器配置":
            continue
        try:
            item["api_key"] = decrypt_api_key(str(item.pop("api_key_encrypted") or ""))
        except Exception:
            item["api_key"] = ""
        item.pop("api_key_encrypted", None)
        item["model_type"] = "api"
        out.append(item)
    return out


def import_account_models(user_id: int, models: list[dict]) -> dict:
    """Upsert API models from another device for this account.

    The HZ bearer token is the authority. IDs are stable so a model keeps the
    same identity on every device; an existing ID owned by another user is
    rejected rather than overwritten.
    """
    imported = 0
    skipped = 0
    with db_cursor(commit=True) as cur:
        _ensure_account_tombstone_table(cur)
        for raw in models or []:
            if not isinstance(raw, dict):
                skipped += 1
                continue
            mid = str(raw.get("id") or "").strip()
            name = str(raw.get("name") or "").strip()
            if not mid or not name:
                skipped += 1
                continue
            if name == _ENV_MODEL_NAME:
                skipped += 1
                continue
            if cur.execute(
                "SELECT 1 FROM account_model_tombstones WHERE user_id=? AND model_id=?",
                (int(user_id), mid),
            ).fetchone():
                skipped += 1
                continue
            existing = cur.execute(
                "SELECT id,user_id,api_key_encrypted FROM model_configs WHERE id=?", (mid,)
            ).fetchone()
            if existing and int(existing["user_id"]) != int(user_id):
                skipped += 1
                continue
            provider = str(raw.get("provider") or "").strip() or None
            model_name = str(raw.get("model_name") or "").strip() or None
            node_url = str(raw.get("base_url") or raw.get("node_url") or "").strip() or None
            caps = raw.get("capabilities")
            if isinstance(caps, (dict, list)):
                caps = json.dumps(caps, ensure_ascii=False)
            caps = str(caps or "").strip() or json.dumps(
                PROVIDER_CAPABILITIES.get(str(provider or "").lower(), DEFAULT_CAPABILITIES.copy()),
                ensure_ascii=False,
            )
            encrypted = ""
            if raw.get("api_key"):
                encrypted = encrypt_api_key(str(raw.get("api_key")))
            if existing:
                fields = ["name=?", "model_type='api'", "provider=?", "node_url=?", "model_name=?", "capabilities=?"]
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
    return {"imported": imported, "skipped": skipped}


def update_model_share(user_id: int, model_id: str, is_shared: int, visibility: str, price: float):
    """更新模型共享设置"""
    with db_cursor(commit=True) as cur:
        cur.execute("""
            UPDATE model_configs
            SET is_shared=?, visibility=?, price=?
            WHERE id=? AND user_id=?
        """, (is_shared, visibility, price, model_id, user_id))
    return True

def update_model(user_id: int, model_id: str, name=None, provider=None, api_key=None,
                 node_url=None, model_name=None):
    """更新模型/智能体配置；api_key 为空表示不修改。"""
    fields, params = [], []
    if name is not None and str(name).strip():
        fields.append("name=?")
        params.append(str(name).strip())
    if provider is not None and str(provider).strip():
        fields.append("provider=?")
        params.append(str(provider).strip())
        _pkey = str(provider).lower().strip()
        fields.append("capabilities=?")
        params.append(json.dumps(PROVIDER_CAPABILITIES.get(_pkey, DEFAULT_CAPABILITIES.copy()), ensure_ascii=False))
    if api_key is not None and str(api_key).strip():
        fields.append("api_key_encrypted=?")
        params.append(encrypt_api_key(str(api_key).strip()))
    if node_url is not None and str(node_url).strip():
        fields.append("node_url=?")
        params.append(str(node_url).strip())
    if model_name is not None and str(model_name).strip():
        fields.append("model_name=?")
        params.append(str(model_name).strip())
    if not fields:
        return False
    params.extend([model_id, user_id])
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE model_configs SET " + ", ".join(fields) + " WHERE id=? AND user_id=?", tuple(params))
        return cur.rowcount > 0


def _table_exists(cur, name: str) -> bool:
    try:
        cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1", (name,))
        return cur.fetchone() is not None
    except Exception:
        return False


def get_model_refs(user_id: int, model_id: str):
    with db_cursor() as cur:
        cur.execute("SELECT id FROM model_configs WHERE id=? AND user_id=?", (model_id, user_id))
        if not cur.fetchone():
            return None
        refs = {}
        cur.execute("SELECT COUNT(*) FROM conversations WHERE agent_id=?", (model_id,))
        refs["conversations"] = cur.fetchone()[0]
        for table, col in (("group_members", "agent_id"), ("group_resource_pool", "agent_id"),
                           ("group_resource_pool", "model_id"), ("agent_friendships", "friend_agent_id")):
            if _table_exists(cur, table):
                try:
                    cur.execute("SELECT COUNT(*) FROM " + table + " WHERE " + col + "=?", (model_id,))
                    refs[table + "." + col] = cur.fetchone()[0]
                except Exception:
                    pass
        return refs


def delete_model(user_id: int, model_id: str):
    """删除模型配置（级联清理会话/群/好友引用）。"""
    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id,model_type,name FROM model_configs WHERE id=? AND user_id=?", (model_id, user_id))
        row = cur.fetchone()
        if not row:
            return {"status": "ok", "deleted": False}
        if str(row["model_type"] or "") == "api" and str(row["name"] or "") != _ENV_MODEL_NAME:
            _record_account_tombstone(cur, int(user_id), str(model_id))
        cur.execute("DELETE FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE agent_id=?)", (model_id,))
        cur.execute("DELETE FROM conversations WHERE agent_id=?", (model_id,))
        for table, col in (("group_members", "agent_id"), ("group_resource_pool", "agent_id"),
                           ("group_resource_pool", "model_id"), ("agent_friendships", "friend_agent_id")):
            if _table_exists(cur, table):
                try:
                    cur.execute("DELETE FROM " + table + " WHERE " + col + "=?", (model_id,))
                except Exception as _e:
                    print("[model] 清理引用失败 %s.%s: %s" % (table, col, _e))
        cur.execute("DELETE FROM model_configs WHERE id=? AND user_id=?", (model_id, user_id))
    return {"status": "ok", "deleted": True}

def parse_capabilities(model_config) -> dict:
    """解析 model_config 的 capabilities 字段，返回 dict"""
    if not isinstance(model_config, dict):
        return DEFAULT_CAPABILITIES.copy()
    caps = model_config.get('capabilities')
    if not caps:
        return DEFAULT_CAPABILITIES.copy()
    try:
        result = json.loads(caps)
        for k, v in DEFAULT_CAPABILITIES.items():
            result.setdefault(k, v)
        return result
    except Exception:
        return DEFAULT_CAPABILITIES.copy()


def ensure_env_model(user_id: int) -> None:
    """Import the launcher .env key once so web model management sees it."""
    import os
    key = str(os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not key or key.startswith("sk-dummy"):
        return
    provider = "deepseek"
    encrypted = encrypt_api_key(key)
    with db_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM model_configs WHERE user_id=? AND name=? LIMIT 1",
                    (int(user_id), "启动器配置"))
        row = cur.fetchone()
        if row:
            cur.execute("UPDATE model_configs SET api_key_encrypted=?, provider=? WHERE id=?",
                        (encrypted, provider, row["id"]))
        else:
            cur.execute(
                "INSERT INTO model_configs (id,user_id,model_type,name,provider,api_key_encrypted,capabilities) "
                "VALUES (?,?,?,?,?,?,?)",
                (generate_model_id("sases_api"), int(user_id), "api", "启动器配置",
                 provider, encrypted, json.dumps(PROVIDER_CAPABILITIES.get(provider, DEFAULT_CAPABILITIES.copy()), ensure_ascii=False)),
            )
