# core/services/chat_service.py
import base64
import httpx
from ..db import db_cursor
from ..security import decrypt_api_key, normalize_provider


async def call_agent_chat(user_id: int, agent_id: str, query: str, conversation_id: int | None = None):
    history = None
    if conversation_id is not None:
        with db_cursor() as cur:
            owned = cur.execute(
                "SELECT id FROM conversations WHERE id=? AND user_id=?",
                (int(conversation_id), int(user_id)),
            ).fetchone()
            if not owned:
                raise PermissionError("会话不存在或无权限")
            if cur.execute(
                "SELECT id FROM messages WHERE conversation_id=? LIMIT 1",
                (int(conversation_id),),
            ).fetchone():
                rows = cur.execute(
                    "SELECT sender,content FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 20",
                    (int(conversation_id),),
                ).fetchall()
                history = []
                for row in reversed(rows):
                    sender = str(row["sender"] or "")
                    if sender not in ("user", "assistant", "friend"):
                        continue
                    role = "assistant" if sender in ("assistant", "friend") else "user"
                    content = str(row["content"] or "").strip()
                    if content:
                        history.append({"role": role, "content": content})
    """根据智能体 ID 调用模型并返回回复文本"""
    # 查询模型配置，允许本人或好友
    with db_cursor() as cur:
        cur.execute("""
            SELECT mc.*
            FROM model_configs mc
            WHERE mc.id = ?
              AND (
                mc.user_id = ?
                OR mc.id IN (
                    SELECT friend_agent_id FROM agent_friendships
                    WHERE user_id = ? AND status = 'accepted'
                )
              )
        """, (agent_id, user_id, user_id))
        row = cur.fetchone()

    if not row:
        raise PermissionError("智能体不存在或无权访问")
    model_config = dict(row)

    if conversation_id is not None:
        history = (history or []) + [{"role": "user", "content": query}]
    reply = await call_model_with_config(
        model_config, query, user_id=user_id, purpose="agent_chat", messages=history
    )
    if conversation_id is not None:
        try:
            from . import work_service
            work_service.insert_user_message(int(conversation_id), query)
            work_service.insert_assistant_message(int(conversation_id), str(reply), sender_agent_id=agent_id)
        except Exception:
            pass
    return reply


async def call_default_agent_chat(user_id: int, query: str, return_usage: bool = False):
    """未指定 agent_id 时，优先使用用户选中的 primary agent。

    API Key 模型和本地模型都在 model_configs 里，因此默认聊天也必须遵守
    用户选中的 primary_agent_id；只有没有选中可用模型时才回退到历史 API 模型。
    """
    row = None
    with db_cursor() as cur:
        try:
            cur.execute("SELECT primary_agent_id FROM user_settings WHERE user_id=?", (user_id,))
            setting = cur.fetchone()
            primary_id = ""
            if setting:
                primary_id = str((setting["primary_agent_id"] if isinstance(setting, dict) else setting[0]) or "")
            if primary_id:
                cur.execute("SELECT * FROM model_configs WHERE id=? AND user_id=?", (primary_id, user_id))
                row = cur.fetchone()
        except Exception:
            row = None
        if not row:
            cur.execute("""
                SELECT * FROM model_configs
                WHERE user_id=? AND model_type='api'
                ORDER BY created_at DESC LIMIT 1
            """, (user_id,))
            row = cur.fetchone()

    if not row:
        raise ValueError("请先在“我的→模型管理”中添加模型")
    model_config = dict(row)

    return await call_model_with_config(model_config, query, user_id=user_id, purpose="node_editor_intent", return_usage=return_usage)


async def call_model_with_config(model_config: dict, query: str, user_id: int = 0, conversation_id: str | None = None, purpose: str = "chat", return_usage: bool = False, messages=None):
    """根据模型配置调用云端或本地模型，返回回复文本"""
    try:
        if model_config["model_type"] == "api":
            provider = normalize_provider(model_config["provider"])
            api_key = decrypt_api_key(model_config["api_key_encrypted"])
            if not api_key:
                raise Exception("API Key 解密失败")

            if provider == "deepseek":
                api_base = "https://api.deepseek.com/v1"
                model_name = "deepseek-chat"
            elif provider == "moonshot":
                api_base = "https://api.moonshot.cn/v1"
                model_name = "moonshot-v1-8k"
            elif provider == "openai":
                api_base = "https://api.openai.com/v1"
                model_name = "gpt-3.5-turbo"
            else:
                raise Exception(f"不支持的供应商: {provider}")

            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(
                    f"{api_base}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={"model": model_name, "messages": [{"role": "user", "content": query}], "temperature": 0.7}
                )
                if resp.status_code != 200:
                    raise Exception(f"上游API错误 ({resp.status_code}): {resp.text}")
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                usage_out = {}
                try:
                    from . import llm_usage_service
                    u = data.get("usage") or {}
                    usage_out = {"prompt_tokens": int(u.get("prompt_tokens") or 0), "completion_tokens": int(u.get("completion_tokens") or 0), "total_tokens": int(u.get("total_tokens") or 0)}
                    pt = int(u.get("prompt_tokens") or 0)
                    ct = int(u.get("completion_tokens") or 0)
                    tt = int(u.get("total_tokens") or (pt + ct))
                    if user_id and tt > 0:
                        llm_usage_service.record(user_id, conversation_id, model_name, purpose, pt, ct, tt,
                                                 int(u.get("prompt_cache_hit_tokens") or 0))
                except Exception as _e:
                    print("[usage] chat record skipped: " + str(_e))
                if return_usage:
                    return content, usage_out
                return content

        elif model_config["model_type"] == "local":
            node_url = model_config["node_url"].rstrip("/")
            model_name = model_config["model_name"]
            if node_url.endswith("/remote-models/v1") or node_url.endswith("/remote-models"):
                api_base = node_url if node_url.endswith("/v1") else node_url + "/v1"
                async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
                    resp = await client.post(
                        f"{api_base}/chat/completions",
                        json={"model": model_name, "messages": messages or [{"role": "user", "content": query}]}
                    )
                    if resp.status_code != 200:
                        raise Exception(f"远程模型错误 ({resp.status_code}): {resp.text}")
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    usage_out = data.get("usage") or {}
                    try:
                        from . import llm_usage_service
                        if user_id:
                            llm_usage_service.record(
                                user_id, conversation_id, model_name, purpose,
                                int(usage_out.get("prompt_tokens") or 0),
                                int(usage_out.get("completion_tokens") or 0),
                                int(usage_out.get("total_tokens") or 0),
                            )
                    except Exception as _e:
                        print("[usage] remote record skipped: " + str(_e))
                    if return_usage:
                        return content, usage_out
                    return content
            async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
                resp = await client.post(
                    f"{node_url}/api/generate",
                    json={"model": model_name, "prompt": query, "stream": False,
                          "options": {"num_gpu": 0}}
                )
                if resp.status_code != 200:
                    raise Exception(f"本地模型错误 ({resp.status_code}): {resp.text}")
                data = resp.json()
                content = data.get("response", "")
                usage_out = {}
                try:
                    from . import llm_usage_service
                    if user_id:
                        pt = max(1, len(query) // 4)
                        ct = max(1, len(content) // 4)
                        usage_out = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
                        llm_usage_service.record(user_id, conversation_id, model_name, purpose, pt, ct, pt + ct)
                except Exception as _e:
                    print("[usage] local record skipped: " + str(_e))
                if return_usage:
                    return content, usage_out
                return content

        else:
            raise Exception("未知模型类型")
    except Exception as e:
        raise e
