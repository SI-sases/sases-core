"""Bounded main-AGI consumption of SASES feedback inbox items.

This module is a scheduler target adapter. It reuses run_service / agent_loop;
it does not implement another agent loop.
"""
from __future__ import annotations

import json

from ..db import db_cursor
from . import feedback_inbox_service


def _count_open_agent_feedback() -> int:
    try:
        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM agent_feedback WHERE status='open'")
            row = cur.fetchone()
        return int(row["n"] or 0) if row else 0
    except Exception:
        return 0


def _count_unread() -> int:
    try:
        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM feedback_inbox WHERE status='unread'")
            row = cur.fetchone()
        return int(row["n"] or 0) if row else 0
    except Exception:
        return 0


def _active_feedback_run(user_id: int) -> int | None:
    with db_cursor() as cur:
        cur.execute(
            "SELECT id FROM supervisor_runs WHERE user_id=? AND task_type='feedback_triage' "
            "AND status IN ('queued','running','paused','awaiting_approval','awaiting_user') "
            "ORDER BY id DESC LIMIT 1",
            (int(user_id),),
        )
        row = cur.fetchone()
    return int(row["id"]) if row else None


async def run_feedback_triage(task: dict) -> dict:
    cfg = task.get("target_config") or {}
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except Exception:
            cfg = {}
    user_id = int(task.get("user_id") or 0)
    limit = max(1, min(int(cfg.get("limit") or 10), 20))
    max_steps = max(4, min(int(cfg.get("max_steps") or 10), 16))
    budget_tokens = max(100000, min(int(cfg.get("budget_tokens") or 500000), 800000))
    # Keep this consumer narrowly scoped: it triages feedback, not the codebase.
    allowed = ["feedback_inbox"]

    pending = feedback_inbox_service.pending(limit=limit)
    unread_before = _count_unread()
    agent_open = _count_open_agent_feedback()
    if not pending and agent_open == 0:
        return {"ok": True, "target": "feedback_triage", "skipped": True,
                "reason": "no_feedback", "unread_before": 0, "unread_after": 0}

    active = _active_feedback_run(user_id)
    if active:
        return {"ok": True, "target": "feedback_triage", "skipped": True,
                "reason": "already_running", "active_run_id": active,
                "unread_before": unread_before, "unread_after": unread_before}

    try:
        from .message.conversations import create_conversation
        cid = create_conversation(user_id, cfg.get("agent_id") or "__main_agi__", "反馈自动巡检")
    except Exception as exc:
        return {"ok": False, "target": "feedback_triage", "error": "conversation_create_failed: " + str(exc)}

    prompt = (
        "你在执行 SASES 反馈自动消费巡检（定时任务）。只允许 feedback_inbox 工具；"
        "禁止读取文件、禁止调用其他工具、禁止修改生产积分账本/Hive 拓扑/凭据/公开仓、禁止发布。\n"
        "步骤：\n"
        "1) 只调用一次 feedback_inbox action=list limit=" + str(limit) + " 读取未读反馈；"
        "不要重复调用 action=list，也不要为了取更多条目再次 list；"
        "如果第一次 list 失败，不要重试 list，直接在报告中说明；"
        "如果 list 输出被截断，只处理已经完整看见的条目，其余留待下一小时，不要再次 list；\n"
        "2) 对本次 list 返回的全部条目一次性逐条判断，仅依据 source/title/body/conversation_id；"
        "对确实能确认已由当前执行链修复或明确为重复旧问题的条目，逐条调用 feedback_inbox action=resolve；"
        "无法确认的不要 resolve；不得批量清空、不得为了清零而 resolve；\n"
        "注意：feedback_inbox action=resolve 用于步骤1返回的 feedback 条目；"
        "action=resolve_agent 只用于步骤4的 agent_feedback，不要把 feedback id 传给 resolve_agent；\n"
        "3) 对本次 list 返回但仍未 resolve 的全部条目，一次性调用 feedback_inbox action=deliver，"
        "ids 填入全部已检查的条目（单次最多 50 个）；不要分批、不要重复 list；"
        "delivered 不等于 resolved，只表示主 AGI 已查看；\n"
        "4) 只调用一次 feedback_inbox action=list_agent limit=10 查看 open 的 agent_feedback；"
        "当前已修复且验证：子代理 max_steps 默认 4/上限 6 已改为角色默认 8-12/最大 24，"
        "预算传给 agent_loop 且 timeout 生效；run_python 只读允许 tests/mobile；主 AGI test_run 已验证 26 passed。"
        "仅当 evidence 明确是“子代理达到步数上限/预算不足”这类已修复原因时才逐条 resolve_agent；"
        "path_error、权限、移动写入、审批、账本/Hive 类一律保留；无法确认的保留；\n"
        "5) 简短报告：已读/已 deliver/已 resolve 的 ID、不能确认需要人工的 ID/摘要、下一步。\n"
        "如果两者都没有内容，立即报告 no-op。最多处理 " + str(limit) + " 条未读反馈。"
    )
    try:
        from . import run_service
        result = await run_service.run_once(
            user_id, int(cid), prompt, source="feedback_triage",
            supervisor_id="__main_agi__", max_steps=max_steps,
            allowed_tool_ids=allowed, budget_tokens=budget_tokens, finish=True, mode="fast",
        )
        unread_after = _count_unread()
        agent_after = _count_open_agent_feedback()
        status = str(result.get("status") or "")
        progressed = (unread_after < unread_before) or (agent_after < agent_open)
        return {
            "ok": status == "completed" or (status in ("partial", "max_steps") and progressed),
            "target": "feedback_triage",
            "conversation_id": int(cid),
            "run_id": result.get("run_id"),
            "status": status,
            "unread_before": unread_before,
            "unread_after": unread_after,
            "agent_open_before": agent_open,
            "agent_open_after": agent_after,
            "loop": result.get("loop") or {},
        }
    except Exception as exc:
        return {"ok": False, "target": "feedback_triage",
                "error": type(exc).__name__ + ": " + str(exc)[:400],
                "conversation_id": int(cid) if locals().get("cid") else None}
