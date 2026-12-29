# core/services/run_service.py
# -*- coding: utf-8 -*-
"""统一运行入口：一个 run → 一个 agent_loop。"""
import os

from ..db import db_cursor


def create_run(user_id, conversation_id, source, goal, supervisor_id="sases_assistant", max_rounds=10, budget_tokens=0, timeout_seconds=0, file_scope=None):
    from . import supervisor_service
    run_id = supervisor_service.create_run(
        int(user_id), int(conversation_id), supervisor_id or "sases_assistant",
        str(goal), task_type=str(source or "chat"), max_rounds=int(max_rounds))
    # P0-1: resolve the interactive default once, then persist it on this run.
    # agent_loop reads supervisor_runs.budget_tokens; it must not rely on an
    # implicit API fallback.
    _budget = int(budget_tokens or 0)
    if _budget <= 0:
        try:
            _budget = int(os.environ.get("SASES_INTERACTIVE_TOKEN_BUDGET", "800000") or 800000)
        except (TypeError, ValueError):
            _budget = 800000
    if _budget > 0 or timeout_seconds:
        try:
            with db_cursor(commit=True) as cur:
                if _budget > 0:
                    cur.execute("UPDATE supervisor_runs SET budget_tokens=? WHERE id=?",
                                (int(_budget), int(run_id)))
                if timeout_seconds:
                    cur.execute("UPDATE supervisor_runs SET deadline_at=datetime('now', ?) WHERE id=?",
                                ("+" + str(int(timeout_seconds)) + " seconds", int(run_id)))
                if file_scope:
                    import json as _json
                    cur.execute("UPDATE supervisor_runs SET file_scope=? WHERE id=?",
                                (_json.dumps(list(file_scope), ensure_ascii=False), int(run_id)))
        except Exception:
            pass
    return run_id


def recover_stale_runs():
    """断网/重启恢复：running 但 heartbeat 过期的 run 标记 interrupted。"""
    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE supervisor_runs SET status='interrupted', finished_at=datetime('now') "
                "WHERE status='running'")
            n = cur.rowcount
        if n:
            print("[run] recovered stale runs: " + str(n))
        return n
    except Exception as e:
        print("[run] recover stale failed: " + str(e))
        return 0


async def run_once(user_id, conversation_id, goal, source="chat",
                   supervisor_id="sases_assistant", max_steps=24, skill_ids=None,
                   run_id=None, finish=True, allowed_tool_ids=None,
                   resume=False, on_event=None, permissions=None, agent_id=None,
                   subagent_agent_id=None, multi_agent=False, budget_tokens=0, timeout_seconds=0,
                   on_token=None, mcp_ids=None, mode="strict", on_thinking=None):
    from .agent_loop import run
    from . import execution_gateway
    rid = run_id or create_run(user_id, conversation_id, source, goal, supervisor_id,
                               budget_tokens=budget_tokens, timeout_seconds=timeout_seconds)
    try:
        r = await run(int(user_id), int(conversation_id), str(goal),
                      allowed_tool_ids=allowed_tool_ids,
                      max_steps=int(max_steps), run_id=int(rid), mode=mode,
                      supervisor_id=supervisor_id, skill_ids=skill_ids,
                      resume=resume, on_event=on_event, permissions=permissions, agent_id=agent_id,
                      subagent_agent_id=subagent_agent_id, multi_agent=multi_agent,
                      budget_tokens=budget_tokens, on_token=on_token, mcp_ids=mcp_ids,
                      on_thinking=on_thinking)
        # Output gate: never let a main run claim a final "cannot" after a
        # single attempt.  A failed/blocked status needs at least two attempts,
        # two distinct paths, evidence, and an incident.
        try:
            from . import incident_service
            _text = str(r.get("content") or "")
            # A feedback triage report necessarily quotes failed-run titles and
            # labels; it is a status digest, not the main AGI claiming failure.
            _gate_exempt = str(source or "") == "feedback_triage"
            # Bare "失败" also appears in process descriptions such as
            # "失败反馈/失败后换路径". Only treat it as a final failure claim
            # when it is an explicit failure conclusion.
            _failure_words = ("无法完成", "无法读取", "不能完成", "做不了",
                              "任务失败", "失败：", "blocked", "failed")
            if not _gate_exempt and any(w in _text for w in _failure_words) and not incident_service.can_report_blocked(rid):
                # Do not hide the actual failure from the main AGI.  Record it
                # as evidence so the next turn can inject it into context and
                # choose an optimization/retry path instead of looping blindly.
                try:
                    import re as _re
                    from .task_result import classify as _classify, retryable as _retryable
                    _clean = _re.sub(r"(?i)(api[_ -]?key|authorization|bearer)[^,;\s]*", r"\1=***", _text)[:800]
                    _code = _classify("failed", _clean)
                    incident_service.record_attempt(
                        task_id=str(rid), path="main_output_gate", tool="",
                        status="failed", error_code=_code, evidence=_clean,
                        next_action="main_agi_optimize_or_retry")
                    incident_service.record(
                        parent_run_id=str(rid), child_run_id="",
                        agent_id=str(supervisor_id or "main"), status="failed",
                        error_code=_code, retryable=_retryable(_code), attempts=1,
                        evidence=_clean,
                        suggested_action="main_agi_optimize_or_retry")
                    print("[gate] recorded incident run=" + str(rid) + " code=" + str(_code))
                except Exception as _inc_gate:
                    print("[gate] incident record failed: " + str(_inc_gate))
                r = dict(r)
                r["status"] = "partial"
                r["content"] = ("任务尚未达到最终失败条件；已记录本次尝试。"
                                "继续重试或切换路径后再向用户反馈。")
        except Exception as _gate_exc:
            print("[gate] output check failed: " + str(_gate_exc))
        status = str(r.get("status") or "")
        mapped = "completed" if status == "ok" else (
            "failed" if status in ("max_steps", "verification_failed", "plan_incomplete",
                                   "plan_required", "error", "budget_exceeded") else status)
        if mapped == "failed":
            try:
                from . import incident_service
                _existing = incident_service.list_for_parent(rid, limit=1)
                if not _existing:
                    import re as _re2
                    from .task_result import classify as _classify2, retryable as _retryable2
                    _ev = _re2.sub(r"(?i)(api[_ -]?key|authorization|bearer)[^,;\s]*", r"\1=***",
                                   str(r.get("content") or status))[:800]
                    _code2 = _classify2("failed", _ev)
                    incident_service.record_attempt(
                        task_id=str(rid), path="run_service", tool="",
                        status="failed", error_code=_code2, evidence=_ev,
                        next_action="main_agi_optimize_or_retry")
                    incident_service.record(
                        parent_run_id=str(rid), child_run_id="",
                        agent_id=str(supervisor_id or "main"), status="failed",
                        error_code=_code2, retryable=_retryable2(_code2), attempts=1,
                        evidence=_ev, suggested_action="main_agi_optimize_or_retry")
                    print("[run] recorded failed-run incident run=" + str(rid))
            except Exception as _inc_fail:
                print("[run] failed-run incident record failed: " + str(_inc_fail))
        if mapped in ("completed", "failed", "partial", "awaiting_user") and finish:
            try:
                execution_gateway._finish(int(rid), int(conversation_id), supervisor_id,
                                          mapped, r.get("content") or "", source)
            except Exception as e:
                print("[run] finish 失败: " + str(e))
        return {"run_id": rid, "status": mapped, "loop": r}
    except Exception as e:
        try:
            supervisor_service.finish_run(int(rid), "failed")
        except Exception:
            pass
        return {"run_id": rid, "status": "failed", "error": str(e)}
