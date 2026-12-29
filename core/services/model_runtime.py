# core/services/model_runtime.py
# -*- coding: utf-8 -*-
"""按 agent_id 解析模型配置，供子智能体/多模型 loop 使用。"""
import json
import os
from types import SimpleNamespace

import httpx

from ..db import db_cursor
from ..security import decrypt_api_key, normalize_provider


def provider_endpoint(provider, cfg):
    """Resolve an API model endpoint.  A custom base_url is stored in node_url."""
    p = normalize_provider(provider)
    override = str(cfg.get("node_url") or "").strip().rstrip("/")
    base = override if override.startswith(("http://", "https://")) else {
        "deepseek": "https://api.deepseek.com/v1",
        "moonshot": "https://api.moonshot.cn/v1",
        "openai": "https://api.openai.com/v1",
        "qwen": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "zhipu": "https://open.bigmodel.cn/api/paas/v4",
        "claude": "https://api.anthropic.com/v1",
    }.get(p)
    model = str(cfg.get("model_name") or "").strip() or {
        "deepseek": "deepseek-chat",
        "moonshot": "moonshot-v1-8k",
        "openai": "gpt-3.5-turbo",
        "qwen": "qwen-plus",
        "zhipu": "glm-4-flash",
        "claude": "claude-3-5-sonnet-latest",
    }.get(p, "")
    if not base or not model:
        return None
    return p, base, model


def resolve(user_id, agent_id):
    if not agent_id:
        return None
    with db_cursor() as cur:
        cur.execute("SELECT * FROM model_configs WHERE id=? AND user_id=?", (str(agent_id), int(user_id)))
        row = cur.fetchone()
        if not row:
            # Child runs use the internal supervisor id "sases_assistant",
            # which is not a model_configs.id.  Reuse the user's own
            # configured execution model instead of falling back to the
            # process-wide model/key.
            cur.execute(
                "SELECT * FROM model_configs WHERE user_id=? AND name=? ORDER BY id LIMIT 1",
                (int(user_id), "执行"),
            )
            row = cur.fetchone()
        if not row:
            cur.execute(
                "SELECT * FROM model_configs WHERE user_id=? AND model_type='api' ORDER BY id LIMIT 1",
                (int(user_id),),
            )
            row = cur.fetchone()
    if not row:
        return None
    cfg = dict(row)
    if cfg.get("model_type") == "local":
        try:
            from openai import OpenAI
            base = str(cfg.get("node_url") or "").rstrip("/")
            model = str(cfg.get("model_name") or "")
            if not base or not model:
                return None
            if not base.endswith("/v1"):
                base = base + "/v1"
            # Ollama exposes an OpenAI-compatible endpoint.  Use the same
            # client/tool-message path as API-key models instead of a
            # local-only adapter.
            _client = OpenAI(api_key="ollama", base_url=base)
            # Local models must not fall back to Ollama's small default
            # context. Keep the unified OpenAI-compatible client.
            try:
                _num_ctx = int(os.environ.get("SASES_LOCAL_NUM_CTX", "8192") or 8192)
                _client._sases_local_options = {"num_ctx": _num_ctx}
            except Exception:
                pass
            try:
                _client._sases_provider = "local"
            except Exception:
                pass
            return {"client": _client,
                    "model": model, "agent_id": cfg.get("id"), "name": cfg.get("name") or model}
        except Exception as e:
            print("[model] local resolve 失败: " + str(e))
            return None
    if cfg.get("model_type") != "api":
        return None
    try:
        from openai import OpenAI
        provider = normalize_provider(cfg.get("provider"))
        key = decrypt_api_key(cfg.get("api_key_encrypted"))
        if not key:
            return None
        endpoint = provider_endpoint(provider, cfg)
        if not endpoint:
            return None
        provider, base, model = endpoint
        client_kwargs = {"api_key": key, "base_url": base}
        if provider == "claude":
            client_kwargs["default_headers"] = {"anthropic-version": "2023-06-01"}
        _client = OpenAI(**client_kwargs)
        try:
            _client._sases_provider = provider
        except Exception:
            pass
        return {"client": _client, "model": model,
                "agent_id": cfg.get("id"), "name": cfg.get("name") or model}
    except Exception as e:
        print("[model] resolve 失败: " + str(e))
        return None
