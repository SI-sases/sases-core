# core/services/swarm/llm_client.py
# -*- coding: utf-8 -*-
"""httpx 版 OpenAI-compatible client（mobile 端，供 agent_loop 使用）。

- 不使用 openai / pydantic 包，只依赖 httpx + 标准库。
- 配置来源：mobile 的 model_configs（primary 行，参考 user_settings 的主模型提示）。
- 复用 core.services.model_runtime.provider_endpoint 与
  core.security.decrypt_api_key / normalize_provider。
- 不做任何伪造调用：配置缺失或请求失败一律抛清晰异常。
"""
from __future__ import annotations

import os

import httpx

DEFAULT_TIMEOUT = float(os.environ.get("SASES_MOBILE_LLM_TIMEOUT", "120") or 120)
ANTHROPIC_VERSION = "2023-06-01"

SUPPORTED_PROVIDERS = (
    "deepseek", "openai", "qwen", "zhipu", "claude", "custom", "moonshot",
    "local", "ollama",
)

_API_KEY_FIELDS = ("api_key", "api_key_encrypted", "api_key_cipher", "key", "secret")
_SETTING_PRIMARY_KEYS = (
    "primary_model_id", "primary_model_config_id", "primary_agent_id",
    "primary_model", "default_model_id", "default_model",
)


class LLMError(RuntimeError):
    """mobile LLM 适配层的统一错误基类。"""


class ModelConfigError(LLMError):
    """主模型配置缺失或不合法（无法构造请求）。"""


class ProviderTransportError(LLMError):
    """网络层失败（超时、连接被拒等）。"""


class ProviderHTTPError(LLMError):
    """服务端返回非 2xx 或无法解析的响应。"""


# ---------------------------------------------------------------- 依赖注入（相对/绝对兼容）

def _db_cursor():
    try:
        from ...db import db_cursor  # core.db
    except Exception:  # pragma: no cover - 顶层包导入兜底
        from core.db import db_cursor
    return db_cursor


def _security():
    try:
        from ...security import decrypt_api_key, normalize_provider
    except Exception:  # pragma: no cover
        from core.security import decrypt_api_key, normalize_provider
    return decrypt_api_key, normalize_provider


def _provider_endpoint():
    try:
        from ..model_runtime import provider_endpoint
    except Exception:  # pragma: no cover
        from core.services.model_runtime import provider_endpoint
    return provider_endpoint


# ---------------------------------------------------------------- 响应对象包装

class _Obj(dict):
    """同时支持属性访问和 dict 访问的只读结果对象。"""

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self.get(name)

    def model_dump(self):  # 兼容少量按 pydantic 风格取值的调用点
        return _to_plain(self)


def _wrap(value):
    if isinstance(value, dict):
        return _Obj({k: _wrap(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_wrap(v) for v in value]
    return value


def _to_plain(value):
    if isinstance(value, dict):
        return {k: _to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain(v) for v in value]
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return _to_plain(dump())
        except Exception:
            pass
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "__dict__"):
        return {k: _to_plain(v) for k, v in vars(value).items() if not k.startswith("_")}
    return value


# ---------------------------------------------------------------- 配置解析

def _row_to_dict(row):
    if isinstance(row, dict):
        return dict(row)
    keys = getattr(row, "keys", None)
    if callable(keys):
        return {k: row[k] for k in keys()}
    return dict(row)


def _read_user_settings(db_cursor):
    """尽量把 user_settings 读成 dict；表不存在/结构不同就返回 {}。"""
    try:
        with db_cursor() as cur:
            cur.execute("SELECT * FROM user_settings")
            rows = [_row_to_dict(r) for r in (cur.fetchall() or [])]
    except Exception:
        return {}
    settings = {}
    for row in rows:
        if "key" in row and "value" in row:
            settings[str(row.get("key"))] = row.get("value")
        else:
            settings.update(row)
    return settings


def _load_primary_row():
    """从 model_configs 选 primary 行（user_settings 的主模型提示优先）。"""
    db_cursor = _db_cursor()
    try:
        with db_cursor() as cur:
            cur.execute("SELECT * FROM model_configs ORDER BY id")
            rows = [_row_to_dict(r) for r in (cur.fetchall() or [])]
    except Exception as exc:
        raise ModelConfigError("读取 model_configs 失败: %s" % exc)
    if not rows:
        raise ModelConfigError("model_configs 为空：请先在 mobile 端配置一个模型")

    settings = _read_user_settings(db_cursor)
    for key in _SETTING_PRIMARY_KEYS:
        wanted = settings.get(key)
        if wanted in (None, ""):
            continue
        for row in rows:
            if str(row.get("id")) == str(wanted):
                return row
        for row in rows:
            if wanted and str(row.get("name") or "") == str(wanted):
                return row

    # 与 model_runtime.resolve 保持一致的兜底顺序
    for row in rows:
        if str(row.get("name") or "") == "执行":
            return row
    for row in rows:
        if str(row.get("model_type") or "") in ("api", "local"):
            return row
    return rows[0]


def _api_key_of(cfg):
    raw = ""
    for field in _API_KEY_FIELDS:
        val = cfg.get(field)
        if val:
            raw = str(val)
            break
    if not raw:
        return ""
    decrypt_api_key, _ = _security()
    try:
        return str(decrypt_api_key(raw) or "").strip()
    except Exception as exc:
        raise ModelConfigError("API Key 解密失败: %s" % exc)


def _join(base, path):
    return str(base).rstrip("/") + path


def _target_from_row(cfg):
    """把 model_configs 行转成请求目标（provider/base_url/model/api_key/headers）。"""
    _, normalize_provider = _security()
    provider_endpoint = _provider_endpoint()

    model_type = str(cfg.get("model_type") or "").strip().lower()
    raw_provider = cfg.get("provider") or cfg.get("model_provider") or ""
    provider = normalize_provider(str(raw_provider)) if raw_provider else ""

    node_url = str(cfg.get("node_url") or "").strip().rstrip("/")

    # 本地 Ollama：OpenAI-compatible /v1 端点
    if model_type == "local" or provider in ("local", "ollama"):
        base = node_url
        if not base.startswith(("http://", "https://")):
            base = base or "http://127.0.0.1:11434"
        if not base.endswith("/v1"):
            base = base + "/v1"
        model = str(cfg.get("model_name") or "").strip()
        if not model:
            raise ModelConfigError("本地模型缺少 model_name（model_configs.id=%s）" % cfg.get("id"))
        return {
            "provider": "local",
            "base_url": base,
            "model": model,
            "api_key": "ollama",
            "is_local": True,
            "headers": {},
        }

    if provider == "custom":
        if not node_url.startswith(("http://", "https://")):
            raise ModelConfigError(
                "custom 模型必须在 node_url 填写 http(s) 的 base_url（model_configs.id=%s）" % cfg.get("id")
            )
    if provider and provider not in SUPPORTED_PROVIDERS:
        raise ModelConfigError("不支持的 provider: %r（支持: %s）" % (provider, ", ".join(SUPPORTED_PROVIDERS)))

    resolved = provider_endpoint(provider, cfg)
    if not resolved:
        raise ModelConfigError(
            "无法解析模型端点和模型名（provider=%r, node_url=%r, model_name=%r）"
            % (provider, node_url, cfg.get("model_name"))
        )
    prov, base, model = resolved
    api_key = _api_key_of(cfg)
    headers = {}
    if prov == "claude":
        headers["anthropic-version"] = ANTHROPIC_VERSION
        if api_key:
            headers["x-api-key"] = api_key
            headers["Authorization"] = "Bearer %s" % api_key
    else:
        if not api_key:
            raise ModelConfigError(
                "provider=%s 缺少可用的 API Key（model_configs.id=%s）" % (prov, cfg.get("id"))
            )
        headers["Authorization"] = "Bearer %s" % api_key
    if prov == "claude" and not api_key:
        raise ModelConfigError("claude 缺少可用的 API Key（model_configs.id=%s）" % cfg.get("id"))
    return {
        "provider": prov,
        "base_url": str(base).rstrip("/"),
        "model": str(model),
        "api_key": api_key,
        "is_local": False,
        "headers": headers,
    }


def resolve_primary_target():
    """解析当前 primary 模型的请求目标。"""
    return _target_from_row(_load_primary_row())


# ---------------------------------------------------------------- client

class _Completions:
    def __init__(self, owner):
        self._owner = owner

    def create(self, model=None, messages=None, tools=None, **kwargs):
        return self._owner._create(model=model, messages=messages, tools=tools, **kwargs)


class _Chat:
    def __init__(self, owner):
        self.completions = _Completions(owner)


class OpenAICompatClient:
    """最小 OpenAI-compatible client：只实现 chat.completions.create。"""

    def __init__(self, target_resolver=None, timeout=None):
        self._resolve = target_resolver or resolve_primary_target
        self._timeout = timeout
        self._forced_target = None
        self.chat = _Chat(self)

    # -- 供测试/调试注入目标，不影响正式解析路径
    def configure(self, target=None):
        self._forced_target = dict(target) if target else None
        return self

    def _target(self):
        if self._forced_target is not None:
            return dict(self._forced_target)
        return self._resolve()

    @property
    def model(self):
        try:
            return str(self._target().get("model") or "")
        except LLMError:
            return ""

    def _create(self, model=None, messages=None, tools=None, **kwargs):
        target = self._target()
        model_name = str(model or "").strip() or str(target.get("model") or "")
        if not model_name:
            raise ModelConfigError("未指定模型名且配置中没有 model_name")
        if messages is None:
            raise LLMError("messages 不能为空")
        plain_messages = [_to_plain(m) for m in messages]
        if not plain_messages:
            raise LLMError("messages 不能为空列表")

        extra_headers = kwargs.pop("extra_headers", None) or {}
        extra_body = kwargs.pop("extra_body", None) or {}
        timeout = kwargs.pop("timeout", None)
        if kwargs.pop("stream", False):
            raise LLMError("mobile LLM 适配层不支持 stream=True")
        for drop in ("extra_query", "with_raw_response", "with_streaming_response"):
            kwargs.pop(drop, None)

        body = {"model": model_name, "messages": plain_messages}
        if tools:
            body["tools"] = _to_plain(tools)
        body.update(_to_plain(kwargs))
        body.update(_to_plain(extra_body))

        headers = {"Content-Type": "application/json"}
        headers.update(target.get("headers") or {})
        headers.update({str(k): str(v) for k, v in dict(extra_headers).items()})

        url = _join(target.get("base_url"), "/chat/completions")
        client_timeout = timeout if timeout else (self._timeout or DEFAULT_TIMEOUT)

        try:
            with httpx.Client(timeout=client_timeout) as hc:
                resp = hc.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderTransportError("请求 %s 失败: %s" % (url, exc))

        if resp.status_code >= 400:
            snippet = (resp.text or "")[:400].replace("\n", " ")
            raise ProviderHTTPError(
                "provider=%s 返回 HTTP %s: %s" % (target.get("provider"), resp.status_code, snippet)
            )
        try:
            data = resp.json()
        except Exception as exc:
            raise ProviderHTTPError(
                "provider=%s 返回非 JSON 响应: %s" % (target.get("provider"), str(exc))
            )
        if not isinstance(data, dict) or not data.get("choices"):
            raise ProviderHTTPError(
                "provider=%s 响应缺少 choices: %s" % (target.get("provider"), str(data)[:300])
            )
        wrapped = _wrap(data)
        # message.tool_calls / usage 缺失时返回 None，调用方可自行判空
        first = wrapped["choices"][0]
        if "message" not in first or first.get("message") is None:
            raise ProviderHTTPError("provider=%s 响应缺少 choices[0].message" % target.get("provider"))
        wrapped.setdefault("usage", _Obj())
        return wrapped
