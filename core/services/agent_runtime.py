"""Root/child agent runtime on top of supervisor_runs + agent_loop."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime

from ..db import db_cursor
from . import run_service, supervisor_service

MAX_DEPTH = 3
MAX_CHILDREN = 8


def _get(run_id):
    with db_cursor() as cur:
        cur.execute("SELECT * FROM supervisor_runs WHERE id=?", (int(run_id),))
        row = cur.fetchone()
        return dict(row) if row else None


def _update(run_id, **fields):
    if not fields:
        return
    keys = ", ".join(k + "=?" for k in fields)
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE supervisor_runs SET " + keys + " WHERE id=?", (*fields.values(), int(run_id)))


def _write_result(run_id, status, content):
    _update(run_id, result=json.dumps({"status": status, "summary": str(content or "")[:200000]}, ensure_ascii=False))



def _extract_artifacts(text: str) -> list[str]:
    found = re.findall(r"(?:[A-Za-z]:\\[^\s\"'<>|]+|[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)", str(text or ""))
    out = []
    for item in found:
        if item not in out:
            out.append(item)
    return out[:10]


def _child_token_usage(run_id) -> int:
    try:
        with db_cursor() as cur:
            row = cur.execute("SELECT conversation_id FROM supervisor_runs WHERE id=?", (int(run_id),)).fetchone()
            if not row or not row["conversation_id"]:
                return 0
            total = cur.execute("SELECT COALESCE(SUM(total_tokens),0) FROM llm_usage WHERE conversation_id=?",
                                (int(row["conversation_id"]),)).fetchone()[0]
            return int(total or 0)
    except Exception:
        return 0


def _extract_next_actions(text: str) -> list[str]:
    out = []
    for line in str(text or "").splitlines():
        s = line.strip().lstrip("-*0123456789. ").strip()
        if s.startswith(("下一步", "next:", "next action", "接下来")):
            out.append(s[:300])
    return out[:5]


def _parse_structured_result(text: str) -> dict:
    """Parse an optional structured child result without requiring JSON."""
    raw = str(text or "").strip()
    candidates = [raw]
    candidates += re.findall(r"```(?:json)?\s*(.*?)```", raw, re.S)
    for candidate in candidates:
        candidate = candidate.strip()
        if not candidate.startswith("{"):
            continue
        try:
            data = json.loads(candidate)
        except Exception:
            continue
        if isinstance(data, dict):
            return data
    return {}


def _as_list(value):
    if isinstance(value, list):
        return [str(x) for x in value if str(x).strip()]
    if value in (None, ""):
        return []
    return [str(value)]


def _report_child(parent_run_id, run_id, result, failure=""):
    try:
        from . import subagent_report_service
        loop = result.get("loop") or {}
        content = str(loop.get("content") or result.get("error") or "")
        parsed = _parse_structured_result(content)
        evidence = _as_list(parsed.get("evidence")) or ([content[:2000]] if content else [])
        artifacts = _as_list(parsed.get("artifacts")) or _extract_artifacts(content)
        next_actions = _as_list(parsed.get("next_actions")) or _extract_next_actions(content)
        summary = str(parsed.get("summary") or "").strip()
        if not summary:
            summary = "child run did not complete" if failure else content[:1500]
        status = str(parsed.get("status") or result.get("status") or "completed")
        if failure:
            status = "failed"
        subagent_report_service.report(
            parent_run_id=parent_run_id, subagent_run_id=run_id, agent_id="child-" + str(run_id),
            status=status,
            summary=summary[:1500],
            error=(failure or str(parsed.get("error_code") or ""))[:2000],
            artifacts=artifacts[:10], evidence=evidence[:10],
            next_actions=next_actions[:5], token_usage=_child_token_usage(run_id),
        )
    except Exception as exc:
        print("[agent-runtime] report failed: " + str(exc))


def _child_failure(result: dict) -> str:
    """Return failure evidence even when a child labels its run as ok."""
    loop = result.get("loop") or {}
    status = str(result.get("status") or loop.get("status") or "")
    text = str(result.get("error") or loop.get("content") or result.get("summary") or "")
    if not text:
        try:
            import json as _json
            text = _json.dumps(result, ensure_ascii=False)[:4000]
        except Exception:
            pass
    if status in ("failed", "error", "blocked", "timeout", "cancelled"):
        return text[:2000] or "child failed"
    parsed = _parse_structured_result(text)
    if str(parsed.get("status") or "").lower() in ("failed", "error", "blocked", "timeout", "cancelled"):
        return text[:2000] or "child failed"
    low = text.lower()
    if "error_code" in low or "success: false" in low or '"success": false' in low or "文件不存在" in text:
        return text[:2000]
    return ""

def _children(parent_run_id):
    with db_cursor() as cur:
        cur.execute("SELECT id FROM supervisor_runs WHERE parent_run_id=? AND role='child'", (int(parent_run_id),))
        return [r["id"] for r in cur.fetchall()]


async def start_root(user_id, conversation_id, goal, supervisor_id="sases_assistant", **kwargs):
    run_id = run_service.create_run(
        int(user_id), int(conversation_id), str(kwargs.get("source") or "chat"), str(goal),
        supervisor_id=supervisor_id,
        max_rounds=int(kwargs.get("max_rounds") or 10),
        budget_tokens=int(kwargs.get("budget_tokens") or 0),
        timeout_seconds=int(kwargs.get("timeout_seconds") or 0),
        file_scope=kwargs.get("file_scope"),
    )
    _update(run_id, root_run_id=run_id, role="root", depth=0)
    try:
        result = await run_service.run_once(int(user_id), int(conversation_id), str(goal), supervisor_id=supervisor_id,
                                            run_id=run_id, **kwargs)
        _write_result(run_id, result.get("status"), (result.get("loop") or {}).get("content") or result.get("error"))
        return {"run_id": run_id, "status": result.get("status"), "loop": result.get("loop")}
    except Exception as exc:
        _write_result(run_id, "failed", str(exc))
        raise


async def start_child(parent_run_id, goal, tools=None, context_refs=None, budget_tokens=0, timeout_seconds=0, **kwargs):
    parent = _get(parent_run_id)
    if not parent:
        raise ValueError("parent run not found")
    depth = int(parent.get("depth") or 0) + 1
    if depth > MAX_DEPTH:
        raise ValueError("max agent depth exceeded")
    if len(_children(parent_run_id)) >= MAX_CHILDREN:
        raise ValueError("max children exceeded")
    root_id = int(parent.get("root_run_id") or parent_run_id)
    with db_cursor(commit=True) as _cc:
        _cc.execute("INSERT INTO conversations(user_id,title,hidden,is_subagent) VALUES (?,?,1,1)",
                    (int(parent["user_id"]), "子任务"))
        child_conversation_id = _cc.lastrowid
    run_id = supervisor_service.create_run(int(parent["user_id"]), int(child_conversation_id),
                                           str(parent.get("supervisor_id") or "sases_assistant"), str(goal),
                                           task_type="child", max_rounds=10)
    _update(run_id, parent_run_id=int(parent_run_id), root_run_id=root_id, role="child", depth=depth)
    try:
        # Child context is intentionally task-scoped; callers pass only the needed refs.
        # Model-generated child task objects may include UI/role fields that are
        # not run_once parameters; filter them instead of failing the whole
        # main/sub-agent batch.
        try:
            import inspect
            _valid = set(inspect.signature(run_service.run_once).parameters)
            kwargs = {k: v for k, v in (kwargs or {}).items() if k in _valid}
        except Exception:
            pass
        # A child must not silently fall back to an unconfigured default model.
        # Inherit the parent's configured agent/model unless the child task
        # explicitly selected one.
        if not kwargs.get("agent_id"):
            kwargs["agent_id"] = str(parent.get("supervisor_id") or "") or None
        # A model-generated child budget can be below the static prompt cost.
        # Do not fail before the child has produced its first message; enforce a
        # minimum viable budget while preserving explicit larger budgets.
        _min_child_budget = int(os.environ.get("SASES_CHILD_MIN_BUDGET", "200000") or 8000)
        _child_budget = int(budget_tokens or 0)
        if _child_budget and _child_budget < _min_child_budget:
            _child_budget = _min_child_budget
        if _child_budget:
            with db_cursor(commit=True) as _child_budget_cur:
                _child_budget_cur.execute("UPDATE supervisor_runs SET budget_tokens=? WHERE id=?",
                                          (_child_budget, int(run_id)))
        kwargs.pop("multi_agent", None)
        result = await run_service.run_once(int(parent["user_id"]), int(child_conversation_id), str(goal),
                                            supervisor_id=str(parent.get("supervisor_id") or "sases_assistant"),
                                            run_id=run_id, budget_tokens=_child_budget,
                                            allowed_tool_ids=tools, multi_agent=False,
                                            timeout_seconds=int(timeout_seconds or 0), **kwargs)
        _write_result(run_id, result.get("status"), (result.get("loop") or {}).get("content") or result.get("error"))
        _failure = _child_failure(result)
        _report_child(parent_run_id, run_id, result, _failure)
        return {"run_id": run_id, "parent_run_id": parent_run_id, "root_run_id": root_id,
                "depth": depth, "status": result.get("status"), "loop": result.get("loop")}
    except Exception as exc:
        _write_result(run_id, "failed", str(exc))
        raise


def get(run_id):
    return _get(run_id)


def result(run_id):
    row = _get(run_id)
    if not row:
        return None
    try:
        return json.loads(row.get("result") or "null")
    except Exception:
        return {"raw": row.get("result")}


def cancel(run_id, user_id=None):
    for child in _children(run_id):
        cancel(child, user_id)
    if user_id is None:
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE supervisor_runs SET cancel_requested=1 WHERE id=?", (int(run_id),))
        return True
    return supervisor_service.cancel_run(int(run_id), int(user_id))


async def retry_child(run_id, user_id=None):
    """Clone a failed/cancelled child run and execute it again."""
    row = _get(run_id)
    if not row:
        raise ValueError("run not found")
    if user_id is not None and int(row.get("user_id") or 0) != int(user_id):
        raise ValueError("run not found")
    if str(row.get("role") or "") != "child":
        raise ValueError("only child runs can be retried")
    try:
        from .incident_service import allow_retry
        if not allow_retry(run_id, max_retries=1):
            raise ValueError("retry budget exhausted for this child run")
        result = await run_service.run_once(
            int(row["user_id"]), int(row["conversation_id"]), str(row["goal"] or ""),
            supervisor_id=str(row.get("supervisor_id") or "sases_assistant"),
            run_id=int(run_id), resume=True,
        )
        _write_result(run_id, result.get("status"),
                      (result.get("loop") or {}).get("content") or result.get("error"))
        _failure = _child_failure(result)
        if _failure:
            try:
                from . import subagent_report_service
                subagent_report_service.report(
                    parent_run_id=str(row.get("parent_run_id") or ""),
                    subagent_run_id=run_id, agent_id="child-" + str(run_id), status="failed",
                    error=_failure,
                    summary="child retry did not complete",
                )
            except Exception as _exc:
                print("[agent-runtime] retry report failed: " + str(_exc))
        return {"run_id": run_id, "status": result.get("status"), "loop": result.get("loop")}
    except Exception as exc:
        _write_result(run_id, "failed", str(exc))
        raise


async def start_children(parent_run_id, tasks, max_parallel=3):
    """Run up to max_parallel child tasks with a bounded fan-out."""
    import asyncio
    sem = asyncio.Semaphore(max(1, min(int(max_parallel or 3), 3)))
    async def one(task):
        async with sem:
            return await start_child(parent_run_id, **task)
    return await asyncio.gather(*[one(t) for t in (tasks or [])[:3]], return_exceptions=True)
