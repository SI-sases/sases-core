"""Map canonical agent_messages rows to UI chat_events.

Pure mapping only: no DB writes, no UI side effects.
"""
from __future__ import annotations

import json


def _tool_calls(value):
    if not value:
        return []
    if isinstance(value, list):
        return value
    try:
        data = json.loads(value)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def process_parts(steps, children, approvals, root=None):
    """Stable, additive parts view over the existing turn projection.

    Legacy endpoints still return steps/children/approvals; clients can migrate
    to `parts` without changing the backend data source.
    """
    parts = []
    for step in steps or []:
        parts.append({
            "kind": "step",
            "seq": step.get("seq"),
            "tool": step.get("tool"),
            "status": step.get("status"),
            "content": step.get("content"),
            "created_at": step.get("created_at"),
        })
    for child in children or []:
        parts.append({
            "kind": "child",
            "run_id": child.get("id"),
            "parent_run_id": child.get("parent_run_id"),
            "status": child.get("status"),
            "goal": child.get("goal"),
            "result": child.get("result"),
            "created_at": child.get("created_at"),
            "finished_at": child.get("finished_at"),
        })
    for approval in approvals or []:
        parts.append({
            "kind": "approval",
            "run_id": approval.get("run_id"),
            "step_id": approval.get("step_id"),
            "tool_id": approval.get("tool_id"),
            "target": approval.get("target"),
            "created_at": approval.get("created_at"),
        })
    if root:
        parts.append({
            "kind": "turn",
            "id": root.get("id"),
            "status": root.get("status"),
            "active": bool(root.get("active")),
            "goal": root.get("goal"),
            "created_at": root.get("created_at"),
            "finished_at": root.get("finished_at"),
        })
    return parts


def project(row, turn_id=None):
    """Return a list of (event_type, payload) for one agent_messages row."""
    role = str(row.get("role") or "")
    content = str(row.get("content") or "")
    base = {"turn_id": turn_id, "agent_message_id": row.get("id")}
    if role == "user":
        return [("user", {**base, "content": content})]
    if role == "tool":
        return [("tool_result", {**base, "content": content,
                                 "tool_call_id": row.get("tool_call_id")})]
    calls = _tool_calls(row.get("tool_calls"))
    if role == "assistant" and calls:
        out = []
        for call in calls:
            fn = call.get("function") or {}
            out.append(("tool_call", {**base, "tool_call_id": call.get("id"),
                                      "name": fn.get("name"),
                                      "arguments": fn.get("arguments")}))
        return out
    if role == "assistant" and content:
        return [("final", {**base, "content": content})]
    return []
