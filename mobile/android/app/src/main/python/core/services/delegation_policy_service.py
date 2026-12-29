"""Session-scoped collaboration directives for the main AGI.

The user can tell the orchestrator how to work with sub-AGIs (for example,
"handle problems with your sub-AGI yourself").  The directive is stored in the
existing session memory store and injected into later main-AGI turns.  It never
changes feedback persistence, approvals or permissions.
"""
from __future__ import annotations

import json
import re

from . import memory_service

KEY = "delegation_policy"
VALID = {"auto", "prefer_self", "allow_parallel"}
DEFAULT = "auto"

# Deliberately conservative: only explicit collaboration corrections become a
# session directive. A one-off task request can still be handled by steering.
_PATTERNS = (
    re.compile(r"(?:以后|今后|后续|后面).{0,30}(?:子\s*AGI|子代理|subagent).{0,30}(?:自己|自行|由主\s*AGI).{0,20}(?:处理|解决|负责)", re.I),
    re.compile(r"(?:和|与).{0,16}(?:子\s*AGI|子代理|subagent).{0,40}(?:自己|自行).{0,20}(?:处理|解决|负责)", re.I),
    re.compile(r"(?:不要|别).{0,12}(?:派|用|让).{0,12}(?:子\s*AGI|子代理|subagent).{0,30}(?:自己|自行|主\s*AGI)", re.I),
    re.compile(r"(?:prefer|handle|solve).{0,20}(?:yourself|main\s*agi).{0,30}(?:subagent|child).{0,20}(?:fail|problem|handle|solve)", re.I),
)


def _parse(row) -> dict:
    try:
        value = json.loads(str(row.get("value") or "{}"))
        if isinstance(value, dict):
            return value
    except Exception:
        pass
    return {"policy": str(row.get("value") or DEFAULT)}


def _rows(user_id: int, conversation_id: int) -> list:
    if not user_id or not conversation_id:
        return []
    try:
        rows = memory_service.list_memory(int(user_id), "session", int(conversation_id))
    except Exception:
        return []
    return [r for r in rows if str(r.get("key") or "") == KEY]


def get_policy(user_id: int, conversation_id: int) -> str:
    rows = _rows(user_id, conversation_id)
    if not rows:
        return DEFAULT
    policy = str(_parse(rows[0]).get("policy") or DEFAULT)
    return policy if policy in VALID else DEFAULT


def get_state(user_id: int, conversation_id: int) -> dict:
    rows = _rows(user_id, conversation_id)
    if not rows:
        return {"policy": DEFAULT, "active": False}
    data = _parse(rows[0])
    if data.get("policy") not in VALID:
        data["policy"] = DEFAULT
    data["active"] = bool(data.get("active", data.get("policy") != DEFAULT))
    return data


def set_policy(user_id: int, conversation_id: int, policy: str, **extra) -> dict:
    policy = str(policy or "").strip()
    if policy not in VALID:
        raise ValueError("invalid delegation policy")
    value = {"policy": policy, "feedback_policy": "preserve", "active": policy != DEFAULT}
    value.update({k: v for k, v in (extra or {}).items() if k in
                  ("owned_scope", "failure_handling", "source_text")})
    return memory_service.set_memory(
        int(user_id), KEY, json.dumps(value, ensure_ascii=False),
        "session", session_id=int(conversation_id),
    )


def clear_policy(user_id: int, conversation_id: int) -> int:
    removed = 0
    for row in _rows(user_id, conversation_id):
        try:
            if memory_service.delete_memory(int(user_id), int(row["id"])):
                removed += 1
        except Exception:
            pass
    return removed


def is_delegation_correction(text: str) -> bool:
    value = str(text or "")
    return any(p.search(value) for p in _PATTERNS)


def capture_from_text(user_id: int, conversation_id: int, text: str) -> bool:
    """Persist explicit user corrections about sub-AGI collaboration."""
    if not user_id or not conversation_id:
        return False
    value = str(text or "")
    if not is_delegation_correction(value):
        return False
    set_policy(
        int(user_id), int(conversation_id), "prefer_self",
        owned_scope="与子 AGI 交互时出现的问题",
        failure_handling="self_triage_then_retry",
        source_text=value[:500],
    )
    return True


def prompt_for(user_id: int, conversation_id: int) -> str:
    state = get_state(user_id, conversation_id)
    policy = state.get("policy") or DEFAULT
    if policy == "prefer_self":
        return (
            "\n\n【本轮会话协作指令】\n"
            "- 用户要求：与子 AGI 交互中出现的问题，由主 AGI 先自行诊断、换路径、重试和验证。\n"
            "- 子 AGI 是可选工具，不是强制流程；只有任务可独立并行或需要隔离验证时才派发。\n"
            "- 子 AGI 失败仍必须进入系统反馈（subagent_reports/incidents/feedback_inbox/agent_feedback），"
            "不得删除、屏蔽或伪造成成功。\n"
            "- 若自己暂时做不到，先判断 E_CONTEXT/E_TOOL/E_TIMEOUT/E_MODEL 并自行补上下文、换工具或重试；"
            "只有子 AGI 具备明确额外能力时才升级委派。E_PERMISSION/审批/安全边界不得绕过子 AGI。\n"
            "- 不得把原始子 AGI 错误直接抛给用户；需要权限、审批、安全或预算决策时再结构化升级。"
        )
    if policy == "allow_parallel":
        return (
            "\n\n【本轮会话协作指令】\n"
            "- 用户允许在独立并行任务中使用子 AGI；主 AGI 对最终结果负责并核验子结果。\n"
            "- 如果自己暂时做不到，先按 E_CONTEXT/E_TOOL/E_TIMEOUT/E_MODEL 自行修复；"
            "需要子 AGI 的额外工具能力时才委派，权限和审批不能绕过。\n"
            "- 子 AGI 失败仍必须记录系统反馈，不能静默忽略。"
        )
    return (
        "\n\n【本轮会话协作指令】\n"
        "- 子 AGI 是可选工具，不是强制流程；主 AGI 可以直接使用工具自行执行，也可按需委派。\n"
        "- 如果自己暂时做不到，先判断原因并自行补上下文、换工具、重试；"
        "只有在子 AGI 具备明确额外能力时才升级委派。\n"
        "- 主 AGI 对最终结果负责；子 AGI 失败仍必须记录系统反馈；"
        "E_PERMISSION/审批/安全边界不能绕过。"
    )
