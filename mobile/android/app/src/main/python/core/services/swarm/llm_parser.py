# core/services/swarm/llm_parser.py
# -*- coding: utf-8 -*-
"""mobile 端 LLM 适配层（S4b1）。

把 S4a 的 fail-closed 占位替换成真正的 httpx 版 OpenAI-compatible client：
- 对外暴露 `client` 与 `MODEL`（agent_loop / agent_compact 的既有导入面不变）；
- `client.chat.completions.create(model=..., messages=..., tools=..., **kwargs)`
  返回带 `choices[0].message.content` / `choices[0].message.tool_calls` 与 `usage` 的对象；
- 配置从 mobile 的 model_configs（primary 行）解析，端点/密钥复用
  core.services.model_runtime.provider_endpoint 与 core.security 的解密/规范化；
- 不伪造调用：配置缺失或请求失败会抛出 llm_client.LLMError 子类。
"""
from __future__ import annotations

import asyncio

from .llm_client import (  # re-export 便于调用方/测试直接引用
    LLMError,
    ModelConfigError,
    OpenAICompatClient,
    ProviderHTTPError,
    ProviderTransportError,
    resolve_primary_target,
)

__all__ = [
    "MODEL", "client", "_call_llm",
    "LLMError", "ModelConfigError", "ProviderHTTPError", "ProviderTransportError",
    "OpenAICompatClient", "resolve_primary_target", "refresh_model",
]

client = OpenAICompatClient()


def refresh_model():
    """解析当前 primary 模型名；解析失败返回空串（调用时报错，不在这里抛）。"""
    try:
        return str(resolve_primary_target().get("model") or "")
    except LLMError:
        return ""
    except Exception:
        return ""


MODEL = refresh_model()


async def _call_llm(prompt, system=None, max_tokens=900, **kwargs):
    """单轮文本补全（agent_compact 用的异步封装）。"""
    messages = []
    if system:
        messages.append({"role": "system", "content": str(system)})
    messages.append({"role": "user", "content": str(prompt)})

    model = str(kwargs.pop("model", "") or "") or refresh_model()
    call_kwargs = dict(kwargs)
    if max_tokens:
        call_kwargs.setdefault("max_tokens", int(max_tokens))

    resp = await asyncio.to_thread(
        client.chat.completions.create,
        model=model or None,
        messages=messages,
        tools=call_kwargs.pop("tools", None),
        **call_kwargs,
    )
    message = resp.choices[0].message
    content = message.get("content") if hasattr(message, "get") else getattr(message, "content", None)
    if not content:
        raise ProviderHTTPError("模型返回空内容（model=%s）" % (model or "auto"))
    return str(content).strip()
