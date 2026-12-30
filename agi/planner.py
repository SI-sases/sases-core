"""Optional LLM planner for the main AGI.

If no model is configured, a deterministic fallback returns a safe read-only
plan.  The planner never executes tools; it only returns validated steps.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from .package import TaskPackage


FALLBACK = {
    "status": [{"tool": "node", "args": {"action": "health"}},
               {"tool": "node", "args": {"action": "version"}}],
    "support": [{"tool": "support.draft", "args": {}}],
    "policy": [{"tool": "platform.policy", "args": {}}],
    "readme": [{"tool": "fs.read", "args": {"path": "README.md"}}],
}


def _registry_tools(registry) -> list[dict]:
    return [{"id": t.id, "description": t.description, "risk": t.risk} for t in registry.for_profile("main")]


def _fallback(goal: str) -> dict:
    low = (goal or "").lower()
    key = "readme" if any(w in low for w in ("readme", "文件", "调查")) else (
        "status" if any(w in low for w in ("状态", "status", "检查", "health")) else (
        "support" if any(w in low for w in ("客服", "support", "工单")) else (
            "policy" if any(w in low for w in ("平台", "policy", "小红书")) else "status")))
    return {"ok": True, "mode": "fallback", "steps": FALLBACK[key]}


def plan(goal: str, registry, base_url: str = "http://127.0.0.1:8001",
         max_steps: int = 5) -> dict:
    goal = (goal or "").strip()
    if not goal:
        return {"ok": False, "error": "goal is required", "steps": []}
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key or api_key.startswith("sk-dummy"):
        result = _fallback(goal)
        result["steps"] = _normalize(result["steps"], goal, base_url, registry, max_steps)
        result["steps"] = _normalize_browser_args(result["steps"])
        result["steps"] = _prefer_browser_tools(result["steps"], goal)
        result["steps"] = _ensure_browser_open(result["steps"], goal, registry, max_steps)
        result["steps"] = _ensure_browser_click(result["steps"], goal, registry, max_steps)
        return result

    try:
        from openai import OpenAI
        base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        model_name = os.environ.get("MODEL_NAME", "deepseek-chat")
        client = OpenAI(api_key=api_key, base_url=base_url)
        prompt = (
            "You are the SASES main AGI planner. Return JSON only: "
            '{"steps":[{"tool":"tool.id","args":{}}]}. '
            "Use only the provided tools. Do not invent tools. Max steps: %d.\n"
            "Browser rules: browser.open navigates to a URL; browser.snapshot only reads the current page; "
            "if the goal asks to click/fill/upload, include the matching browser action after reading the page; "
            "never stop at snapshot when the goal explicitly asks for a click or form action; "
            "for browser/URL goals never use mobile.* tools.\n"
            "Remote access rule: if the goal says SSH is unreachable while an authenticated "
            "browser/cloud-console session is available, use browser.* tools to diagnose and "
            "operate the console; do not plan shell ssh in that case.\n"
            "Goal: %s\nTools: %s" % (max_steps, goal, json.dumps(_registry_tools(registry), ensure_ascii=False))
        )
        resp = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "system", "content": "Return JSON only."},
                      {"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=500,
            timeout=20,
        )
        text = (resp.choices[0].message.content or "").strip()
        if text.startswith("```"):
            text = text.strip("`").replace("json\n", "", 1).strip()
        data = json.loads(text)
        steps = data.get("steps") if isinstance(data, dict) else []
        if not steps:
            result = _fallback(goal)
            result["error"] = "planner returned no steps; fallback used"
            result["steps"] = _normalize(result["steps"], goal, base_url, registry, max_steps)
            return result
        steps = _normalize(steps, goal, base_url, registry, max_steps)
        steps = _normalize_browser_args(steps)
        steps = _prefer_browser_tools(steps, goal)
        steps = _ensure_browser_open(steps, goal, registry, max_steps)
        steps = _ensure_browser_click(steps, goal, registry, max_steps)
        return {"ok": True, "mode": "llm", "steps": steps}
    except Exception as exc:  # noqa: BLE001 - fallback is intentional
        result = _fallback(goal)
        result["steps"] = _normalize(result["steps"], goal, base_url, registry, max_steps)
        result["steps"] = _normalize_browser_args(result["steps"])
        result["steps"] = _prefer_browser_tools(result["steps"], goal)
        result["steps"] = _ensure_browser_open(result["steps"], goal, registry, max_steps)
        result["steps"] = _ensure_browser_click(result["steps"], goal, registry, max_steps)
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result


def _normalize_browser_args(steps: list[dict]) -> list[dict]:
    """Accept a flat target from the planner and wrap it for the browser tools."""
    for step in steps:
        tool = str(step.get("tool") or "")
        args = step.get("args") if isinstance(step.get("args"), dict) else {}
        if tool == "browser.click_target" and not isinstance(args.get("target"), dict):
            target = {key: args[key] for key in
                      ("selector", "role", "name", "text", "label", "placeholder") if args.get(key)}
            if target:
                args = {k: v for k, v in args.items() if k not in target}
                args["target"] = target
                step["args"] = args
        if tool == "browser.act" and args.get("action") == "click" and not isinstance(args.get("target"), dict):
            target = {key: args[key] for key in
                      ("selector", "role", "name", "text", "label", "placeholder") if args.get(key)}
            if target:
                args = {k: v for k, v in args.items() if k not in target}
                args["target"] = target
                step["args"] = args
    return steps


def _prefer_browser_tools(steps: list[dict], goal: str) -> list[dict]:
    """A browser/web goal must not be planned as a phone tap."""
    if not re.search(r"浏览器|browser|https?://|\bECS\b|网页", goal or "", re.IGNORECASE):
        return steps
    return [step for step in steps if not str(step.get("tool") or "").startswith("mobile.")]


def _ensure_browser_open(steps: list[dict], goal: str, registry, max_steps: int) -> list[dict]:
    """A browser goal with an explicit URL must navigate before reading the page."""
    if any(str(step.get("tool") or "") == "browser.open" for step in steps):
        return steps
    allowed = {t.id for t in registry.for_profile("main")}
    if "browser.open" not in allowed:
        return steps
    urls = re.findall(r"https?://[^\s)>\]]+", goal or "")
    if not urls:
        return steps
    url = urls[0].rstrip("，。,.；;")
    out = [{"tool": "browser.open", "args": {"url": url}}] + list(steps)
    return out[:max(1, max_steps)]


def _ensure_browser_click(steps: list[dict], goal: str, registry, max_steps: int) -> list[dict]:
    """An explicit click label must produce a real browser action, not only a snapshot."""
    if any(str(step.get("tool") or "") in {
        "browser.act", "browser.click_target", "browser.click_element",
        "browser.click_at", "browser.click", "browser.visual_click",
    } for step in steps):
        return steps
    allowed = {t.id for t in registry.for_profile("main")}
    if "browser.click_target" not in allowed:
        return steps
    if re.search(r"不(?:要|需|用|得)?点击|禁止点击|只读|仅读取|不输入|不要输入|do not click|read[- ]only",
                 goal or "", re.IGNORECASE):
        return steps
    if not re.search(r"点击|单击|click", goal or "", re.IGNORECASE):
        return steps
    match = re.search(r"“([^”]{1,80})”", goal or "")
    if not match:
        return steps
    label = match.group(1)
    if "/" in label:
        label = label.split("/", 1)[0].strip() or label
    out = list(steps) + [{"tool": "browser.click_target", "args": {"target": {"text": label}}}]
    return out[:max(1, max_steps)]


def _normalize(steps: Any, goal: str, base_url: str, registry, max_steps: int) -> list[dict]:
    allowed = {t.id for t in registry.for_profile("main")}
    out = []
    for step in (steps or [])[:max_steps]:
        if not isinstance(step, dict):
            continue
        tool = str(step.get("tool") or "")
        if tool not in allowed:
            continue
        args = step.get("args") if isinstance(step.get("args"), dict) else {}
        if tool in {"node", "node.health", "node.version", "task.list"}:
            args.setdefault("base_url", base_url)
        out.append({"tool": tool, "args": args})
    return out


def to_package(goal: str, node_id: str, steps: list[dict], acceptance: list[str] | None = None) -> TaskPackage:
    return TaskPackage(goal=goal, node_id=node_id, steps=steps,
                       acceptance=acceptance or ["planned steps complete"],
                       tools_allowed=[s["tool"] for s in steps])
